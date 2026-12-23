# Someone else's record by changing its number
object-access | CWE-639 | OWASP API1:2023, read 2026-12-23
How they get in: a signed-in caller puts another record's id in the address or body, and the program returns or changes it.
Build so: load every record named by the caller through the caller's own rights (owner, member, role), for read, write and delete alike. Refuse when the right is missing; random ids are no substitute.
Attack test: as user A, read, change and delete user B's id; a child id of B under A's parent; an id in the body that differs from the address: all refused, B's record unchanged. A reads A's own record, and a published record anyone may see, and passes.
Reviewer asks: is every load by a caller's id limited to what this caller may reach?
In plain words: a stranger could read or change your orders, files or messages.
