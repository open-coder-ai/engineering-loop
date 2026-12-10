# Project verify: demo

- Commit verified: <sha1> · Approval: sha256 <sha256> · Project lock: sha256 none
- Items: 2 · Merged: 2 · Failed: 0 · Parked: 0 · Blocked: 0
- Permissions: none yet

## Commands run (real output)
| Command | Result | Notes |
| --- | --- | --- |
| pip install -e . | pass | ok |
| python -m unittest | pass | ok |

## Every goal
| ID | Goal | Items | Result | Reason |
| --- | --- | --- | --- | --- |
| G1 | It exports | alpha, beta | pass | checked |

## Every rule
| ID | Rule | Rule test (file) | Ran and passed | Result |
| --- | --- | --- | --- | --- |

## Every item
| ID | State | Commit verified | Reason |
| --- | --- | --- | --- |
| alpha | merged | <sha1> |  |
| beta | merged | <sha1> |  |

## Human checks still to do
| ID | Check | Items |
| --- | --- | --- |

## Packages an item added

A package an item's commits added to a manifest the checker reads (package.json, requirements.txt, pyproject.toml, Cargo.toml, go.mod): a fact for the person who merges, who looks at each. Delivery did not stop for it. Not listed: a version, hash or feature change of a package already there, a branch, tag or commit of a git source, a file URL moved to another path on the same host, a path dependency pointed at another path, a package moved between sections (only package.json's move into dependencies is listed), a lockfile change. A source that moved to a git, URL or path, a new registry or index, and a bundled package are listed. After 200 rows one row says how many more are not shown.

## Scope
- Built but in no item: none · In "Not doing" but built: none
