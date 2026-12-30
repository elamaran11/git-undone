"""Tests for reading diffs from Git."""

from git_undone.git import Hunk, Repository
from tests.helpers import RepositoryTestCase


class DiffTest(RepositoryTestCase):
    def diff_last_commit(self):
        old = self.git("rev-parse", "HEAD~1^{tree}")
        new = self.git("rev-parse", "HEAD^{tree}")
        return Repository(str(self.root)).diffs([(old, new)])[old, new]

    def test_hunks_whose_lines_look_like_diff_headers(self):
        self.commit("base", a="top\n-- a/x\n@@ -1 +1 @@\nend\n", b="old\n")
        self.commit(
            "change", a="top\n++ b/y\ndiff --git a/z b/z\n:100644 x\nend\nlast", b="new\n"
        )
        first, second = self.diff_last_commit()
        self.assertEqual(
            first.hunks,
            [
                Hunk(2, 2, 2, [b"++ b/y", b"diff --git a/z b/z", b":100644 x"]),
                Hunk(4, 0, 6, [b"last"]),
            ],
        )
        self.assertEqual((second.new_path, second.hunks), (b"b.txt", [Hunk(1, 1, 1, [b"new"])]))

    def test_unusual_file_names(self):
        names = ["a b/c d.txt", 'quote".txt', "tab\tnew\nline.txt", "back\\slash.txt", "caf\u00e9.txt"]
        for name in names:
            self.write(name, f"{name!r} line one\nline two\nline three\n")
        self.commit("base")
        for name in names:
            self.write(name, f"{name!r} line one\nline two\nline three\nmore\n")
        self.rename("a b/c d.txt", "a b/new\t\u00e9 name.txt")
        self.commit("change")
        found = {(c.old_path, c.new_path): c.hunks for c in self.diff_last_commit()}
        expected = {(n.encode(), n.encode()): [Hunk(3, 0, 4, [b"more"])] for n in names[2:]}
        expected[b'quote".txt', b'quote".txt'] = [Hunk(3, 0, 4, [b"more"])]
        expected[b"a b/c d.txt", "a b/new\t\u00e9 name.txt".encode()] = [Hunk(3, 0, 4, [b"more"])]
        self.assertEqual(found, expected)

    def test_binary_file_has_no_hunks(self):
        self.commit("base", a="text\n")
        self.write("image.bin", b"\x00\x01\n\x02\n")
        self.commit("change", a="other\n")
        text, binary = self.diff_last_commit()
        self.assertEqual((text.is_text, text.hunks), (True, [Hunk(1, 1, 1, [b"other"])]))
        self.assertEqual((binary.new_path, binary.is_text, binary.hunks), (b"image.bin", False, []))
