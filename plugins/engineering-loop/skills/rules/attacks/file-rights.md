# A file that others on the machine can read or change
file-rights | CWE-732/276 | CWE-732 and its examples, read 2026-12-24
How they get in: another account or app reads or rewrites a file the program made open to all, such as a key or a config.
Build so: set the narrowest mode when a file or folder is made. Secrets and settings are for the owner only. Refuse a key file that others can read.
Attack test: with umask `000`, make the key, config and log, then list modes: no other-read on secrets, no other-write anywhere. A public `index.html` at `0644` passes.
Reviewer asks: is every file holding a secret or steering the program open only as far as it must be?
In plain words: someone else on the same computer could read your keys or change what the program does.
