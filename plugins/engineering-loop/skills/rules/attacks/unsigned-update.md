# An update nobody verified
unsigned-update | CWE-494 | CWE-494, read 2026-12-23
How they get in: they swap the download on its server or on the way, and the program installs and runs theirs.
Build so: verify a signature with a public key already in the program before unpacking or running anything. Refuse unsigned or altered files.
Attack test: one byte changed, no signature, another key's signature, a new checksum served beside a changed file: refused, nothing run. The real release installs.
Reviewer asks: is a signature, checked with a key the program already holds, required before the download is used?
In plain words: an update could put a stranger's program on your computer.
