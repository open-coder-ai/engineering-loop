# Fields the caller must not set
mass-assignment | CWE-915 | OWASP Mass Assignment Cheat Sheet, read 2026-12-23
How they get in: the caller adds fields such as `is_admin` or `price` to a request, and the program copies the whole body onto the record.
Build so: bind input to an explicit list of the fields this caller may write, and set owner, role, price and state on the server. Refuse unknown fields.
Attack test: add `is_admin: true`, `owner_id` of another user, `balance: 999999`, `verified: true`, and a nested `user.role`: each refused or without effect, stored values unchanged. An update of the display name alone passes.
Reviewer asks: does every write from a request take only fields named in the code?
In plain words: a user could give themselves rights, money or another person's things.
