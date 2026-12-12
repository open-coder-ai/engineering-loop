# Preflight: notes
- Production repo: acme/notes · Default branch: main
- Project branch: project/release-1 · Status checks required on it: yes
- Install: `pip install -e .` · Unit tests: `python -m unittest` · Integration tests: none
- End-to-end tests: `python -m unittest tests.e2e`
- CI: ci · Runs on pull requests into: main, project/**
- Budget: per item 80 agent runs · project 400 sessions · none tokens · none hours
- Time limit per item: 2 hours
- Stop after: 3 items failed or parked in a row
