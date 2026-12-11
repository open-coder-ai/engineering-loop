# Decisions: tally
| ID | Decision | Options rejected | Why | Basis |
| --- | --- | --- | --- | --- |
| D1 | Python standard library only | a third-party parser | nothing to install | the dry run's case |
| D2 | `--version` is an option, not a file name: `python -m tally --version` prints the version and does not count a file named `--version` | counting a file named `--version` | print-version requires it, and a file named `--version` is not a real use | the dry run's case |
| D3 | `--words` is an option, not a file name: `python -m tally --words` does not count a file named `--words`; what it does with no file is count-words's to define | counting a file named `--words` | count-words requires it, and a file named `--words` is not a real use | the dry run's case |

## Stack
| Part | Choice | Fixed or swappable |
| --- | --- | --- |
| language | Python | fixed |

## Allowed dependencies
none
