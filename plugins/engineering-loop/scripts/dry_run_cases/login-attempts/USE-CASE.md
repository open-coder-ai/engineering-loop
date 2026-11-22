# Use case: lock an account after three failed logins

`loginguard` lets anyone guess a password as often as they like. I want an account to lock itself after three failed
logins in a row.

- After the third wrong password in a row for a registered user, that account is locked.
- A locked account refuses every login, including one with the right password. `login` returns `False`, exactly as
  for a wrong password, so a caller cannot tell the two apart from the return value.
- `store.is_locked(username)` returns `True` for a locked account and `False` for every other user name, including
  user names that are not registered.
- A successful login resets the count: two wrong passwords, then the right one, then two wrong ones is not a lock.
- `store.unlock(username)` clears the lock and the count. Unlocking a user name that is not locked, or not
  registered, does nothing and does not raise.
- Failed logins for a user name that is not registered are not counted and never create state.
- The password comparison must stay constant-time, and checking a locked account must not skip the password hashing
  work in a way that makes it faster than a wrong password on an open account.

Registering, and logging in to an account that is not locked, behave exactly as they do today.
