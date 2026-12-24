# A secret copied into a log or an error reply
secret-in-log | CWE-532 | OWASP Logging and Error Handling Cheat Sheets, read 2026-12-23
How they get in: they read logs, or provoke an error, and find a token, password or internal detail written out.
Build so: log named, harmless fields, with secrets removed or masked. Answer callers with a generic error and keep the detail in the server log, also masked.
Attack test: sign in with password `made-up-pw-1`, send token `made-up-token-2`, force a failure: neither value in log or reply, no stack trace in the reply. Logging the user id and `tokens_used=812` passes.
Reviewer asks: is every log line and error reply free of secrets, whole request objects and internal error text to callers?
In plain words: someone who sees the logs or an error page could take over a user's account.
