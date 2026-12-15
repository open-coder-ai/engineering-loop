"""Write plugins/engineering-loop/files.sha256, the hash list the installed plugin is checked against at intake.

Run it when a release is prepared, with the other generated files: between releases the list in the source may lag the
files (parallel pull requests change them), and no test requires it current."""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
sys.path.insert(0, os.path.join(PLUGIN, "scripts"))
import plugin_skew


def main(argv=None):
    """Write the hash list, or with --check exit 1 when the file on disk is not what would be written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="write nothing; exit 1 if the list is out of date")
    args = parser.parse_args(argv)
    path, text = os.path.join(PLUGIN, plugin_skew.LIST), plugin_skew.hash_text(PLUGIN)
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            current = handle.read()
    except OSError:
        current = None
    if args.check:
        print("plugin hashes: " + ("current" if current == text else "out of date: run python tools/plugin_hashes.py"))
        return 0 if current == text else 1
    if current != text:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    print(f"plugin hashes: wrote {plugin_skew.LIST}" if current != text else "plugin hashes: already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
