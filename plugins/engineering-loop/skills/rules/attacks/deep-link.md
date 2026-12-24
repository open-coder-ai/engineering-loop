# A link that drives the app
deep-link | CWE-939 | Android deep links, Apple URL schemes, read 2026-12-23
How they get in: a page or app opens your link with its own values, or claims your scheme and receives it.
Build so: use verified App Links or universal links. Allow only listed actions and values. Check sign-in, and confirm with the user before a change.
Attack test: unknown path, `url=https://evil.example`, id `../x`, a delete link while signed out: nothing done. `/product/42` opens.
Reviewer asks: is every link value checked against what is allowed before the app acts on it?
In plain words: tapping a stranger's link could make the app act in your name.
