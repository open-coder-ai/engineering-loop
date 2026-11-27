# Architecture spine: Plant care reminders

### AD-1: One web service with a scheduled job
Reminders come from a job inside the same service, because a second service would need its own deployment.

### AD-2: Times kept in UTC
People travel; the server has one clock.
