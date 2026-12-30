# git-undone

`git-undone` lists the lines a branch added and later took back out. For each line it names the commit that added it and the commit that removed it, so you can tidy a branch before review or skip the detours while reviewing one.

## Why

When several people work on one branch, a later commit can take out something an earlier commit added. One commit adds a security check, and a "tidy up" twenty commits later removes it. The final diff shows neither, so a reviewer never learns that the check existed. The commits still hold the answer, and `git-undone` reads them for you.

Despite the name, it does not undo anything. It only reads the repository. It never changes commits, branches, the index or your files.

## Install

### Homebrew

```bash
brew install elamaran11/tap/git-undone
```

Homebrew installs the Python it needs. To update later, run `brew update && brew upgrade git-undone`. To remove it, run `brew uninstall git-undone`.

### pipx or pip

You need Python 3.9 or later and Git. There are no other dependencies.

```bash
pipx install git+https://github.com/elamaran11/git-undone@v0.1.0
```

With `pip`, use the same address: `pip install git+https://github.com/elamaran11/git-undone@v0.1.0`.

## Use

Run it anywhere inside a Git repository, on the branch you want to check:

```bash
git-undone
```

```
src/app.py: replaced
  added by   1a2b3c4 Add debug output
  removed by 5d6e7f8 Use the logger
    print("debug")
    print(value)

2 undone lines in 3 commits.
```

`git undone` works too. For help, use `git undone -h`, because Git looks for a manual page when you type `git undone --help`.

- `replaced`: the removing commit put new text in the same spot.
- `removed`: the removing commit only deleted.

The file name is the one the file had just before the line was removed.

### Options

| Option | Effect |
|---|---|
| `--base BRANCH` | Compare with this branch instead of `main` |
| `--json` | Print the report as JSON |
| `--exit-code` | Exit with 1 when anything is found |
| `--version` | Print the version |
| `--help` | Print the help |

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Normal run, whether or not anything was found |
| 1 | Something was found, only with `--exit-code` |
| 2 | An error, explained on standard error |

### JSON

```json
{
  "base": "main",
  "commits_checked": 3,
  "findings": [
    {
      "file": "src/app.py",
      "line": "print(\"debug\")",
      "label": "replaced",
      "added_by": {"commit": "<full hash>", "subject": "Add debug output"},
      "removed_by": {"commit": "<full hash>", "subject": "Use the logger"}
    }
  ]
}
```

`line` is the text as it was first added.

## What is checked

The commits on the current branch since it split from the base branch, including those from merged side branches. Uncommitted changes are not checked. Renamed files are followed.

These are skipped:

- Lines that existed before the branch.
- Blank lines, including lines with only spaces or tabs.
- Lines whose text is still present in any file the branch changed, as of the latest commit. This covers moved lines and repeated ones such as `return None`.
- Changes to spacing alone. Text is compared without spaces, tabs or line-ending differences, so a re-indented line still belongs to the commit that first added it.
- Merge commits, binary files, symbolic links and submodules.

## Known limits

- A line removed only while resolving a merge is not reported, because merge commits are skipped.
- A line that also arrived from the base branch through a merge no longer counts as added by the branch.
- Splitting one line into several, or joining lines, counts as a real change.
- A rename is followed when at least half of the file stays the same in that commit. In a commit with more than 1,000 renamed files, only files with unchanged content are followed.
- Two files that swap names are followed only if neither is edited in the same commit.
- A shallow clone may lack commits the report needs. If so, the command stops and asks you to run `git fetch --unshallow`.
- In a partial clone, Git may download missing file content while the command reads history.

## Develop

```bash
PYTHONPATH=src python3 -B -m unittest -v tests.test_git tests.test_finder tests.test_cli
```

The tests create temporary Git repositories and delete them afterwards. They need Git 2.32 or later.

## Licence

[MIT](LICENSE)
