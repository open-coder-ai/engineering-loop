import argparse


def main(argv=None):
    """Count the lines of a file."""
    parser = argparse.ArgumentParser(prog="tally")
    parser.add_argument("path")
    parser.add_argument("--out", help="write the count to this file")
    args = parser.parse_args(argv)
    with open(args.path, encoding="utf-8") as handle:
        count = str(sum(1 for _ in handle))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(count + "\n")
    else:
        print(count)


if __name__ == "__main__":
    main()
