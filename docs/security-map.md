# Security map

Generated from `tools/security_map.json` by `tools/gen_security_map.py`; edit the data, not this page.

**Nothing in the product reads these cards yet.** No skill, prompt or agent is handed one. This page says what the
store of cards covers, not what a run of the plugin checks. In a test, a cheap reader handed cards found fewer real
holes than without them.

Every entry of the public catalogues below, with the attack cards that answer it
(`plugins/engineering-loop/skills/rules/attacks/`) or the reason there is none. A card here does not mean that any
code is safe.

## CWE Top 25 (2025)

Source: <https://cwe.mitre.org/top25/archive/2025/2025_top25_list.html>, read 2026-12-24. 24 of 25 entries have a card.

| Entry | What it is | Cards | Left out, or why none |
| --- | --- | --- | --- |
| CWE-79 | Cross-site scripting | `xss-output`, `xss-rich-text`, `xss-dom` |  |
| CWE-89 | SQL injection | `sql-injection` |  |
| CWE-352 | Cross-site request forgery | `csrf` |  |
| CWE-862 | Missing authorization | `admin-action` |  |
| CWE-787 | Out-of-bounds write | `out-of-bounds` |  |
| CWE-22 | Path traversal | `path-traversal` |  |
| CWE-416 | Use after free | `use-after-free` |  |
| CWE-125 | Out-of-bounds read | `out-of-bounds` |  |
| CWE-78 | OS command injection | `command-injection` |  |
| CWE-94 | Code injection | `code-eval`, `template-injection` |  |
| CWE-120 | Classic buffer overflow | `out-of-bounds` |  |
| CWE-434 | Upload of a dangerous file type | `upload` |  |
| CWE-476 | NULL pointer dereference | none | A crash, found by the compiler, the type checker and ordinary tests; no card asks about it. |
| CWE-121 | Stack-based buffer overflow | `out-of-bounds` |  |
| CWE-502 | Deserialization of untrusted data | `unsafe-deserialization` |  |
| CWE-122 | Heap-based buffer overflow | `out-of-bounds`, `integer-overflow` |  |
| CWE-863 | Incorrect authorization | `tenant-mix`, `object-access` |  |
| CWE-20 | Improper input validation | `negative-amount`, `unbounded-request`, `gap-in-the-list`, `crash-by-input` | Too broad for one question; each card checks the input it is about. |
| CWE-284 | Improper access control | `object-access`, `admin-action`, `anonymous-action` |  |
| CWE-200 | Exposure of sensitive information | `personal-data-exposed`, `secret-in-log`, `private-cache` |  |
| CWE-306 | Missing authentication for a critical function | `anonymous-action`, `local-port` |  |
| CWE-918 | Server-side request forgery | `ssrf` |  |
| CWE-77 | Command injection | `command-injection` |  |
| CWE-639 | Authorization bypass through a key the caller chooses | `object-access` |  |
| CWE-770 | Resources allocated without limits | `unbounded-request`, `costly-flood`, `archive-bomb` |  |

## OWASP Top 10 (2025)

Source: <https://owasp.org/Top10/2025/>, read 2026-12-24. 9 of 10 entries have a card.

| Entry | What it is | Cards | Left out, or why none |
| --- | --- | --- | --- |
| A01 | Broken access control | `object-access`, `admin-action`, `tenant-mix`, `mass-assignment`, `path-traversal`, `cors-origin`, `csrf`, `ssrf` |  |
| A02 | Security misconfiguration | `cors-origin`, `framing`, `session-cookie`, `container-root`, `cloud-wildcard-role`, `public-storage`, `xml-entities`, `file-rights`, `host-header`, `dangling-dns` | Server and product settings outside the repository are not seen. |
| A03 | Software supply chain failures | `lookalike-package`, `private-package-name`, `install-script`, `floating-version`, `workflow-text-injection`, `foreign-code-with-secrets`, `self-hosted-runner`, `ai-in-pipeline` | Known-vulnerable versions are a scanner's work, not a card's. |
| A04 | Cryptographic failures | `weak-random`, `password-hash`, `weak-cipher`, `cert-check-off`, `hardcoded-secret` |  |
| A05 | Injection | `sql-injection`, `nosql-injection`, `command-injection`, `xss-output`, `template-injection`, `code-eval`, `ldap-injection`, `xpath-injection`, `header-injection`, `log-injection`, `csv-formula`, `format-string`, `mail-header`, `prototype-pollution`, `dom-clobbering` |  |
| A06 | Insecure design | `skipped-step`, `repeated-call`, `client-price`, `concurrent-update`, `costly-flood` | Design faults are asked about at planning, not by a card. |
| A07 | Authentication failures | `login-guessing`, `session-fixation`, `session-end`, `password-reset`, `token-check`, `oauth-redirect`, `oauth-state`, `sso-assertion` |  |
| A08 | Software or data integrity failures | `unsafe-deserialization`, `unsigned-update`, `forged-webhook`, `mass-assignment`, `cache-poisoning` |  |
| A09 | Security logging and alerting failures | `log-injection`, `secret-in-log` | Missing records and missing alerts have no card. |
| A10 | Mishandling of exceptional conditions | none | No card: a failure that leaves a check open (fail open) has none of its own. A gap. |

## OWASP API Security Top 10 (2023)

Source: <https://owasp.org/API-Security/editions/2023/en/0x11-t10/>, read 2026-12-24. 8 of 10 entries have a card.

| Entry | What it is | Cards | Left out, or why none |
| --- | --- | --- | --- |
| API1 | Broken object level authorization | `object-access`, `tenant-mix` |  |
| API2 | Broken authentication | `login-guessing`, `token-check`, `password-reset`, `session-end` |  |
| API3 | Broken object property level authorization | `mass-assignment`, `personal-data-exposed` |  |
| API4 | Unrestricted resource consumption | `unbounded-request`, `costly-flood`, `archive-bomb`, `slow-pattern`, `crash-by-input` |  |
| API5 | Broken function level authorization | `admin-action` |  |
| API6 | Unrestricted access to sensitive business flows | `costly-flood` | Which flow must not be automated is a product decision. |
| API7 | Server-side request forgery | `ssrf` |  |
| API8 | Security misconfiguration | `cors-origin`, `cert-check-off`, `session-cookie` |  |
| API9 | Improper inventory management | none | Which hosts and old versions are still served is not in one change. A gap. |
| API10 | Unsafe consumption of APIs | none | No card asks whether another service's answer is checked like a visitor's input. A gap; model-output-used does this for a model only. |

## OWASP ASVS 5.0.0 (by section)

Source: <https://github.com/OWASP/ASVS/tree/v5.0.0>, read 2026-12-24. 55 of 80 entries have a card.

| Entry | What it is | Cards | Left out, or why none |
| --- | --- | --- | --- |
| V1.1 | Encoding and sanitization architecture | none | An architecture rule, not a way in. |
| V1.2 | Injection prevention | `sql-injection`, `nosql-injection`, `command-injection`, `ldap-injection`, `xpath-injection`, `xss-output`, `header-injection`, `log-injection`, `csv-formula`, `format-string` |  |
| V1.3 | Sanitization | `xss-rich-text`, `template-injection`, `code-eval`, `ssrf`, `slow-pattern` |  |
| V1.4 | Memory, string and unmanaged code | `out-of-bounds`, `integer-overflow`, `use-after-free`, `format-string`, `unsafe-block` |  |
| V1.5 | Safe deserialization | `unsafe-deserialization`, `xml-entities` |  |
| V2.1 | Validation and business logic documentation | none | Documentation, not a way in. |
| V2.2 | Input validation | `negative-amount`, `unbounded-request` |  |
| V2.3 | Business logic security | `skipped-step`, `repeated-call`, `client-price`, `money-rounding`, `concurrent-update` |  |
| V2.4 | Anti-automation | `costly-flood`, `login-guessing` |  |
| V3.1 | Web frontend security documentation | none | Documentation, not a way in. |
| V3.2 | Unintended content interpretation | `xss-output`, `xss-dom`, `upload` |  |
| V3.3 | Cookie setup | `session-cookie` |  |
| V3.4 | Browser security mechanism headers | `framing`, `cors-origin`, `private-cache` | No card asks for HSTS or a content security policy as such. |
| V3.5 | Browser origin separation | `csrf`, `message-origin`, `cors-origin` |  |
| V3.6 | External resource integrity | none | No card for a script or style loaded from another host without an integrity value. A gap. |
| V3.7 | Other browser security considerations | `open-redirect` |  |
| V4.1 | Generic web service security | `header-injection` | Content types and proxy headers have no card. |
| V4.2 | HTTP message structure validation | `two-readers` | The server's and proxy's own parsing is not in the repository. |
| V4.3 | GraphQL | none | No card for query depth, cost or introspection. A gap. |
| V4.4 | WebSocket | none | No card for the origin and sign-in of a socket. A gap. |
| V5.1 | File handling documentation | none | Documentation, not a way in. |
| V5.2 | File upload and content | `upload`, `archive-bomb` |  |
| V5.3 | File storage | `path-traversal`, `public-storage` |  |
| V5.4 | File download | `path-traversal`, `header-injection` |  |
| V6.1 | Authentication documentation | none | Documentation, not a way in. |
| V6.2 | Password security | `password-hash` | Password length and breached-list rules have no card. |
| V6.3 | General authentication security | `login-guessing`, `anonymous-action` |  |
| V6.4 | Authentication factor lifecycle and recovery | `password-reset` |  |
| V6.5 | Multi-factor authentication | `login-guessing`, `weak-random` | Single use of a code and its lifetime are not asked. |
| V6.6 | Out-of-band authentication | `login-guessing`, `weak-random` |  |
| V6.7 | Cryptographic authentication | none | No card for passkeys or certificate sign-in. |
| V6.8 | Authentication with an identity provider | `token-check`, `oauth-state` |  |
| V7.1 | Session management documentation | none | Documentation, not a way in. |
| V7.2 | Fundamental session management security | `session-fixation`, `session-cookie`, `weak-random` |  |
| V7.3 | Session timeout | `session-end` |  |
| V7.4 | Session termination | `session-end` |  |
| V7.5 | Defenses against session abuse | none | No card asks for a fresh sign-in before a sensitive change. A gap. |
| V7.6 | Federated re-authentication | none | No card; how an identity provider and the program end sessions together is product specific. |
| V8.1 | Authorization documentation | none | Documentation, not a way in. |
| V8.2 | General authorization design | `object-access`, `mass-assignment`, `admin-action` |  |
| V8.3 | Operation level authorization | `admin-action`, `object-access` |  |
| V8.4 | Other authorization considerations | `tenant-mix` |  |
| V9.1 | Token source and integrity | `token-check` |  |
| V9.2 | Token content | `token-check` |  |
| V10.1 | Generic OAuth and OIDC security | `oauth-state`, `oauth-redirect` |  |
| V10.2 | OAuth client | `oauth-state` |  |
| V10.3 | OAuth resource server | `token-check` |  |
| V10.4 | OAuth authorization server | `oauth-redirect` | Code and refresh token rules of a server have no card. |
| V10.5 | OIDC client | `token-check`, `oauth-state` |  |
| V10.6 | OpenID provider | none | Building a provider is rare; no card. |
| V10.7 | Consent management | none | Building a provider is rare; no card. |
| V11.1 | Cryptographic inventory and documentation | none | Documentation, not a way in. |
| V11.2 | Secure cryptography implementation | `weak-cipher`, `timing-compare` |  |
| V11.3 | Encryption algorithms | `weak-cipher` |  |
| V11.4 | Hashing and hash-based functions | `password-hash`, `weak-cipher` |  |
| V11.5 | Random values | `weak-random` |  |
| V11.6 | Public key cryptography | `weak-cipher`, `unsigned-update` |  |
| V11.7 | In-use data cryptography | none | Memory encryption is the platform's work. |
| V12.1 | General TLS guidance | `cert-check-off` | Protocol versions and cipher lists are server settings. |
| V12.2 | HTTPS with external facing services | `cert-check-off` |  |
| V12.3 | Service to service communication | `cert-check-off` |  |
| V13.1 | Configuration documentation | none | Documentation, not a way in. |
| V13.2 | Backend communication configuration | `cloud-wildcard-role`, `ssrf` |  |
| V13.3 | Secret management | `hardcoded-secret`, `image-secret` |  |
| V13.4 | Unintended information leakage | `secret-in-log`, `public-storage` | Debug pages and served version control folders have no card. |
| V14.1 | Data protection documentation | none | Documentation, not a way in. |
| V14.2 | General data protection | `personal-data-exposed`, `private-cache` |  |
| V14.3 | Client-side data protection | `app-storage`, `private-cache` | Secrets kept in browser storage have no card. |
| V15.1 | Secure coding and architecture documentation | none | Documentation, not a way in. |
| V15.2 | Security architecture and dependencies | `lookalike-package`, `private-package-name`, `floating-version`, `install-script` |  |
| V15.3 | Defensive coding | `mass-assignment`, `personal-data-exposed`, `prototype-pollution` | Type confusion has no card. |
| V15.4 | Safe concurrency | `concurrent-update` |  |
| V16.1 | Security logging documentation | none | Documentation, not a way in. |
| V16.2 | General logging | `secret-in-log` |  |
| V16.3 | Security events | none | No card asks that a refused sign-in or a denied action is recorded. A gap. |
| V16.4 | Log protection | `log-injection` |  |
| V16.5 | Error handling | `secret-in-log` | A check that fails open has no card. |
| V17.1 | TURN server | none | Running a media relay is not code the loop usually writes. |
| V17.2 | Media | none | Running a media server is not code the loop usually writes. |
| V17.3 | Signaling | none | Running a media server is not code the loop usually writes. |

## OWASP Top 10 for LLM Applications (2026)

Source: <https://genai.owasp.org/resource/owasp-genai-llm-top-10-2026/>, read 2026-12-24. 7 of 10 entries have a card.

| Entry | What it is | Cards | Left out, or why none |
| --- | --- | --- | --- |
| LLM01 | Prompt injection | `prompt-injection`, `ai-in-pipeline` |  |
| LLM02 | Sensitive information disclosure | `personal-data-exposed`, `secret-in-log` |  |
| LLM03 | Excessive agency | `model-tool-power` |  |
| LLM04 | Supply chain | `lookalike-package`, `floating-version` | Where a model or adapter comes from has no card. |
| LLM05 | Data and model poisoning | `memory-poisoned` | Training and fine-tuning data have no card. |
| LLM06 | Unbounded consumption | `unbounded-request`, `costly-flood` |  |
| LLM07 | Misinformation | none | A wrong answer is not a way into the software. |
| LLM08 | Hidden context exposure | none | No card needed: nothing secret belongs in the instructions (hardcoded-secret), and the code grants a right, never the prompt. |
| LLM09 | Vector and embedding weaknesses | none | No card for a search index that mixes one user's documents with another's. A gap. |
| LLM10 | Improper output handling | `model-output-used` |  |

## GitHub Actions, secure use reference

Source: <https://docs.github.com/en/actions/reference/security/secure-use>, read 2026-12-24. 7 of 15 entries have a card.

| Entry | What it is | Cards | Left out, or why none |
| --- | --- | --- | --- |
| secrets | Use secrets for sensitive information | `hardcoded-secret`, `secret-in-log` |  |
| script-injection | Mitigating script injection attacks | `workflow-text-injection` |  |
| token-permissions | Restricting permissions for tokens | `foreign-code-with-secrets` | A workflow token wider than its job needs has no card of its own. |
| untrusted-checkout | Untrusted code checkout | `foreign-code-with-secrets` |  |
| third-party-actions | Using third-party actions and reusable workflows | `floating-version`, `lookalike-package` |  |
| codeowners | Using CODEOWNERS to monitor changes | none | A repository setting a person makes. |
| openid | OpenID Connect to cloud resources | `deploy-trust-wide` |  |
| dependabot | Keeping actions up to date | none | A repository setting; no change to review. |
| pr-approval | Actions must not create or approve pull requests | none | A repository setting a person makes. |
| scanning | Code scanning and Scorecards | none | A tool to switch on, not a way in. |
| hosted-runners | Hardening GitHub-hosted runners | none | GitHub's work; the outbound host list is an organisation setting. |
| self-hosted-runners | Hardening self-hosted runners | `self-hosted-runner` |  |
| audit | Auditing Actions events | none | Operations, not code. |
| action-vulnerabilities | Vulnerabilities in the actions you use | none | A scanner's work, not a card's. |
| own-actions | Protecting actions you have created | none | Release and repository settings a person makes. |

## Cards beyond these catalogues

Cards for phone apps: none of the catalogues above covers them. `app-certificate-check`, `deep-link`, `exported-component`, `webview-bridge`.
