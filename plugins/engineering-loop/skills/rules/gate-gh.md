# gh commands

Part of the gate's text. The index by refusal is `gate-layers.md`.

- It asks gh about a pull request only by a bare number or a URL of the folder's own origin, and `-R` (or `GH_REPO`, when there is no `-R`) only as
  `OWNER/NAME`; a branch name, another host or any other text from the command is never sent to gh, so a merge or base
  change it names that way is refused as one it cannot tie to a branch. Name the pull request by its number.
- Where the loop works (a loop-linked repo, a loop or project branch, an item session, the loop's home; a folder it
  knows nothing of is left alone, so the plugin installed account-wide takes no pull request or issue write from an
  agent's other repos), because no agent reviews, comments on, closes or reopens a pull request, it refuses exactly
  these gh writes, each with a message that says a person does it. An approval (`gh pr review --approve`, an API review
  with `event=APPROVE`) is refused in every folder:
  - `gh pr review` in every form (`--comment`, `--request-changes`, `--approve` or `-a`, or none; `--approve=<value>` is
    an approval for every value except the six false spellings of Go's ParseBool: 0, f, F, FALSE, false, False), a `gh api` write to
    `pulls/*/reviews` or `reviews/*/events` whatever its body, and a GraphQL `addPullRequestReview` or
    `submitPullRequestReview`;
  - `gh pr close`, `gh pr reopen`, `gh pr comment` and `gh issue comment`;
  - `gh pr ready` (also `--undo`), `gh pr lock`, `gh pr unlock` and `gh pr update-branch`;
  - `gh issue close`, `reopen`, `edit`, `delete`, `lock`, `unlock`, `transfer`, `pin`, `unpin` and `create`;
  - `gh pr edit` with any option other than `--title`/`-t`, `--body`/`-b`, `--body-file`/`-F` and `-R`/`--repo` (so
    `--base`, `--add-reviewer`, labels, assignees and milestones are refused; ship step 4 updates the body and
    passes);
  - a `gh api` call whose method is POST, PUT, PATCH or DELETE (`-X`, `--method`, or `-f`/`-F`/`--input`, which gh
    reads as POST) to `repos/O/R/pulls...`, `issues...` (issue and pull request comments included), `comments...`,
    `git/refs...`, `labels...`, `milestones...` or `merges`, replies to a review comment included. Two writes keep their own rules: opening a pull
    request (`POST pulls`) and a merge (`PUT pulls/N/merge`). One write passes, as `gh pr edit` of the title or body
    does: `PATCH repos/O/R/pulls/N` (no query string, no sub-path) whose every field is `title` or `body`, given with
    `-f`/`-F`/`--field`/`--raw-field`. A `--input` body, any other field (state, base, draft, `body[]`), a PATCH with
    no field, and a `-F body=@file` the gate cannot read are refused;
  - a GraphQL `addComment`, `closePullRequest`, `reopenPullRequest`, `closeIssue`, `reopenIssue`,
    `updateIssueComment`, `deleteIssueComment`, `addPullRequestReviewComment`, `addPullRequestReviewThreadReply`,
    `minimizeComment`, `deleteIssue`, `transferIssue`, `markPullRequestReadyForReview`, `updatePullRequestBranch`,
    `lockLockable`, `unlockLockable`, `createIssue`, `updateIssue`, `pinIssue`, `unpinIssue`, `createLabel`,
    `updateLabel`, `deleteLabel`, `addLabelsToLabelable`, `removeLabelsFromLabelable`, `createMilestone`,
    `updateMilestone` or `deleteMilestone`; and, so that a name missing from that list is not a gap, every other
    GraphQL mutation: the gate reads each mutation's root fields (strings and comments left out, an alias, a name, a
    variable list or a directive passed over) and, where the loop judges (a linked repo, a loop or project branch; a folder it knows nothing of is left
    alone), refuses any but `createPullRequest`, a fragment spread at the root
    included, a document whose string does not close included. The loop makes no mutation, so the list of allowed
    root fields has one entry. A `createPullRequest` is judged as `POST pulls` is (the rules for opening a pull
    request); its `headRefName` and `baseRefName` must each be written out as a string in the document, and one given
    by a variable or an `input: $x` object is refused unread.

  Reading passes: `gh pr view` (with `--comments`), `gh pr list`, `gh pr checks`, `gh issue list` and `view`, `gh run`,
  `gh api` as a GET, `gh pr create` (judged by its own rules), and `gh pr edit` of the title or body. Not refused,
  and so not covered: other gh writes such as `gh label`, `gh release`, `gh repo` (except `gh repo create --source <specs
  repo>`, which adds the remote and may push, and is refused as a remote added by hand is), `gh workflow run` and `disable`,
  `gh secret set`, `gh repo sync --force`, and a `gh api` write to an endpoint not listed above, among them `rulesets`
  (the modern branch-protection control), `code-scanning`, `dependabot` and `secret-scanning` alerts (dismissing one is
  owner-only in the org's rules), `PATCH repos/<o>/<r>` (`allow_auto_merge`), `releases`, `hooks`, `keys`,
  `collaborators`, `actions/permissions`, `deployments`, `git/tags` and `commits/<sha>/comments`; making a tag and
  pushing one are not refused either. Only a person holds those back. No skill or script of the loop makes any of the refused calls,
  so none has an exception; a test lists the loop's own gh calls and each passes.
- A gh command is judged against the production repo it names (`-R`, a pull request URL or a `repos/OWNER/NAME` path),
  whatever folder it runs from, when the loop knows that repo. In a known repo it refuses any GraphQL merge, a
  non-GET `gh api` write to `statuses/`, `check-runs` or `check-suites`, and resolving a review thread. `gh api` paths
  are read after percent-decoding, without a host or trailing slash, GraphQL at `graphql` or `/graphql`, and the last
  `-X` or `--method` wins. `gh api`'s words are read once, as gh's flag parser reads them (`-X PUT`, `-XPUT`,
  `-X=PUT`, `--method=PUT`, a bundle such as `-iXPUT`, `-F key=v`, `-Fkey=v`, `--field=key=v`, `--input=file`),
  and every rule reads that one form; `repositories/<id>` (GitHub's numeric alias of `repos/OWNER/NAME`) is read as
  `repos/_/<id>`, so every rule that judges `repos/OWNER/NAME` judges it, a force-update of the default branch, a
  contents write and an issue comment included; a `-F key=@file` takes the file's text, as gh does, and `{owner}`, `{repo}`
  and `{branch}` in the endpoint and in `-F` values are filled as gh fills them (from `GH_REPO` or origin, and the
  branch checked out); one the gate cannot fill counts as a value it cannot read. A GraphQL call, or a write
  to an endpoint these rules judge, whose `--input` or `@file` the gate cannot read now (stdin, a missing file, or a
  file named earlier in the same command, which may write it first) is refused unread where the loop judges, as is
  a call whose method (`-X "$M"`), GraphQL text (`-f query="$Q"`) or, when the method is not GET, endpoint (`"$EP"`) is
  a variable or a substitution: the three words that decide which rule applies. A `$name` in a GraphQL document that
  the document declares (`query($o: String!) ...`) is its own variable and passes, and so does a variable in the
  endpoint of a GET or in a `-f` value (`gh api repos/$O/$R/pulls`). In a
  known repo a `gh api` write that rewrites branches on the remote is refused: a `git/refs` PATCH with `force=true`
  (any branch), `branches/<b>/rename`, a DELETE of `branches/<b>/protection`, a repo PATCH that sets
  `default_branch`, and `merge-upstream` into the default branch.
