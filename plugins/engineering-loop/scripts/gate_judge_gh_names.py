"""The patterns of the gh rules of the loop gate's judge."""
import re

REVIEW_ENDPOINT = re.compile(r"pulls/[^/\s]+/reviews\b")


GRAPHQL_REVIEW = re.compile(r"\b(?:addPullRequestReview|submitPullRequestReview)\b")


MERGE_ENDPOINT = re.compile(r"pulls/[^/\s]+/merge\b")


PULL_ENDPOINT = re.compile(r"repos/([^/\s]+/[^/\s]+)/pulls/(\d+)/merge\b")


PULL_CREATE = re.compile(r"repos/[^/\s]+/[^/\s]+/pulls/?(?:\?\S*)?$")


PULL_EDIT = re.compile(r"repos/([^/\s]+/[^/\s]+)/pulls/(\d+)(?:\?\S*)?$")


GRAPHQL_UPDATE = re.compile(r"updatePullRequest\b")


GRAPHQL_MERGE = re.compile(r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest")


GRAPHQL_REF = re.compile(r"\b(?:updateRef|createRef|mergeBranch|createCommitOnBranch)\b")


GRAPHQL_REF_ANY = re.compile(r"\b(?:updateRefs?|deleteRef)\b")


CONTENTS_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/contents/[^\s?]+(?:\?(\S*))?$")


REF_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/git/refs(?:/heads/([^\s?]+))?(?:\?\S*)?$")


MERGES_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/merges(?:\?\S*)?$")


CHECKS_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/(?:statuses/|check-runs(?:[/?]|$)|check-suites(?:[/?]|$))")

# the REST paths through which the default branch or a pull request is written
WRITE_ENDPOINTS = (MERGE_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CONTENTS_ENDPOINT, PULL_CREATE, PULL_EDIT,
                   REVIEW_ENDPOINT)


GRAPHQL_CHECKS = re.compile(r"\b(?:(?:un)?resolveReviewThread|resolvePullRequestReviewThread|createCheckRun|"
                            r"updateCheckRun|createCheckSuite|updateCheckSuitePreferences|rerequestCheckSuite)\b")
