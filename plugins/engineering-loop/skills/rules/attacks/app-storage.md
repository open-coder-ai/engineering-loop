# Secrets a phone app leaves readable
app-storage | CWE-922 | Android storage, Apple Keychain, read 2026-12-23
How they get in: another app, or someone with the files, reads a password or token the app wrote to shared or plain storage.
Build so: keep secrets in the Keychain, or encrypted under an Android Keystore key. Keep other private data in internal storage.
Attack test: sign in, then search external storage, preference files and `UserDefaults` for the token: absent. A saved theme setting there passes.
Reviewer asks: is every stored password, token or key in the Keychain or encrypted under a Keystore key?
In plain words: someone else could take over your account from what the app saved on the phone.
