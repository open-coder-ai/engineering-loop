"""The README keeps its note on a stranger's code, with its three points; the wording may change."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# what each line of the note has to say, in lower case
HEADING = ("stranger", "code", "before you use this plugin")
POINTS = (("where the code comes from", "before you start"), ("throwaway", "container"), ("up to date",))


def quoted_blocks(text):
    """Return each run of quoted lines as a list of lower-case lines without the quote mark."""
    blocks, current = [], []
    for line in [*text.splitlines(), ""]:
        if line.startswith(">"):
            current.append(line[1:].strip().lower())
        elif current:
            blocks.append(current)
            current = []
    return blocks


def missing(text):
    """Return what the note lacks: the block itself, or each of its points that no list line says."""
    block = next((b for b in quoted_blocks(text) if all(word in " ".join(b) for word in HEADING)), None)
    if block is None:
        return ["the note"]
    bullets = [line for line in block if line.startswith("- ")]
    return [" + ".join(words) for words in POINTS if not any(all(w in line for w in words) for line in bullets)]


class StrangersCode(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            self.readme = handle.read()

    def test_the_readme_has_the_note_and_its_three_points(self):
        self.assertEqual(missing(self.readme), [])

    def test_a_readme_without_the_note_or_one_point_is_seen(self):
        self.assertEqual(missing("# Loop\n\nNo note.\n"), ["the note"])
        lines = self.readme.splitlines()
        gone = [line for line in lines if not (line.startswith(">") and "throwaway" in line)]
        self.assertEqual(missing("\n".join(gone)), ["throwaway + container"])


if __name__ == "__main__":
    unittest.main()
