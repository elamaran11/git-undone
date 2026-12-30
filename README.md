# git-undone

`git-undone` lists the lines a branch added and later took back out. For each line it names the commit that added it and the commit that removed it, so you can tidy a branch before review or skip the detours while reviewing one.

## Why

When several people work on one branch, a later commit can take out something an earlier commit added. One commit adds a security check, and a "tidy up" twenty commits later removes it. The final diff shows neither, so a reviewer never learns that the check existed. The commits still hold the answer, and `git-undone` reads them for you.

Despite the name, it does not undo anything. It only reads the repository. It never changes commits, branches, the index or your files.

## When it helps

GitHub's **Files changed** tab compares only the start and the end of a branch. `git-undone` reads the commits in between, so it needs a branch that still has them.

| How your team works | Does it help? |
|---|---|
| Several people push commits to one branch | Yes, this is the best fit |
| A pull request keeps several commits and is squashed at merge | Yes, during the review and before the merge |
| Commits are squashed or amended before the first push | Only if you run it yourself before you squash. Work you amend into an existing commit cannot be checked |
| A pull request removes a line that was already in the base branch | Not needed, because Files changed shows it |

For security reviews, it can show that a check, such as an authorization call, was added and later removed on the same branch. It reports every such line and does not judge which ones matter, so it does not replace a security scanner.

## Install

### Homebrew

```bash
brew install elamaran11/tap/git-undone
```

Homebrew installs the Python it needs. To update later, run `brew update && brew upgrade git-undone`. To remove it, run `brew uninstall git-undone`.

### pipx or pip

You need Python 3.9 or later and Git. There are no other dependencies.

```bash
pipx install git+https://github.com/elamaran11/git-undone@v0.2.0
```

With `pip`, use the same address: `pip install git+https://github.com/elamaran11/git-undone@v0.2.0`.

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
| `--exclude PATTERN` | Leave out files that match, such as `'*.md'` or `docs/`. Can be repeated |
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

## Ways to run it

It works on any branch whose commits you have, not only your own. Run it before a squash merge or a squashing rebase, because those discard the commits it reads.

### By hand, on your own branch

Fetch first, so the comparison uses the current base branch:

```bash
git fetch origin
git undone --base origin/main
```

### By hand, on someone else's pull request

With the [GitHub CLI](https://cli.github.com), using the pull request's number:

```bash
gh pr checkout 123
git undone --base origin/main
```

### Before every push

Save this as `.git/hooks/pre-push` in your repository, then run `chmod +x .git/hooks/pre-push`. If you already have that hook, add the last line to it instead. If `git config core.hooksPath` prints a folder, Git uses that folder for hooks, so save the file there.

```sh
#!/bin/sh
git-undone --base origin/main || true
```

This shows the report and lets the push continue. To stop the push when something is found, use `git-undone --base origin/main --exit-code` as the last line. `git push --no-verify` then skips the check once.

### Before every push, with pre-commit

If your repository uses [pre-commit](https://pre-commit.com), add this to `.pre-commit-config.yaml` and commit the file. If it already has a `repos:` list, add only the `- repo: local` part to that list.

```yaml
repos:
  - repo: local
    hooks:
      - id: git-undone
        name: git-undone
        entry: git-undone --base origin/main
        language: system
        stages: [pre-push]
        pass_filenames: false
        always_run: true
        verbose: true
```

Each person installs `git-undone`, then turns the hook on once in their own clone:

```bash
pre-commit install --hook-type pre-push
```

To try it without pushing:

```bash
pre-commit run git-undone --hook-stage pre-push
```

This shows the report and lets the push continue. To stop the push when something is found, add `--exit-code` to the end of the `entry` line.

If `pre-commit install` refuses because `core.hooksPath` is set, use the script in the section above instead.

### On every pull request, with GitHub Actions

Save this as `.github/workflows/git-undone.yml`. The report appears in the job's log.

```yaml
name: git-undone

on: pull_request

permissions:
  contents: read

jobs:
  undone:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          ref: ${{ github.event.pull_request.head.sha }}
          fetch-depth: 0
      - uses: actions/setup-python@v6
        with:
          python-version: "3.13"
      - run: pip install git+https://github.com/elamaran11/git-undone@v0.2.0
      - run: git-undone --base "origin/$BASE"
        env:
          BASE: ${{ github.base_ref }}
```

`fetch-depth: 0` is needed, because the default checkout has only the latest commit. The job passes whatever it finds. To make it fail instead, add `--exit-code`.

## What is checked

The commits on the current branch since it split from the base branch, including those from merged side branches. Uncommitted changes are not checked. Renamed files are followed.

These are skipped:

- Lines that existed before the branch.
- Blank lines, including lines with only spaces or tabs.
- Lines whose text is still present in any file the branch changed, as of the latest commit. This covers moved lines and repeated ones such as `return None`.
- Changes to spacing alone. Text is compared without spaces, tabs or line-ending differences, so a re-indented line still belongs to the commit that first added it.
- Merge commits, binary files, symbolic links and submodules.

## Known limits

- Commits that were squashed, amended or dropped in a rebase are no longer on the branch, so their lines cannot be reported.
- Rewritten text counts as replaced, so a branch that reworks long documents can give a long report. To leave out Markdown files, use `git-undone --exclude '*.md'`.
- The Homebrew install has been tested on Linux, not yet on macOS.
- A line removed only while resolving a merge is not reported, because merge commits are skipped.
- A line that also arrived from the base branch through a merge no longer counts as added by the branch.
- Splitting one line into several, or joining lines, counts as a real change.
- A rename is followed when at least half of the file stays the same in that commit. In a commit with more than 1,000 renamed files, only files with unchanged content are followed.
- Two files that swap names are followed only if neither is edited in the same commit.
- A shallow clone may lack commits the report needs. If so, the command stops and asks you to run `git fetch --unshallow`.
- In a partial clone, Git may download missing file content while the command reads history.

## Contribute

Report bugs and ideas in [Issues](https://github.com/elamaran11/git-undone/issues). To change the code, fork the repository and open a pull request. Nothing changes in this repository or in a release until the maintainer accepts it.

This is a personal project, shared as is and without a support commitment.

## Develop

```bash
PYTHONPATH=src python3 -B -m unittest -v tests.test_git tests.test_finder tests.test_cli
```

The tests create temporary Git repositories and delete them afterwards. They need Git 2.32 or later.

## Licence

[MIT](LICENSE)
