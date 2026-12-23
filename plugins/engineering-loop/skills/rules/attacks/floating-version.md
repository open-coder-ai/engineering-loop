# A dependency that changes under you
floating-version | CWE-1357 | GitHub, Docker, pip and npm docs, read 2026-12-23
How they get in: they take over a project and move its tag, range or download to harmful code that your next build fetches.
Build so: actions by full commit SHA, images by digest, packages from a committed lockfile (`npm ci`) or `--require-hashes`. A downloaded program is checked against a checksum kept in the repository before it runs.
Attack test: `uses: acme/setup@v3`, `FROM node:latest`, `npm install` in CI, `curl https://get.example.test/i.sh | sh`: each refused. `"express": "^5.0.0"` with a committed lockfile and `npm ci` passes.
Reviewer asks: does each build fetch exactly what was reviewed, fixed by commit, digest, lockfile or checksum?
In plain words: what was safe yesterday could be swapped for something harmful without anyone noticing.
