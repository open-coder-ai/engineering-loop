# Backlog: tally

## M1: Counts

### W001: Count the lines
- After: none
- Kind: feature
- Goal: `python -m tally FILE` prints the number of lines of FILE.
- Must:
  - `python -m tally notes.txt` prints `lines: 3` for a file of three lines.
  - A file that cannot be read prints an error on the error output and exits with status 1.
- Not doing: counting words (W002).
- Goals: G1 · Rules: none · Decisions: D1
- Areas: none
- Human checks: none
- Size: about 2 tasks

### W002: Count the words
- After: W001
- Kind: feature
- Goal: `--words` also prints the number of words of FILE.
- Must:
  - `python -m tally notes.txt --words` prints `lines: N` and then `words: M`.
  - Without `--words` the output is exactly what W001 made.
- Not doing: any other option.
- Goals: G1 · Rules: none · Decisions: D1, D3
- Areas: none
- Human checks: H1
- Size: about 2 tasks

### W003: Print the version
- After: none
- Kind: feature
- Goal: `python -m tally --version` prints the version.
- Must:
  - `python -m tally --version` prints `tally 0.1` and exits with status 0.
- Not doing: reading a file when `--version` is given.
- Goals: G2 · Rules: none · Decisions: D1
- Areas: none
- Human checks: none
- Size: about 1 task
