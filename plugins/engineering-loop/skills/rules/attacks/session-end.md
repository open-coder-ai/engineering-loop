# A sign-in that never really ends
session-end | CWE-1464 | OWASP Session Management Cheat Sheet, read 2026-12-23
How they get in: someone who copied a cookie or refresh token keeps using it after the user signs out or changes their password.
Build so: end the session on the server at sign-out, and all other sessions and refresh tokens when the password changes. Give each session an idle and a total lifetime.
Attack test: save the token, sign out, replay it: 401. Change the password, replay a second device's token: 401. Move the clock past the total lifetime: 401. An active user inside both limits passes.
Reviewer asks: does the server end the session at sign-out, and every other session of that user when the password changes?
In plain words: on a shared or stolen device, someone could stay inside your account.
