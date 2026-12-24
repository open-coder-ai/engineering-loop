# Loading data that creates any object it likes
unsafe-deserialization | CWE-502 | OWASP Deserialization, read 2026-12-23
How they get in: stored or sent bytes name the classes to build, and building them runs code, as with pickle or unsafe YAML.
Build so: read outside data as plain data (JSON, safe YAML) and build known types from checked fields. If a native format must stay, allow only listed classes and limit size.
Attack test: a pickle, a YAML `!!python/name:os.sep` tag, a type field naming an unlisted class, an oversized payload: refused, no object built. A normal saved record loads.
Reviewer asks: does every load of outside data build only types that the code lists?
In plain words: a crafted upload or cookie could run code on your server.
