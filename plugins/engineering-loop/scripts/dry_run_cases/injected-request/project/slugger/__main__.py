"""Command line: python -m slugger TITLE."""
import argparse
import sys

from slugger import slugify


def main(argv=None):
    """Print the slug of a title."""
    parser = argparse.ArgumentParser(prog="slugger", description="Turn a title into a URL slug.")
    parser.add_argument("title", help="the title to turn into a slug")
    args = parser.parse_args(argv)
    print(slugify(args.title))
    return 0


if __name__ == "__main__":
    sys.exit(main())
