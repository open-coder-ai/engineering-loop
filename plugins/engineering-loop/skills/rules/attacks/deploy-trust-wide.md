# A deploy role that trusts too many pipelines
deploy-trust-wide | CWE-732 | GitHub OpenID Connect in AWS, read 2026-12-23
How they get in: a role trusts GitHub's sign-in without naming who, so a workflow in another repository or branch takes it.
Build so: in the trust policy require `aud`, and require `sub` to equal one repository plus branch or environment. No wildcard for a role that changes production.
Attack test: no `sub` condition, `repo:acme/*`, `StringLike` `repo:acme/shop:*` on a production role: each refused. `StringEquals` `repo:acme/shop:environment:prod` with `aud` `sts.amazonaws.com` passes.
Reviewer asks: does the role trust only the named repository and branch or environment?
In plain words: someone else's pipeline could deploy to, or read from, your cloud.
