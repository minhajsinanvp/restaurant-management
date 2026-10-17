"""Entry for the Mac app build (build.sh): no arguments = menu-bar app, else the CLI
(the app runs itself with --run / --test-page / --list-bluetooth for its children)."""
import sys

from meelmate_print.__main__ import main

if __name__ == "__main__":
    argv = [a for a in sys.argv[1:] if not a.startswith("-psn_")]  # old Finder launch arg
    main(argv or ["--app"])
