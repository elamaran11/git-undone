"""Tests for the rules that decide which lines are reported."""

from git_undone.finder import find_undone
from git_undone.git import Repository
from tests.helpers import RepositoryTestCase


class FinderTest(RepositoryTestCase):
    def assert_undone(self, *expected, base="main", commits=None):
        """Compare with the exact list of (file, line, label, added, removed)."""
        report = find_undone(Repository(str(self.root)), base)
        found = [
            (f.file, f.line, f.label, f.added_by.hash, f.removed_by.hash) for f in report.findings
        ]
        self.assertEqual(found, list(expected))
        if commits is not None:
            self.assertEqual(report.commits_checked, commits)

    def start(self, **files):
        """Commit files on `main`, then branch off to `topic`."""
        self.commit("base", **(files or {"a": "one\ntwo\n"}))
        self.branch("topic")

    def test_removed_and_replaced_lines_in_order(self):
        self.start(a="one\ntwo\n", b="start\n")
        add = self.commit("add", a="one\ndebug\nold\ntwo\n", b="start\nextra\n")
        replace = self.commit("replace", a="one\ndebug\nnew\ntwo\n")
        remove = self.commit("remove", a="one\ntwo\n", b="start\n")
        self.assert_undone(
            ("a.txt", "old", "replaced", add, replace),
            ("a.txt", "debug", "removed", add, remove),
            ("a.txt", "new", "removed", replace, remove),
            ("b.txt", "extra", "removed", add, remove),
            commits=3,
        )

    def test_same_line_added_and_removed_twice(self):
        self.start()
        first = self.commit("add", a="one\nx\nx\ntwo\n")
        second = self.commit("remove", a="one\ntwo\n")
        third = self.commit("add again", a="one\ntwo\nx\n")
        fourth = self.commit("remove again", a="one\ntwo\n")
        self.assert_undone(
            ("a.txt", "x", "removed", first, second),
            ("a.txt", "x", "removed", first, second),
            ("a.txt", "x", "removed", third, fourth),
        )

    def test_changes_outside_the_branch(self):
        self.commit("early add", a="one\nearly\n")
        self.commit("early remove", a="one\n")
        self.branch("topic")
        self.switch("main")
        self.commit("main add", a="one\nmain only\n")
        self.commit("main remove", a="one\n")
        self.switch("topic")
        self.commit("topic", b="topic\n")
        self.assert_undone(commits=1)

    def test_line_from_before_the_branch(self):
        self.start(a="one\ntwo\n")
        self.commit("remove", a="one\n")
        self.assert_undone(commits=1)

    def test_blank_lines(self):
        self.start()
        self.commit("add", a="one\n\n \t \ntwo\n")
        self.commit("remove", a="one\ntwo\n")
        self.assert_undone(commits=2)

    def test_block_that_gains_only_blank_lines_is_removed(self):
        self.start()
        add = self.commit("add", a="one\nx\ntwo\n")
        remove = self.commit("remove", a="one\n  \n\ntwo\n")
        self.assert_undone(("a.txt", "x", "removed", add, remove))

    def test_text_still_in_the_file(self):
        self.start(a="one\n    return None\ntwo\n")
        add = self.commit("add", a="one\n    return None\ntwo\nreturn None\ngone\n")
        remove = self.commit("remove", a="one\n    return None\ntwo\n")
        self.assert_undone(("a.txt", "gone", "removed", add, remove))

    def test_text_in_other_files(self):
        self.start(a="one\n", b="two\n", unchanged="hidden?\n", spaced="kept\n")
        add = self.commit("add", a="one\nmoved\nhidden?\nkept\n")
        # A change of spacing alone still makes `spaced.txt` a changed file.
        remove = self.commit("move", a="one\n", b="two\n\tmoved\n", spaced="  kept\n")
        self.assert_undone(("a.txt", "hidden?", "removed", add, remove))

    def test_spacing_changes(self):
        body = "".join(f"call({i})\n" for i in range(60))
        self.start(a="one\n")
        add = self.commit("add", a="one\nif x:\n" + body)
        # Every line changes, which Git could also take for a rewritten file.
        self.commit("indent", a=" one\r\n if x:\n" + body.replace("call", "    call"))
        self.assert_undone(commits=2)
        remove = self.commit("remove", a="one\nif  x:\n" + body.replace("call(7)\n", ""))
        self.assert_undone(("a.txt", "call(7)", "removed", add, remove))

    def test_rename_with_only_spacing_changes(self):
        self.start(a="one\n")
        add = self.commit("add", b="first line\nsecond line\nthird line\nfourth line\n")
        self.rename("b.txt", "c.txt")
        self.commit("rename", c="first line\n  second line\nthird line\nfourth line\n")
        remove = self.commit("remove", c="first line\nthird line\nfourth line\n")
        self.assert_undone(("c.txt", "second line", "removed", add, remove))

    def test_rename(self):
        text = "one\ntwo\nthree\nfour\nfive\n"
        self.start(a=text)
        add = self.commit("add", a=text + "debug\nlater\n")
        self.rename("a.txt", "new name.txt")
        self.write("new name.txt", "zero\n" + text + "later\n")
        rename = self.commit("rename")
        self.write("new name.txt", "zero\n" + text)
        remove = self.commit("remove")
        self.assert_undone(
            ("a.txt", "debug", "removed", add, rename),
            ("new name.txt", "later", "removed", add, remove),
        )

    def test_files_that_swap_names(self):
        self.start(a="one\ntwo\n", b="red\nblue\n")
        add_a = self.commit("add to a", a="one\nfrom a\ntwo\n")
        add_b = self.commit("add to b", b="red\nblue\nfrom b\n")
        self.rename("a.txt", "c.txt")
        self.rename("b.txt", "a.txt")
        self.rename("c.txt", "b.txt")
        self.commit("swap")
        remove = self.commit("remove", a="red\nblue\n", b="one\ntwo\n")
        self.assert_undone(
            ("a.txt", "from b", "removed", add_b, remove),
            ("b.txt", "from a", "removed", add_a, remove),
        )

    def test_binary_file(self):
        self.start()
        self.write("data.bin", b"\0\nsecret\n")
        add = self.commit("add", a="one\nsecret\ntwo\n")
        self.write("data.bin", b"\0\nsecret\nmore\n")
        remove = self.commit("change", a="one\ntwo\n")
        self.delete("data.bin")
        self.commit("delete")
        self.assert_undone(("a.txt", "secret", "removed", add, remove))

    def test_file_replaced_by_a_symlink(self):
        self.start()
        add = self.commit("add", b="content\n")
        self.delete("b.txt")
        (self.root / "b.txt").symlink_to("a.txt")
        link = self.commit("link")
        self.delete("b.txt")
        self.commit("remove link")
        self.assert_undone(("b.txt", "content", "removed", add, link))

    def test_merged_side_branch(self):
        self.start(a="one\n", b="two\n")
        self.branch("side")
        side = self.commit("side", b="two\nfrom side\nlost in merge\n")
        self.switch("topic")
        topic = self.commit("topic", a="zero\none\nfrom topic\n")
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        self.commit("merge", b="two\nfrom side\nonly in merge\n")
        remove = self.commit("remove", a="zero\none\n", b="two\n")
        # The merge commit neither adds nor removes lines, and is not counted.
        self.assert_undone(
            ("a.txt", "from topic", "removed", topic, remove),
            ("b.txt", "from side", "removed", side, remove),
            commits=3,
        )

    def test_line_that_also_came_from_the_base(self):
        self.start(a="one\n", b="two\n")
        add = self.commit("add", a="one\nshared\nmine\n")
        self.switch("main")
        self.commit("same line on main", a="one\nshared\n")
        self.switch("topic")
        self.git("merge", "-q", "--no-ff", "-X", "ours", "-m", "merge main", "main")
        self.assertEqual((self.root / "a.txt").read_text(), "one\nshared\nmine\n")
        remove = self.commit("remove", a="one\n")
        self.assert_undone(("a.txt", "mine", "removed", add, remove), commits=2)

    def test_file_renamed_by_a_merge(self):
        text = "one\ntwo\nthree\nfour\n"
        self.start(a=text)
        add = self.commit("add", a=text + "debug\n", b="kept\n")
        self.switch("main")
        self.rename("a.txt", "moved.txt")
        self.commit("rename on main")
        self.switch("topic")
        self.merge("main")
        self.write("moved.txt", text)
        remove = self.commit("remove")
        self.assert_undone(("moved.txt", "debug", "removed", add, remove), commits=2)

    def test_unrelated_personal_settings(self):
        self.start(a="one\ntwo\nthree\nfour\n")
        for name, value in {
            "diff.renames": "false",
            "diff.noprefix": "true",
            "diff.external": "false",
            "diff.context": "5",
            "color.ui": "always",
            "core.quotePath": "false",
        }.items():
            self.git("config", name, value)
        add = self.commit("add", a="one\ntwo\nthree\nfour\ndebug\n")
        self.rename("a.txt", "caf\u00e9.txt")
        self.commit("rename")
        self.write("caf\u00e9.txt", "one\ntwo\nthree\nfour\n")
        remove = self.commit("remove")
        self.assert_undone(("caf\u00e9.txt", "debug", "removed", add, remove))
