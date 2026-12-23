# An admin action that any user can call
admin-action | CWE-862 | OWASP API5:2023, read 2026-12-23
How they get in: a plain user sends the request behind an admin button, or swaps the method or path, and no role is checked there.
Build so: deny by default, and have the server require the named right on each privileged action, whichever route or method reaches it. Read the role from the server's own records.
Attack test: as a plain user, call an admin path, its DELETE or PUT form, and a bulk or export variant; send `role=admin` in a header or body: all 403, nothing changes. An admin passes, and a plain user still changes their own settings.
Reviewer asks: does each privileged action check the caller's right on the server before it acts?
In plain words: any customer could delete accounts, see everyone's data or make themselves boss.
