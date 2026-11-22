# wordcount

Counts how often each word appears in a text file.

    python -m wordcount notes.txt

prints one line per word, `count word`, most frequent first; words with the same count are in alphabetical order.
Words are compared without regard to case.

Tests: `python -m unittest discover -s tests`
