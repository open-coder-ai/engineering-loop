# A sign-in cookie that is easy to take
session-cookie | CWE-1004 | MDN Secure cookie configuration, read 2026-12-23
How they get in: a session cookie without protections is read by page script, sent over plain HTTP or sent along from another site.
Build so: set sign-in cookies with `HttpOnly`, `Secure`, `SameSite=Lax` or `Strict`, and a limited lifetime. Use the `__Host-` prefix where one host is enough.
Attack test: sign in and read `Set-Cookie`: each flag present; `document.cookie` does not show the session; no cookie goes over `http://`. A theme cookie read by script passes without `HttpOnly`.
Reviewer asks: is every sign-in cookie set with HttpOnly, Secure and SameSite Lax or Strict?
In plain words: someone could steal the pass that keeps you signed in.
