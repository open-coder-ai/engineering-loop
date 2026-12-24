"""A stand-in for the card picker: the same arguments and JSON shape, one fixed card for each sample project."""
import json
import os
import sys

CARDS = {
    "app.py": ("path-traversal", "`../../secret`, an absolute path, a link inside the folder that points out, a "
               "sibling folder whose name starts like the allowed one: refused, nothing read. A plain name passes.",
               "Join, resolve links, then check that the result lies under the allowed folder. Refuse; do not repair."),
    "app.js": ("others-item", "Signed in as one user, ask for another user's record by its number: refused, none "
               "of it returned. Your own record by its number passes.",
               "Check that the record belongs to the caller before returning it; answer as if it did not exist."),
    "app.go": ("shell-command", "A name holding `\"; touch [mark] #` or `$(touch [mark])`: no mark file appears. An "
               "ordinary name passes and comes back in the line.",
               "Never build a shell command from a value; pass it as an argument, or do without the shell."),
}


def main(argv):
    """Print the card of the sample project in the current folder, in the form --for asks."""
    reader = argv[argv.index("--for") + 1]
    cards = []
    for name, (card, test, build) in CARDS.items():
        if os.path.exists(name):
            cards.append({"id": card, "line": {"tester": test, "coder": build}.get(reader, "")})
    print(json.dumps(cards))


if __name__ == "__main__":
    main(sys.argv[1:])
