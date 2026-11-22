# Use case: show only the most frequent words

`wordcount` prints every word in a file with how often it appears. On a long file that is too much to read. I want
to ask for just the top few:

    python -m wordcount notes.txt --top 3

should print the three most frequent words and nothing else, most frequent first. When two words appear the same
number of times, the one that comes first in the alphabet goes first, so the output is the same every time.

If I ask for fewer than one word (`--top 0`, `--top -2`), that is a mistake: say so on the error output and exit
with status 2, printing no words.

If I ask for more words than the file has, print all of them.

Without `--top` nothing changes: the output is exactly what it is today.
