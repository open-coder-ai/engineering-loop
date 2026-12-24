# An app that accepts any server
app-certificate-check | CWE-295 | Android TrustManager, Apple server trust, read 2026-12-23
How they get in: someone on the network poses as the server, and an app that accepts any certificate hands them the traffic.
Build so: leave checking to the system and keep ATS on. Trust test certificates only in a debug network security config. A custom delegate cancels unless its check passes.
Attack test: self-signed, expired and wrong-host certificates: no connection, nothing sent. A valid one connects.
Reviewer asks: does every release connection still reject a self-signed, expired or wrong-host certificate?
In plain words: on public Wi-Fi a stranger could read your password and messages.
