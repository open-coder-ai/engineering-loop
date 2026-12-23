# A local port that obeys strangers
local-port | CWE-306 | CWE-306, CWE-1327, MCP transports, read 2026-12-23
How they get in: a helper server listens to the whole network, or asks no proof, so another machine or a web page commands it.
Build so: bind to `127.0.0.1`, require a secret made at each start, and refuse any `Origin` not on the list.
Attack test: a call from another machine, without the secret, with a wrong one, with `Origin: https://evil.example`: nothing done. The own client works.
Reviewer asks: does every command on the port need proof of the caller, and refuse foreign web origins?
In plain words: a website you visit could steer a program on your computer.
