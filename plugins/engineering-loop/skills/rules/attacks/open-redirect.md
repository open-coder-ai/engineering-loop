# A link on your site that leads to theirs
open-redirect | CWE-601 | OWASP Unvalidated Redirects, read 2026-12-23
How they get in: a `next` or `return` value holds a foreign address, and the app sends the browser there after sign-in or another step.
Build so: map a key to a known target, or parse the value and accept only a local path or an exactly listed origin. Otherwise go to a fixed page.
Attack test: `https://evil.example`, `//evil.example`, `/\evil.example`, `https://app.example.com@evil.example`: each lands on the default page. `/orders/7?tab=2` is followed.
Reviewer asks: is every redirect target from outside checked as a local path or against an exact list?
In plain words: a link that looks like yours could drop users on a fake sign-in page.
