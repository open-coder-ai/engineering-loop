# A value that turns into a query operator
nosql-injection | CWE-943 | OWASP NoSQL Security, read 2026-12-23
How they get in: a request sends an object such as `{"$ne": ""}` where text was expected, or input is built into query or script text.
Build so: check the type of each value before it enters the filter, and pick field names in code. Refuse objects, lists and operators where one value is expected.
Attack test: password `{"$ne": ""}`, `{"$regex": ".*"}`, a `$where` key and a list in place of an id: all refused, no record returned. The text `$100` as a plain value passes.
Reviewer asks: is every outside value in a filter known to be a plain value of the expected type?
In plain words: someone could sign in without a password or list other people's data.
