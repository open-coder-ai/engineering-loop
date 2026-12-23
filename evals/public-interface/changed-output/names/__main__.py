import sys


def main(argv=None):
    """Print the names of a file, one per line."""
    path = (sys.argv[1:] if argv is None else argv)[0]
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                print(line.split(",")[0].strip())


if __name__ == "__main__":
    main()
