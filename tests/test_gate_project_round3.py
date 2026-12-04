"""Review of #151, round 3: value forms git's help writes in words, --track names, GraphQL escapes, every gh value."""
import shlex
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_project  # noqa: E402
import gate_project_gh  # noqa: E402
from gate_project import State  # noqa: E402

FETCH = ("+refs/heads/*:refs/remotes/origin/*",)
ON_LOOP = State("loop/x", None, ("project/alpha",), ("loop/x",), FETCH, False, pushconf=((), False, "", ""))
ON_PROJECT = ON_LOOP._replace(current="project/alpha", bare=("project/alpha",))
UPDATE_REFS = ON_LOOP._replace(update_refs=True)
SHADOWED = ("mutation { a: addComment(input:{subjectId:\"I\", body:\"\"\"x \\\"\"\" y\"\"\"}) {clientMutationId} "
            "updateRef(input:{refId:\"R\",oid:\"S\",force:true}) {clientMutationId} "
            "b: addComment(input:{subjectId:\"I\", body:\"\"\"z \\\"\"\" w\"\"\"}) {clientMutationId} }")
QUERIES = {"q.graphql": "mutation { mergePullRequest(input:{}) { clientMutationId } }",
           "read.graphql": "query { viewer { login } }"}


def git_says(command, state=ON_LOOP, options=()):
    """Return the refusals for one git command line (without git)."""
    word, *args = shlex.split(command)
    return gate_project.git_refusals(word, args, state, list(options))


def gh_says(command, state=ON_LOOP):
    """Return the refusals for one gh command line (without gh), with two query files it can read."""
    word, *args = shlex.split(command)
    return gate_project_gh.gh_refusals(word, args, state, QUERIES.get)


class Round3(unittest.TestCase):
    """Each finding is refused, naming project_step.py run; each false refusal passes."""

    def refused(self, found, command):
        """Assert one refusal naming project_step.py run."""
        self.assertEqual(len(found), 1, f"{command}: {found}")
        self.assertIn("project_step.py run", found[0])

    def test_1_an_option_value_git_writes_in_words(self):
        for command in ("rebase --empty drop main project/alpha", "rebase --empty keep --root project/alpha",
                        "push --recurse-submodules no origin project/alpha", "am --empty drop x.patch"):
            with self.subTest(command=command):
                self.refused(git_says(command, ON_PROJECT if command.startswith("am") else ON_LOOP), command)

    def test_2_track_names_derived_as_git_does(self):
        for command in ("checkout --track remotes/origin/project/remoteonly",
                        "checkout -t refs/remotes/origin/project/remoteonly",
                        "switch --track remotes/origin/project/remoteonly", "checkout --track origin/project/x",
                        "checkout --track origin", "switch --track=direct refs/remotes/origin/project/y"):
            with self.subTest(command=command):
                self.refused(git_says(command), command)
        self.assertEqual(git_says("checkout --track origin/loop/009-x"), [])

    def test_3_a_graphql_escape_inside_a_block_string(self):
        self.refused(gh_says(f"api graphql -f query='{SHADOWED}'"), "escaped block string")
        self.refused(gh_says("api graphql -f query='mutation { a(body:\"\"\"open ) }'"), "unclosed block string")

    def test_every_value_of_a_branch_field_and_repo_delete_rename(self):
        for command in ("api repos/o/r/merges?base=project/alpha -f base=loop/y -f head=x",
                        "api repos/o/r/merges -f base=project/alpha -f base=loop/y -f head=x",
                        "api repos/o/r/merges -f base=loop/y -f base=project/alpha -f head=x",
                        "api -X PUT repos/o/r/contents/f?branch=project/alpha -f branch=loop/y -f message=m",
                        "repo delete o/r --yes", "repo rename new-name"):
            with self.subTest(command=command):
                self.refused(gh_says(command), command)


class FalseRefusals(unittest.TestCase):
    """Correct work passes."""

    def test_round_3(self):
        for state, command, options in (
                (ON_LOOP, "commit --fixup=abc123", ()), (ON_LOOP, "commit --fixup abc123", ()),
                (ON_LOOP, "rebase --empty=drop main", ()), (ON_LOOP, "rebase --empty drop main", ()),
                (ON_LOOP, "push --recurse-submodules=no origin loop/x", ()),
                (ON_LOOP, "branch --merged", ()), (ON_LOOP, "branch --no-merged", ()),
                (ON_LOOP, "branch --contains", ()), (ON_LOOP, "branch --no-contains", ()),
                (ON_LOOP, "branch --merged project/alpha", ()),
                (ON_LOOP, "rebase --continue", ("-c", "core.editor=true")),
                (ON_LOOP, "commit --amend", ("-c", "core.editor=true")),
                (ON_LOOP, "rebase --continue", ("-c", "sequence.editor=:")),
                (ON_LOOP, "push origin loop/x", ("-c", "http.extraHeader=X: y")),
                (ON_LOOP, "push origin loop/x", ("-c", "credential.helper=store")),
                (ON_LOOP, "fetch origin", ("-c", "gc.auto=0", "-c", "fetch.prune=true")),
                (ON_LOOP, "push origin loop/x", ("-c", "push.autoSetupRemote=true")),
                (ON_LOOP, "merge project/alpha", ("-c", "rerere.enabled=true", "-c", "core.fsmonitor=false")),
                (ON_LOOP, "mergetool", ()), (ON_LOOP, "difftool HEAD~1", ()), (ON_LOOP, "lfs push origin loop/x", ()),
                (ON_LOOP, "lfs fetch origin project/alpha", ()), (ON_LOOP, "lfs pull", ()),
                (ON_LOOP, "lfs track *.bin", ()), (ON_LOOP, "maintenance run", ()), (ON_LOOP, "pack-refs --all", ()),
                (UPDATE_REFS, "pull --no-rebase", ()), (UPDATE_REFS, "pull --rebase=false", ()),
                (ON_LOOP, "pull --no-rebase origin loop/x", ())):
            with self.subTest(command=command, options=options):
                self.assertEqual(git_says(command, state, options), [], command)
        for command in ("api graphql -F query=@read.graphql", "pr checkout 5 -b review-5"):
            self.assertEqual(gh_says(command), [], command)

    def test_what_stays_refused(self):
        for state, command, options in ((ON_LOOP, "rebase -i main", ("-c", "core.editor=vim")),
                                        (ON_LOOP, "rebase -i main", ("-c", "sequence.editor=./edit.sh")),
                                        (ON_LOOP, "lfs migrate import --everything", ()),
                                        (ON_LOOP, "lfs frobnicate", ()), (UPDATE_REFS, "pull", ()),
                                        (UPDATE_REFS, "pull --rebase", ())):
            with self.subTest(command=command):
                self.assertTrue(git_says(command, state, options), command)
        for command in ("api graphql -F query=@q.graphql", "api graphql -F query=@missing.graphql",
                        "pr checkout 5"):  # gh names the local branch after the head, which a number does not show
            self.assertTrue(gh_says(command), command)


if __name__ == "__main__":
    unittest.main()
