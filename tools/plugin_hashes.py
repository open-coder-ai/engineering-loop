"""Write plugins/engineering-loop/files.sha256, the hash list the installed plugin is checked against at intake.

tools/build_packaging.py writes the same file with the manifests, and CI's `build_packaging.py --check` and a unit test
fail when it is stale; this tool writes or checks only that one file."""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_packaging  # noqa: E402
from build_packaging import PLUGIN, plugin_skew  # noqa: E402


def main(argv=None):
    """Write the hash list, or with --check exit 1 when the file on disk is not what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if the list is out of date")
    args = parser.parse_args(argv)
    path = os.path.join(PLUGIN, plugin_skew.LIST)
    text = build_packaging.expected()[f"plugins/engineering-loop/{plugin_skew.LIST}"]
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            current = handle.read()
    except OSError:
        current = None
    if args.check:
        print("plugin hashes: " + ("current" if current == text else "out of date: run tools/build_packaging.py"))
        return 0 if current == text else 1
    if current != text:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    print(f"plugin hashes: wrote {plugin_skew.LIST}" if current != text else "plugin hashes: already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
