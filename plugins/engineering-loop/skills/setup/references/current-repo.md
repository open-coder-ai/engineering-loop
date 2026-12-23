# Setup step 1: the current repo and GitHub access

Part of `engineering-loop:setup`.

- Work in the current repo. Confirm `git` works and find the default branch. Test GitHub access with a real
  call, never `gh auth status` (it reports no login where a proxy supplies the credential):
  `gh api "repos/[owner]/[repo]" --jq .full_name`, with the owner and name from the `origin` remote. Both must match
  `^[A-Za-z0-9._-]+$`; if either does not, stop and report it, and never put it in the command. When the call fails,
  report its own error text as the reason GitHub is not reachable. Skip the call when `origin` is not on
  github.com or there is no `origin`.
