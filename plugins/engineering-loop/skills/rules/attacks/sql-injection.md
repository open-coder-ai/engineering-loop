# Outside text that rewrites a database query
sql-injection | CWE-89 | OWASP SQL Injection Prevention, read 2026-12-23
How they get in: a value holding quotes or SQL words is pasted into query text, and the database runs it as part of the query.
Build so: send values as bound parameters, also through an ORM's raw query. Take table, column and sort names from a fixed list in the code. Refuse any other name.
Attack test: the name `x' OR '1'='1` matches no row; a sort field `name; --` and an unknown column are refused; nothing changes in the tables. `O'Brien` is stored and found.
Reviewer asks: does every outside value reach the query as a bound parameter or a name from a fixed list?
In plain words: a visitor could read, change or delete other people's records.
