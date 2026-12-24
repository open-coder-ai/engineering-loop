# Two calls at once
concurrent-update | CWE-362 | PostgreSQL Transaction Isolation, read 2026-12-23
How they get in: they send the same request twice together; both read the old balance or stock, and both pass the check.
Build so: check and change in one conditional update, or lock the row first. Refuse when no row changed.
Attack test: balance 100, two withdrawals of 80 at once: one refused, 20 left. Last seat, two bookings at once: one refused. Two withdrawals of 40: both pass.
Reviewer asks: does the database or a lock hold the checked value until it is changed?
In plain words: someone could spend the same money or take the same seat twice.
