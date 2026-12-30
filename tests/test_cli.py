"""Tests for the command: options, output, exit codes, safety and speed."""

import json
import time

from tests.helpers import RepositoryTestCase


class CommandTest(RepositoryTestCase):
    def make_findings(self):
        """A branch with one `replaced` and two `removed` lines."""
        self.commit("base", a="one\ntwo\n")
        self.branch("topic")
        self.added = self.commit("Add debug", a="one\nold\ntwo\nx = 1\n\ty\n")
        self.replaced = self.commit("Use new", a="one\nnew\ntwo\nx = 1\n\ty\n")
        self.removed = self.commit("Clean up", a="one\nnew\ntwo\n")

    def assert_error(self, result, *parts):
        """Exit code 2, only a message on standard error, and no traceback."""
        message = result.stderr.decode()
        self.assertEqual((result.returncode, result.stdout), (2, b""), message)
        self.assertIn("git-undone: error: ", message)
        self.assertNotIn("Traceback", message)
        for part in parts:
            self.assertIn(part, message)

    def test_text_report_from_root_and_subfolder(self):
        self.make_findings()
        short = {
            commit: self.git("rev-parse", "--short", commit)
            for commit in (self.added, self.replaced, self.removed)
        }
        expected = (
            "a.txt: replaced\n"
            f"  added by   {short[self.added]} Add debug\n"
            f"  removed by {short[self.replaced]} Use new\n"
            "    old\n"
            "\n"
            "a.txt: removed\n"
            f"  added by   {short[self.added]} Add debug\n"
            f"  removed by {short[self.removed]} Clean up\n"
            "    x = 1\n"
            "    \ty\n"
            "\n"
            "3 undone lines in 3 commits.\n"
        )
        folder = self.root / "sub" / "folder"
        folder.mkdir(parents=True)
        for cwd in (self.root, folder):
            result = self.run_command(cwd=cwd)
            self.assertEqual((result.returncode, result.stdout.decode()), (0, expected))

    def test_base_option(self):
        self.make_findings()
        self.git("branch", "develop", self.replaced)
        result = self.run_command("--base", "develop")
        self.assertEqual((result.returncode, result.stdout), (0, b"No undone lines in 1 commit.\n"))

    def test_exclude_option(self):
        self.commit("base", keep="x\n")
        self.branch("topic")
        for name in ("app.py", "README.md", "docs/deep/guide.md", "docs/a.txt", "mydocs/b.txt"):
            self.write(name, f"old {name}\n")
        self.commit("Add")
        for name in ("app.py", "README.md", "docs/deep/guide.md", "docs/a.txt", "mydocs/b.txt"):
            self.write(name, "")
        self.commit("Remove")

        def files(*args):
            result = self.run_command("--json", *args)
            self.assertEqual(result.returncode, 0, result.stderr)
            return {finding["file"] for finding in json.loads(result.stdout)["findings"]}

        everything = {"app.py", "README.md", "docs/deep/guide.md", "docs/a.txt", "mydocs/b.txt"}
        self.assertEqual(files(), everything)
        self.assertEqual(files("--exclude", "*.md"), {"app.py", "docs/a.txt", "mydocs/b.txt"})
        self.assertEqual(files("--exclude", "docs/"), {"app.py", "README.md", "mydocs/b.txt"})
        self.assertEqual(files("--exclude", "*.MD"), everything)
        self.assertEqual(files("--exclude", "*.md", "--exclude", "*.txt"), {"app.py"})

    def test_exclude_with_exit_code(self):
        self.make_findings()
        result = self.run_command("--exit-code", "--exclude", "*.txt")
        self.assertEqual((result.returncode, result.stdout), (0, b"No undone lines in 3 commits.\n"))
        self.assertEqual(self.run_command("--exit-code", "--exclude", "*.py").returncode, 1)

    def test_version(self):
        result = self.run_command("--version")
        self.assertEqual((result.returncode, result.stdout), (0, b"0.2.0\n"))

    def test_exit_code_option(self):
        self.make_findings()
        self.assertEqual(self.run_command("--exit-code").returncode, 1)
        self.switch("main")
        result = self.run_command("--exit-code")
        self.assertEqual(
            (result.returncode, result.stdout), (0, b"No undone lines in 0 commits.\n")
        )

    def test_json_report(self):
        self.make_findings()
        result = self.run_command("--json")
        self.assertEqual(result.returncode, 0)
        added = {"commit": self.added, "subject": "Add debug"}
        replaced = {"commit": self.replaced, "subject": "Use new"}
        removed = {"commit": self.removed, "subject": "Clean up"}

        def finding(line, label, removed_by):
            return {
                "file": "a.txt",
                "line": line,
                "label": label,
                "added_by": added,
                "removed_by": removed_by,
            }

        self.assertEqual(
            json.loads(result.stdout),
            {
                "base": "main",
                "commits_checked": 3,
                "findings": [
                    finding("old", "replaced", replaced),
                    finding("x = 1", "removed", removed),
                    finding("\ty", "removed", removed),
                ],
            },
        )
        self.switch("main")
        self.assertEqual(
            json.loads(self.run_command("--json").stdout),
            {"base": "main", "commits_checked": 0, "findings": []},
        )

    def test_control_characters_and_invalid_bytes_are_escaped(self):
        self.commit("base", a="one\n")
        self.branch("topic")
        self.commit("add \x1b[31mred", a=b"one\n\x1b[2Jcaf\xc3\xa9 \xff \xe2\x80\xae\r\n")
        self.commit("remove", a="one\n")
        result = self.run_command(env={"PYTHONIOENCODING": "ascii"})
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"add \\x1b[31mred\n", result.stdout)
        self.assertIn(b"    \\x1b[2Jcaf\\xe9 \\xff \\u202e\n", result.stdout)
        line = json.loads(self.run_command("--json").stdout)["findings"][0]["line"]
        self.assertEqual(line, "\x1b[2Jcaf\u00e9 \\xff \u202e")

    def test_errors_about_the_repository(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        self.assert_error(self.run_command(cwd=outside), "not a git repository")
        self.assert_error(self.run_command(), "no commits yet")
        self.assert_error(self.run_command(env={"PATH": str(outside)}), "git was not found")
        self.assert_error(self.run_command("--unknown"), "--unknown")

    def test_errors_about_the_base(self):
        head = self.commit("base", a="one\n")
        self.git("update-ref", "refs/remotes/origin/release", head)
        self.assert_error(self.run_command("--base", "missing"), "unknown base branch 'missing'")
        self.assert_error(self.run_command("--base", "release"), "--base origin/release")
        self.assert_error(self.run_command("--base=--all"), "invalid base branch '--all'")
        self.git("checkout", "-q", "--orphan", "unrelated")
        self.commit("unrelated", a="other\n")
        self.assert_error(self.run_command(), "shares no history")

    def test_shallow_clone(self):
        self.make_findings()
        clone = self.root.parent / "clone"
        source = self.root.as_uri()
        self.git("clone", "-q", "--depth=2", "--no-single-branch", source, str(clone))
        self.assert_error(self.run_command("--base", "origin/main", cwd=clone), "--unshallow")

    def test_repository_is_unchanged(self):
        self.make_findings()
        self.write("a.txt", "uncommitted\n")
        self.git("add", "a.txt")
        self.write("a.txt", "not staged\n")
        self.write("untracked.txt", "new\n")

        def snapshot():
            """Every file, including HEAD, branches, index and objects in `.git`."""
            return {
                path.relative_to(self.root): (path.read_bytes(), path.stat().st_mtime_ns)
                for path in self.root.rglob("*")
                if path.is_file()
            }

        # `git status` may refresh the index, so it runs outside the comparison.
        status = self.git("status", "--porcelain=v2", "--branch")
        before = snapshot()
        self.assertEqual(self.run_command().returncode, 0)
        self.assertEqual(self.run_command("--json").returncode, 0)
        self.assertEqual(snapshot(), before)
        self.assertEqual(self.git("status", "--porcelain=v2", "--branch"), status)

    def test_speed_on_100_commits(self):
        """100 commits, each changing 10 lines in each of 5 files."""
        size = 200
        files = [[f"file {f} line {n}" for n in range(size)] for f in range(5)]
        stream = []

        def commit(branch, number):
            stream.append(f"commit refs/heads/{branch}\nmark :{number + 1}\n")
            stream.append(f"committer T <t@example.com> {1700000000 + number} +0000\ndata 1\nc\n")
            if number:
                stream.append(f"from :{number}\n")
            for index, lines in enumerate(files):
                text = "\n".join(lines) + "\n"
                stream.append(f"M 100644 inline f{index}.txt\ndata {len(text)}\n{text}\n")

        commit("main", 0)
        undone = []
        for number in range(1, 101):
            for index, lines in enumerate(files):
                for step in range(10):
                    place = (number * 7 + step * 13) % size
                    if "commit" in lines[place]:
                        undone.append((f"f{index}.txt", lines[place]))
                    lines[place] = f"file {index} commit {number} step {step}"
            commit("topic", number)
        self.git("fast-import", "--quiet", stdin="".join(stream).encode())
        self.git("symbolic-ref", "HEAD", "refs/heads/topic")

        started = time.perf_counter()
        result = self.run_command("--json")
        seconds = time.perf_counter() - started
        print(f"[100 commits: {seconds:.2f} s] ", end="", flush=True)

        report = json.loads(result.stdout)
        self.assertEqual(report["commits_checked"], 100)
        found = [(f["file"], f["line"]) for f in report["findings"]]
        self.assertEqual(sorted(found), sorted(undone))
        self.assertLess(seconds, 10)
