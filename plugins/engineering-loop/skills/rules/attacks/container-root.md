# A container that runs as root
container-root | CWE-250 | Docker building best practices, read 2026-12-23
How they get in: after breaking into the program inside, they already have full rights in the container and can change anything there.
Build so: end the final stage with `USER` set to a non-root account, created in the file or given by the base image. Do root-only setup before it.
Attack test: no `USER` on a root base image: refused. Last line `USER root` or `USER 0`: refused. `USER app` only in a build stage: refused. `apt-get install` as root followed by `USER app` passes.
Reviewer asks: does the final image start its process as a non-root user, or does the plan say why not?
In plain words: one bug could give an intruder the run of the whole container.
