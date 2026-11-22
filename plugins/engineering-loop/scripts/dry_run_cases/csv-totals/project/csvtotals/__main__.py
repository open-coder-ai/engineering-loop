"""Command line: python -m csvtotals FILE."""
import argparse
import sys

from csvtotals import read_rows


def main(argv=None):
    """Print the number of data rows of a CSV file; exit 1 when the file cannot be read."""
    parser = argparse.ArgumentParser(prog="csvtotals", description="Count the data rows of a CSV file.")
    parser.add_argument("file", help="the CSV file to read; its first line is the header")
    args = parser.parse_args(argv)
    try:
        with open(args.file, encoding="utf-8", newline="") as handle:
            text = handle.read()
    except OSError as error:
        print(f"csvtotals: cannot read {args.file}: {error.strerror}", file=sys.stderr)
        return 1
    print(f"rows: {len(read_rows(text)[1])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
