"""The places a tar command writes, read from its words (for gate_trust)."""
import re


def tar_places(words):
    """Return what a tar command writes: the folder it extracts into (-C, --directory, only when it extracts) and
    the archive it creates or changes (-f, --file, only when it writes one); bundles are read in order."""
    found, index, letters = [], 0, ""
    while index < len(words):
        word = words[index]
        index += 1
        name, equals, value = word.partition("=")
        if name in ("--directory", "--file"):
            if not equals and index < len(words):
                value, index = words[index], index + 1
            found.append(("C" if name == "--directory" else "f", value))
        elif name in ("--extract", "--get", "--create", "--append", "--update", "--concatenate", "--delete"):
            letters += {"--extract": "x", "--get": "x", "--delete": "r"}.get(name, "c")
        elif re.fullmatch(r"-?[A-Za-z]+", word) and (word.startswith("-") or index == 1):
            letters += word.lstrip("-")
            for letter in word.lstrip("-"):
                if letter in "fC" and index < len(words):
                    found.append((letter, words[index]))
                    index += 1
    extracts, writes = "x" in letters, bool(set(letters) & set("cruA"))
    return [value for kind, value in found if kind == "C" and extracts or kind == "f" and writes]
