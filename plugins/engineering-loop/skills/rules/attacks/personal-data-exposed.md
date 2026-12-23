# Personal details sent to someone who needs none
personal-data-exposed | CWE-359 | OWASP API Security 2023 API3, read 2026-12-23
How they get in: they read a reply, page or export that carries a whole record, more than the screen shows.
Build so: list by name the fields each audience receives, and build the reply from that list. Give others' personal details only where the caller may see them.
Attack test: ask for another member's public profile: no email, phone, birth date or password hash. Add a new private column to the record: it stays out. A signed-in user reading their own email passes.
Reviewer asks: is every reply or export holding personal data built from a named list of fields fit for its reader?
In plain words: strangers could collect your users' addresses, phone numbers or birth dates.
