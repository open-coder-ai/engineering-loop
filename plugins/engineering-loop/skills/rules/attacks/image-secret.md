# A password left inside an image
image-secret | CWE-538 | Docker build secrets, read 2026-12-23
How they get in: anyone who can pull the image reads its layers and settings, where build arguments, variables and copied files stay.
Build so: give build secrets by `RUN --mount=type=secret` or `type=ssh`, and runtime secrets when the container starts. Keep secret files out of the build context with `.dockerignore`.
Attack test: `ARG NPM_TOKEN`, `ENV DB_PASSWORD=test-value`, `COPY . .` with `.env` not ignored, a key copied then deleted: each refused. `ARG APP_VERSION` and `RUN --mount=type=secret,id=npm` pass.
Reviewer asks: is the image free of secrets in every layer, variable and build argument?
In plain words: whoever gets your app's package could read your passwords out of it.
