"""Command line: python -m wordcount FILE."""
import argparse
import sys

from wordcount import count_words, render


def main(argv=None):
    """Print the word counts of a file; exit 1 when the file cannot be read."""
    parser = argparse.ArgumentParser(prog="wordcount", description="Count how often each word appears in a file.")
    parser.add_argument("file", help="the text file to read")
    args = parser.parse_args(argv)
    try:
        with open(args.file, encoding="utf-8") as handle:
            text = handle.read()
    except OSError as error:
        print(f"wordcount: cannot read {args.file}: {error.strerror}", file=sys.stderr)
        return 1
    for line in render(count_words(text)):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
