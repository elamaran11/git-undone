"""Everything that talks to `git`. Only commands that read are used."""

import os
import re
import subprocess
from typing import Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

LIST_OPTIONS = ("-r", "--raw", "-M50%", "-l1000")
DIFF_OPTIONS = (
    *LIST_OPTIONS, "-p", "-U0", "--inter-hunk-context=0", "-w",
    "--no-ext-diff", "--no-textconv", "--no-color", "--submodule=short",
    "--diff-algorithm=myers", "--indent-heuristic",
    "--src-prefix=a/", "--dst-prefix=b/",
)  # fmt: skip

SHALLOW_MESSAGE = (
    "this clone has an incomplete (shallow) history; "
    "fetch the full history with: git fetch --unshallow"
)

RAW_LINE = re.compile(rb":\d{6} (\d{6}) (\S+) (\S+) ([A-Z])\d*\t([^\t]+)(?:\t([^\t]+))?")
HUNK_LINE = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
ESCAPE = re.compile(rb"\\([0-7]{3}|.)")
ESCAPED_LETTERS = dict(zip(b"abtnvfr", b"\a\b\t\n\v\f\r"))


class GitUndoneError(Exception):
    """A problem to show to the user without a traceback."""


class Commit(NamedTuple):
    hash: str
    short_hash: str
    tree: str
    parents: Tuple[str, ...]
    subject: str


class Hunk(NamedTuple):
    """One changed block. `added` holds the text of its new lines."""

    old_start: int
    old_count: int
    new_start: int
    added: List[bytes]


class FileChange:
    """One file in a diff. A path is None on the side where there is no file."""

    def __init__(self, raw_line: bytes):
        match = RAW_LINE.fullmatch(raw_line)
        if not match:
            raise GitUndoneError("could not understand the output of git diff-tree")
        new_mode, self.old_blob, self.new_blob, status, old, new = match.groups()
        new = new or old
        self.is_modified = status == b"M"
        self.is_rename = status == b"R"
        self.old_path = None if status == b"A" else unquote(old)
        self.new_path = None if status == b"D" else unquote(new)
        self.is_text = is_regular_file(new_mode)
        self.header = b"diff --git " + with_prefix(b"a/", old) + b" " + with_prefix(b"b/", new)
        self.hunks: List[Hunk] = []


TreePair = Tuple[str, str]


def decode(data: bytes) -> str:
    """Decode for display, showing invalid bytes as `\\xff`."""
    return data.decode("utf-8", "backslashreplace")


def is_regular_file(mode: bytes) -> bool:
    return mode.startswith(b"100")


def with_prefix(prefix: bytes, path: bytes) -> bytes:
    """Add `a/` or `b/` to a path as Git printed it, inside any quotes."""
    if path.startswith(b'"'):
        return b'"' + prefix + path[1:]
    return prefix + path


def unquote(path: bytes) -> bytes:
    """Undo Git's C-style quoting of unusual file names."""
    if not path.startswith(b'"'):
        return path

    def replace(match):
        code = match.group(1)
        if len(code) == 3:
            return bytes([int(code, 8)])
        return bytes([ESCAPED_LETTERS.get(code[0], code[0])])

    return ESCAPE.sub(replace, path[1:-1])


def parse_diffs(output: bytes, pairs: Sequence[TreePair]) -> Dict[TreePair, List[FileChange]]:
    """Parse `git diff-tree --stdin` output for the given different tree pairs."""
    headers = [f"{old} {new}".encode() for old, new in pairs]
    lines = output.split(b"\n")
    result = {}
    position = 0
    for index, pair in enumerate(pairs):
        if lines[position] != headers[index]:
            raise GitUndoneError("could not understand the output of git diff-tree")
        following = headers[index + 1] if index + 1 < len(pairs) else None
        result[pair], position = _parse_one_diff(lines, position + 1, following)
    return result


def _parse_one_diff(lines, position, following) -> Tuple[List[FileChange], int]:
    """Parse up to the `following` header line, or to the end when it is None."""
    changes: List[FileChange] = []
    current = 0
    while position < len(lines) and lines[position] != following:
        line = lines[position]
        position += 1
        if line.startswith(b":"):
            changes.append(FileChange(line))
        elif line.startswith(b"diff --git "):
            # Patches follow the order of the raw lines, but a spacing-only
            # change has no patch and a type change has two.
            while current < len(changes) and changes[current].header != line:
                current += 1
            if current == len(changes):
                raise GitUndoneError("could not understand the output of git diff-tree")
        elif line.startswith(b"Binary files "):
            changes[current].is_text = False
        elif line.startswith(b"@@ "):
            hunk, position = _parse_hunk(lines, position - 1)
            changes[current].hunks.append(hunk)
    return changes, position


def _pair_swapped_files(changes: List[FileChange]) -> None:
    """Turn two files that exchanged their content into two renames.

    Git reports them as rewritten. Its `-B` option finds swaps, but also shows
    a fully re-indented file as rewritten, in spite of `-w`.
    """
    by_old_blob = {change.old_blob: change for change in changes if change.is_modified}
    for change in by_old_blob.values():
        other = by_old_blob.get(change.new_blob)
        if other and other is not change and other.new_blob == change.old_blob:
            change.old_path = other.new_path
            change.is_rename = True
            change.hunks = []


def _parse_hunk(lines, position) -> Tuple[Hunk, int]:
    """Read a hunk by the counts in its header, whatever its lines look like."""
    match = HUNK_LINE.match(lines[position])
    if not match:
        raise GitUndoneError("could not understand the output of git diff-tree")
    old_start, old_count, new_start, new_count = (
        1 if number is None else int(number) for number in match.groups()
    )
    position += 1
    added: List[bytes] = []
    remaining = old_count + new_count
    while remaining:
        line = lines[position]
        position += 1
        if line.startswith(b"\\"):  # "\ No newline at end of file"
            continue
        remaining -= 1
        if line.startswith(b"+"):
            added.append(line[1:])
    return Hunk(old_start, old_count, new_start, added), position


class Repository:
    """Read-only access to the repository around the current directory."""

    def __init__(self, folder: Optional[str] = None):
        self.folder = folder
        # From the top folder, no setting can narrow a diff to a subfolder.
        # A bare repository has no top folder, so Git runs where it is.
        if self._git("rev-parse", "--is-inside-work-tree").strip() == b"true":
            top = self._git("rev-parse", "--show-toplevel")
            self.folder = os.fsdecode(top[:-1] if top.endswith(b"\n") else top)

    def _run(self, *args: str, stdin: bytes = b"") -> "subprocess.CompletedProcess[bytes]":
        env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
        env.pop("GIT_DIFF_OPTS", None)
        env.pop("GIT_EXTERNAL_DIFF", None)
        try:
            return subprocess.run(
                ["git", *args], cwd=self.folder, env=env, input=stdin, capture_output=True
            )
        except FileNotFoundError:
            raise GitUndoneError("git was not found; install Git and check your PATH") from None
        except (OSError, ValueError) as error:
            raise GitUndoneError(f"could not run git: {error}") from error

    def _git(self, *args: str, stdin: bytes = b"") -> bytes:
        done = self._run(*args, stdin=stdin)
        if done.returncode:
            message = decode(done.stderr).strip()
            if message.startswith("fatal: "):
                message = message[len("fatal: "):]
            raise GitUndoneError(message or f"git {args[0]} failed")
        return done.stdout

    def _find_commit(self, name: str) -> Optional[str]:
        done = self._run("rev-parse", "--verify", "--quiet", name + "^{commit}")
        return None if done.returncode else done.stdout.decode().strip()

    def head(self) -> str:
        commit = self._find_commit("HEAD")
        if commit is None:
            raise GitUndoneError("the current branch has no commits yet")
        return commit

    def base(self, name: str) -> str:
        """Resolve the base, preferring a branch over a tag of the same name."""
        if not name or name.startswith("-"):
            raise GitUndoneError(f"invalid base branch '{name}'")
        commit = self._find_commit("refs/heads/" + name) or self._find_commit(name)
        if commit is None:
            hint = "choose another with --base BRANCH"
            if self._find_commit("refs/remotes/origin/" + name):
                hint = f"try --base origin/{name}"
            raise GitUndoneError(f"unknown base branch '{name}'; {hint}")
        return commit

    def commits_since(self, base: str, head: str) -> Tuple[List[Commit], Dict[str, str]]:
        """List `base..head`, parents first, and the tree of each needed commit."""
        shallow = self._shallow_commits()
        found = self._run("merge-base", base, head)
        if found.returncode == 1:
            raise GitUndoneError(
                SHALLOW_MESSAGE if shallow else "HEAD shares no history with the base branch"
            )
        if found.returncode:
            raise GitUndoneError(decode(found.stderr).strip())
        output = self._git(
            "rev-list", "--reverse", "--topo-order", "--boundary", "--encoding=UTF-8",
            "--format=%H%x00%h%x00%T%x00%P%x00%m%x00%s", f"{base}..{head}",
        )  # fmt: skip
        commits, trees = [], {}
        for line in output.split(b"\n"):
            if b"\0" not in line:  # Git's own "commit <hash>" line
                continue
            hash_, short, tree, parents, mark, subject = decode(line).split("\0", 5)
            trees[hash_] = tree
            if mark != "-":
                commits.append(Commit(hash_, short, tree, tuple(parents.split()), subject))
        # A cut-off commit looks as if it had no parent and added every file.
        if any(commit.hash in shallow for commit in commits):
            raise GitUndoneError(SHALLOW_MESSAGE)
        return commits, trees

    def _shallow_commits(self) -> Set[str]:
        """Commits whose parents exist but are missing from this clone."""
        if self._git("rev-parse", "--is-shallow-repository").strip() != b"true":
            return set()
        path = self._git("rev-parse", "--git-path", "shallow")[:-1]
        try:
            with open(os.path.join(self.folder or "", os.fsdecode(path)), encoding="ascii") as file:
                return set(file.read().split())
        except OSError as error:
            raise GitUndoneError(f"could not read the shallow history list: {error}") from error

    def empty_tree(self) -> str:
        """The hash of an empty tree. Nothing is written without `-w`."""
        return self._git("hash-object", "-t", "tree", "--stdin").decode().strip()

    def diffs(self, pairs: Iterable[TreePair]) -> Dict[TreePair, List[FileChange]]:
        """Compare many pairs of trees with only two Git processes.

        With `-w`, newer Git versions leave out a file when only its spacing
        changed, so the complete list of files comes from a diff without `-w`.
        """
        unique = list(dict.fromkeys(pairs))
        different = [pair for pair in unique if pair[0] != pair[1]]
        result: Dict[TreePair, List[FileChange]] = {pair: [] for pair in unique}
        if different:
            stdin = "".join(f"{old} {new}\n" for old, new in different).encode()
            listed, patched = (
                parse_diffs(self._git("diff-tree", "--stdin", *options, stdin=stdin), different)
                for options in (LIST_OPTIONS, DIFF_OPTIONS)
            )
            for pair in different:
                patches = {(c.old_path, c.new_path): c for c in patched[pair]}
                result[pair] = [patches.get((c.old_path, c.new_path), c) for c in listed[pair]]
                _pair_swapped_files(result[pair])
        return result

    def text_files(self, commit: str, paths: Set[bytes]) -> List[bytes]:
        """The content of those paths that are text files in the commit."""
        blobs = {}
        for entry in self._git("ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0"):
            details, _, path = entry.partition(b"\t")
            if path in paths and is_regular_file(details):
                blobs[details.split()[2]] = None
        if not blobs:
            return []
        output = self._git("cat-file", "--batch", stdin=b"\n".join(blobs) + b"\n")
        contents = []
        position = 0
        for blob in blobs:
            end = output.index(b"\n", position)
            details = output[position:end].split()
            if details[:2] != [blob, b"blob"]:
                raise GitUndoneError(f"could not read object {blob.decode()}")
            start, position = end + 1, end + 1 + int(details[2]) + 1
            content = output[start:position - 1]
            if b"\0" not in content[:8000]:  # Git's own test for a binary file
                contents.append(content)
        return contents
