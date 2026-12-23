import argparse


def main(argv=None):
    """Print the last lines of a file."""
    parser = argparse.ArgumentParser(prog="recent")
    parser.add_argument("path")
    parser.add_argument("--limit", type=int, default=10, help="how many lines to print")
    args = parser.parse_args(argv)
    with open(args.path, encoding="utf-8") as handle:
        for line in handle.read().splitlines()[-args.limit:]:
            print(line)


if __name__ == "__main__":
    main()
