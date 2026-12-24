# A forbidden list that misses one spelling
gap-in-the-list | CWE-184 | CWE-184, OWASP Input Validation, read 2026-12-24
How they get in: your check names what is forbidden, and they write that thing another way: other case, encoding or alias.
Build so: accept only listed or exactly shaped values. Bring a value into one form first, then check and use that form.
Attack test: where `127.0.0.1` or `.php` is forbidden, try `0.0.0.0`, `[::1]`, `a.PhP`, `%2e%2e`: each refused as not allowed. A listed `Report.PDF`, where case does not matter, and a block list of banned user ids pass.
Reviewer asks: is every safety check on outside text more than a list of what is forbidden?
In plain words: a stranger could slip past your filter by writing the same thing differently.
