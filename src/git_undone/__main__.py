"""Run the command with `python -m git_undone`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
