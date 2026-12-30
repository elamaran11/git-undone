"""The `git-undone` command."""

import argparse
import fnmatch
import itertools
import json
import os
import sys
import unicodedata
from typing import Optional, Sequence

from . import __version__
from .finder import Report, find_undone
from .git import Commit, GitUndoneError, Repository

# Control, invisible formatting, unpaired surrogate, and line break characters.
UNSAFE_CATEGORIES = {"Cc", "Cf", "Cs", "Zl", "Zp"}


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command and return its exit code."""
    options = _parser().parse_args(argv)
    _allow_any_text(sys.stdout)
    _allow_any_text(sys.stderr)
    try:
        report = find_undone(Repository(), options.base)
    except GitUndoneError as error:
        message = "\n".join(printable(line) for line in str(error).split("\n"))
        print(f"git-undone: error: {message}", file=sys.stderr)
        return 2
    report = without_files(report, options.exclude)
    _print_quietly(as_json(report, options.base) if options.json else as_text(report))
    return 1 if options.exit_code and report.findings else 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="git-undone",
        description="List the lines the current branch added and later took back out.",
        epilog="Exit codes: 0 after a normal run, 1 with --exit-code when anything is found, "
        "2 on an error.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--base",
        default="main",
        metavar="BRANCH",
        help="the branch to compare with (default: %(default)s)",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATTERN",
        help="leave out files that match, such as '*.md' or 'docs/'; can be repeated",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument(
        "--exit-code", action="store_true", help="exit with 1 when anything is found"
    )
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def without_files(report: Report, patterns: Sequence[str]) -> Report:
    """Drop findings in files that match a pattern; `docs/` means all below it."""
    globs = [pattern + "*" if pattern.endswith("/") else pattern for pattern in patterns]
    kept = [
        finding
        for finding in report.findings
        if not any(fnmatch.fnmatchcase(finding.file, glob) for glob in globs)
    ]
    return report._replace(findings=kept)


def printable(text: str) -> str:
    """Escape characters that could control or mislead a terminal; keep tabs."""
    return "".join(
        char.encode("unicode_escape").decode("ascii")
        if char != "\t" and unicodedata.category(char) in UNSAFE_CATEGORIES
        else char
        for char in text
    )


def as_text(report: Report) -> str:
    """Format for reading, grouping neighbours that differ only in their text."""
    blocks = []
    groups = itertools.groupby(
        report.findings, key=lambda f: (f.file, f.label, f.added_by, f.removed_by)
    )
    for (file, label, added_by, removed_by), findings in groups:
        blocks += [
            f"{printable(file)}: {label}",
            f"  added by   {added_by.short_hash} {printable(added_by.subject)}",
            f"  removed by {removed_by.short_hash} {printable(removed_by.subject)}",
            *(f"    {printable(finding.line)}" for finding in findings),
            "",
        ]
    count = len(report.findings)
    lines = f"{count or 'No'} undone line{'' if count == 1 else 's'}"
    commits = f"{report.commits_checked} commit{'' if report.commits_checked == 1 else 's'}"
    return "\n".join([*blocks, f"{lines} in {commits}."])


def as_json(report: Report, base: str) -> str:
    """Format as JSON, using only ASCII characters so any terminal can show it."""

    def commit(value: Commit) -> dict:
        return {"commit": value.hash, "subject": value.subject}

    findings = [
        {
            "file": finding.file,
            "line": finding.line,
            "label": finding.label,
            "added_by": commit(finding.added_by),
            "removed_by": commit(finding.removed_by),
        }
        for finding in report.findings
    ]
    content = {"base": base, "commits_checked": report.commits_checked, "findings": findings}
    return json.dumps(content, indent=2)


def _allow_any_text(stream) -> None:
    """Escape what the terminal's encoding cannot show instead of failing."""
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(errors="backslashreplace")


def _print_quietly(text: str) -> None:
    """Print, ignoring a reader such as `head` that stops early."""
    try:
        print(text, flush=True)
    except BrokenPipeError:
        # Python flushes standard output again on exit; let that succeed.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
