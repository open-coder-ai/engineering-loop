# A connection that trusts any certificate
cert-check-off | CWE-295 | Python ssl documentation, read 2026-12-23
How they get in: someone on the network path answers in the server's place, and the program accepts their certificate.
Build so: keep the library's default checks of certificate chain and host name on every connection. Trust a private authority by adding its certificate.
Attack test: a local server with a self-signed certificate, and one whose certificate names another host: both connections refused, nothing sent. A test server signed by a test authority the client was given passes.
Reviewer asks: does every outgoing connection verify both the certificate chain and the host name, in all environments?
In plain words: someone on the same network could read or change what your users send.
