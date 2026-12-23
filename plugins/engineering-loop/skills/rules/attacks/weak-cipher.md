# Encryption that does not protect
weak-cipher | CWE-327 | OWASP Cryptographic Storage Cheat Sheet, read 2026-12-23
How they get in: they read patterns or alter data protected by an old cipher, ECB mode, a reused nonce or no integrity check.
Build so: protect data with a maintained library's authenticated encryption, such as AES-GCM. Take a fresh nonce each time. Refuse any message whose check fails.
Attack test: encrypt `made-up text` twice: outputs differ. Flip one byte: decryption refused, nothing returned. DES, RC4 or ECB for new data: refused. MD5 of a file used only as a cache key passes.
Reviewer asks: is all data that must stay secret or unaltered protected by authenticated encryption with a fresh nonce?
In plain words: private data thought to be locked could be read or changed by someone who gets a copy.
