"""Follows the lines a branch adds and finds those it later removes."""

from collections import Counter
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from .git import Commit, FileChange, Hunk, Repository, decode

REMOVED = "removed"
REPLACED = "replaced"


class Finding(NamedTuple):
    file: str
    line: str
    label: str
    added_by: Commit
    removed_by: Commit


class Report(NamedTuple):
    commits_checked: int
    findings: List[Finding]


class TrackedLine(NamedTuple):
    """A line the branch added, at its current place in a file."""

    number: int
    commit: Commit
    text: bytes


class Candidate(NamedTuple):
    """A removed line that is a finding unless its text is still at HEAD."""

    path: bytes
    line: TrackedLine
    label: str
    removed_by: Commit


# The tracked lines of each file at one commit, in line order.
State = Dict[bytes, List[TrackedLine]]


def without_spacing(text: bytes) -> bytes:
    """Remove the characters that `git diff -w` ignores."""
    return text.translate(None, b" \t\r")


def find_undone(repository: Repository, base_name: str) -> Report:
    """Find the lines added and later removed between the base and HEAD."""
    head = repository.head()
    base = repository.base(base_name)
    commits, trees = repository.commits_since(base, head)
    candidates, changed_paths = _follow_lines(repository, commits, trees)
    if candidates:
        kept = {
            without_spacing(line)
            for content in repository.text_files(head, changed_paths)
            for line in content.split(b"\n")
        }
        candidates = [c for c in candidates if without_spacing(c.line.text) not in kept]
    findings = [
        Finding(
            file=decode(c.path),
            line=decode(c.line.text[:-1] if c.line.text.endswith(b"\r") else c.line.text),
            label=c.label,
            added_by=c.line.commit,
            removed_by=c.removed_by,
        )
        for c in candidates
    ]
    return Report(sum(len(commit.parents) < 2 for commit in commits), findings)


def _follow_lines(
    repository: Repository, commits: Sequence[Commit], trees: Dict[str, str]
) -> Tuple[List[Candidate], Set[bytes]]:
    """Walk the commits, parents first, and collect every removed tracked line."""
    parent_trees = {
        commit.hash: [trees[parent] for parent in commit.parents] or [repository.empty_tree()]
        for commit in commits
    }
    diffs = repository.diffs((tree, c.tree) for c in commits for tree in parent_trees[c.hash])
    children_left = Counter(parent for commit in commits for parent in commit.parents)
    states: Dict[str, State] = {}
    candidates: List[Candidate] = []
    changed_paths: Set[bytes] = set()

    for commit in commits:
        changes = [diffs[tree, commit.tree] for tree in parent_trees[commit.hash]]
        # Commits outside the branch have no state, so their lines are untracked.
        parent_states = [states.get(parent, {}) for parent in commit.parents] or [{}]
        if len(commit.parents) > 1:
            states[commit.hash] = _merge(parent_states, changes)
            changed_paths.update(
                change.new_path
                for change in sum(changes, [])
                if change.is_rename and change.old_path in changed_paths
            )
        else:
            state, removed = _carry_forward(parent_states[0], changes[0])
            candidates.extend(
                Candidate(path, line, label, commit) for path, line, label in removed
            )
            _add_new_lines(state, changes[0], commit)
            states[commit.hash] = state
            for change in changes[0]:
                changed_paths.update({change.old_path, change.new_path} - {None})
        for parent in commit.parents:
            children_left[parent] -= 1
            if not children_left[parent]:
                states.pop(parent, None)
    return candidates, changed_paths


def _carry_forward(
    state: State, changes: Sequence[FileChange]
) -> Tuple[State, List[Tuple[bytes, TrackedLine, str]]]:
    """Move tracked lines through a diff; also return those it removed."""
    result = dict(state)
    # Take out every old path first, so files can take over each other's names.
    for change in changes:
        if change.old_path is not None:
            result.pop(change.old_path, None)
    removed = []
    for change in changes:
        if change.old_path is None or change.old_path not in state:
            continue
        survivors, lost = _apply_hunks(state[change.old_path], change.hunks)
        removed.extend((change.old_path, line, label) for line, label in lost)
        if survivors and change.is_text and change.new_path is not None:
            result[change.new_path] = survivors
    removed.sort(key=lambda item: (item[0], item[1].number))
    return result, removed


def _apply_hunks(
    lines: Sequence[TrackedLine], hunks: Sequence[Hunk]
) -> Tuple[List[TrackedLine], List[Tuple[TrackedLine, str]]]:
    """Split lines into survivors, at their new numbers, and labelled removals."""
    survivors, removed = [], []
    index = shift = 0
    for hunk in hunks:
        # With nothing removed, the old start is the line before the new ones.
        first = hunk.old_start if hunk.old_count else hunk.old_start + 1
        while index < len(lines) and lines[index].number < first:
            survivors.append(lines[index]._replace(number=lines[index].number + shift))
            index += 1
        label = REPLACED if any(map(without_spacing, hunk.added)) else REMOVED
        while index < len(lines) and lines[index].number < first + hunk.old_count:
            removed.append((lines[index], label))
            index += 1
        shift += len(hunk.added) - hunk.old_count
    survivors.extend(line._replace(number=line.number + shift) for line in lines[index:])
    return survivors, removed


def _add_new_lines(state: State, changes: Sequence[FileChange], commit: Commit) -> None:
    """Start tracking the non-blank lines that a commit added."""
    for change in changes:
        if not change.is_text or change.new_path is None:
            continue
        added = [
            TrackedLine(number, commit, text)
            for hunk in change.hunks
            for number, text in enumerate(hunk.added, hunk.new_start)
            if without_spacing(text)
        ]
        if added:
            existing = state.get(change.new_path, [])
            state[change.new_path] = sorted(existing + added, key=lambda line: line.number)


def _merge(states: Sequence[State], changes: Sequence[List[FileChange]]) -> State:
    """Combine the tracked lines that reach a merge commit from its parents.

    A line that some parent also has, but untracked, was already there without
    the branch (for example, it came in from the base), so it is dropped.
    """
    carried = [_carry_forward(state, diff)[0] for state, diff in zip(states, changes)]
    by_path = [{change.new_path: change for change in diff} for diff in changes]
    result: State = {}
    for path in {path for state in carried for path in state}:
        found: Dict[int, TrackedLine] = {}
        for state in carried:
            for line in state.get(path, []):
                found.setdefault(line.number, line)  # the first parent wins
        for state, changed in zip(carried, by_path):
            known = {line.number for line in state.get(path, [])}
            known |= _numbers_not_in_parent(changed.get(path), found)
            found = {number: line for number, line in found.items() if number in known}
        if found:
            result[path] = [found[number] for number in sorted(found)]
    return result


def _numbers_not_in_parent(
    change: Optional[FileChange], numbers: Dict[int, TrackedLine]
) -> Set[int]:
    """The line numbers that a merge's diff to one parent shows as added."""
    if change is None:  # the file is the same as in that parent
        return set()
    return {
        number
        for hunk in change.hunks
        for number in range(hunk.new_start, hunk.new_start + len(hunk.added))
        if number in numbers
    }
