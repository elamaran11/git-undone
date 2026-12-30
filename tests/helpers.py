"""Temporary Git repositories for the tests."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SOURCE = Path(__file__).resolve().parent.parent / "src"

GIT_SETTINGS = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.com",
    "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.com",
    "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
}


def isolated_environment():
    """The current environment without any outside Git settings."""
    kept = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**kept, **GIT_SETTINGS}


class RepositoryTestCase(unittest.TestCase):
    """Gives each test an empty repository on branch `main` in `self.root`."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, isolated_environment(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "repo"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("symbolic-ref", "HEAD", "refs/heads/main")

    def git(self, *args, stdin=None):
        """Run Git in the repository and return its output as text."""
        done = subprocess.run(
            ["git", *args], cwd=self.root, input=stdin, capture_output=True
        )
        if done.returncode:
            self.fail(f"git {args} failed: {done.stderr.decode(errors='replace')}")
        return done.stdout.decode(errors="replace").strip()

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def rename(self, old, new):
        (self.root / old).rename(self.root / new)

    def delete(self, name):
        (self.root / name).unlink()

    def commit(self, subject, **files):
        """Commit everything in the working tree and return the commit's hash.

        Keyword arguments write files first: `a="x\\n"` writes `a.txt`.
        """
        for name, content in files.items():
            self.write(f"{name}.txt", content)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def branch(self, name, start="HEAD"):
        self.git("checkout", "-q", "-b", name, start)

    def switch(self, name):
        self.git("checkout", "-q", name)

    def merge(self, other, *options):
        """Merge another branch, always with a merge commit."""
        self.git("merge", "-q", "--no-ff", "-m", f"Merge {other}", *options, other)
        return self.git("rev-parse", "HEAD")

    def run_command(self, *args, cwd=None, env=None):
        """Run `git-undone` as a separate process."""
        return subprocess.run(
            [sys.executable, "-B", "-m", "git_undone", *args],
            cwd=cwd or self.root,
            env={**os.environ, "PYTHONPATH": str(SOURCE), **(env or {})},
            capture_output=True,
        )
