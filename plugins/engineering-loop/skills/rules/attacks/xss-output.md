# A visitor's text that becomes part of the page
xss-output | CWE-79 | OWASP XSS Prevention, read 2026-12-23
How they get in: text from a request or a stored record holds markup or script, and the server writes it into a page as it stands.
Build so: render with a template that escapes by default, or encode for the exact place (body, quoted attribute, script, URL). Keep outside values out of event handlers and raw style or script text.
Attack test: a name `<b id=x>`, a value `" onmouseover="x`, a search word `</script><i>`: each shows as typed, adds no element or attribute. `Tom & "Jo"` reads the same on screen.
Reviewer asks: is every outside value that reaches HTML escaped for the place where it lands?
In plain words: one user could run code in another user's browser and act as them.
