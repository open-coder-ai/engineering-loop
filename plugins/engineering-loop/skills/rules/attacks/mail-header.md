# A contact form that sends their mail
mail-header | CWE-93 | OWASP WSTG 4.2 IMAP SMTP Injection, PHP mail manual, read 2026-12-24
How they get in: an address, name or subject from a form holds a line break or a second address, and your server mails whoever they add.
Build so: let the code fix the recipients and the sending address. Refuse CR or LF in every outside header value, and accept exactly one address where one is meant.
Attack test: subject `Hi%0d%0aBcc: a@example.net`, email `a@example.net, b@example.net`, a name with a bare `\n`: each refused, nothing sent. Line breaks in the message body, and one address in `Reply-To`, pass.
Reviewer asks: is every outside value kept from adding a header line or a recipient?
In plain words: strangers could send spam in your name until mail services block your real mail.
