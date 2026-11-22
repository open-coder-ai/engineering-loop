"""Count how often each word appears in a text."""
import re

WORD = re.compile(r"[a-z0-9']+")


def count_words(text):
    """Return (word, count) pairs, most frequent first, equal counts in alphabetical order."""
    counts = {}
    for word in WORD.findall(text.lower()):
        counts[word] = counts.get(word, 0) + 1
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))


def render(pairs):
    """Return the lines to print for the pairs: the count, a space, the word."""
    return [f"{count} {word}" for word, count in pairs]
