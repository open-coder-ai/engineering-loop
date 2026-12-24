# A file name that leaves its folder
path-traversal | CWE-22 | OWASP Path Traversal, read 2026-12-23
How they get in: a file name from outside holds `../`, an absolute path or a link, and the program opens what it points to.
Build so: join, resolve links, then check that the result lies under the caller's own folder, compared as the file system compares (case too), directly before opening. Refuse; do not repair the name.
Attack test: `../../secret`, an absolute path, a link inside the folder that points out, `..%2fsecret` through the web layer, `mine/../theirs`, a blocked `.env` asked as `.ENV`: refused, nothing read. `v1..2.txt` passes.
Reviewer asks: is every open of an outside name preceded by a check of the resolved path?
In plain words: a visitor could read files on the server that were never meant for them.
