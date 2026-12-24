# One customer sees another customer's data
tenant-mix | CWE-863 | OWASP Multi-Tenant Security Cheat Sheet, read 2026-12-23
How they get in: a caller names another tenant in a header, field or subdomain, or a query, cache key or job forgets the tenant.
Build so: take the tenant from the verified sign-in and check membership. Put that tenant in every query, cache key, file path and queued job, and fail when it is missing.
Attack test: as tenant A, send B's tenant id in the header and body; ask for B's record id; list and search; warm a cache as B then read as A: no B data. No tenant context: refused. A's own list, and a truly shared catalogue, pass.
Reviewer asks: is every tenant-owned read, write and cache entry bound to the caller's verified tenant?
In plain words: one company using your product could see another company's records.
