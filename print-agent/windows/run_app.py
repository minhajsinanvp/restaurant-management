"""Entry for the Windows app build (build.ps1): no arguments = tray app, else the CLI (the app
runs itself with --run / --test-page / --discover for its printer agents and helpers)."""
import sys

from meelmate_print.__main__ import main

if __name__ == "__main__":
    main(sys.argv[1:] or ["--app"])
