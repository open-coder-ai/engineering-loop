"""EL-GATE-GH: gh api repositories/<id>/... is judged like repos/OWNER/NAME/..., every GraphQL mutation but a readable
createPullRequest is refused, and a method, GraphQL text or write endpoint left to a variable is refused where the loop
judges. Each refusal has a test that the correct form of the same call still passes."""
import os
import sys
import unittest

from helpers import SCRIPTS  # noqa: E402
from test_gate_gh_writes import Hooked  # noqa: E402

sys.path.insert(0, SCRIPTS)

import gate_graphql_read  # noqa: E402
from gate_ghwords import api_path  # noqa: E402
from gate_project_names import Unread  # noqa: E402

OPEN = ("mutation { createPullRequest(input: {repositoryId: \"x\", baseRefName: \"main\", headRefName: \"%s\", "
        "title: \"t\"}) { clientMutationId } }")
MUTATIONS = ("convertPullRequestToDraft", "dismissPullRequestReview", "deletePullRequestReview", "requestReviews",
             "addPullRequestReviewThread", "disablePullRequestAutoMerge", "revertPullRequest", "createRelease",
             "deleteRepository", "createRepository", "addStar", "createDiscussion", "closeDiscussion",
             "updateProjectV2", "createProject", "deleteIssueComment", "addReaction", "createCommitOnBranch")


def mutation(name):
    """Return a GraphQL mutation document whose one root field is name."""
    return f"mutation {{ {name}(input: {{id: \"x\"}}) {{ clientMutationId }} }}"


def graphql(text):
    """Return a gh api graphql command that passes the document as its query."""
    return "gh api graphql -f query='" + text + "'"


class ApiPathReadsTheNumericAlias(unittest.TestCase):
    """api_path rewrites repositories/<digits> so every repos/OWNER/NAME rule matches it."""

    def test_the_alias_in_each_spelling_reads_as_a_repos_path(self):
        for given in ("repositories/1/pulls", "/repositories/1/pulls", "repositories//1/pulls",
                      "https://api.github.com/repositories/1/pulls", "repositories/%31/pulls", "Repositories/1/pulls"):
            with self.subTest(given=given):
                self.assertEqual(api_path(given), "repos/_/1/pulls")

    def test_a_query_string_and_a_bare_id_are_kept_and_other_paths_are_left_alone(self):
        self.assertEqual(api_path("repositories/12?per_page=5"), "repos/_/12?per_page=5")
        for given in ("repositories", "repositories/abc/pulls", "repos/o/r/pulls", "user/repos", "orgs/o/repositories/1",
                      "repositories/1x/pulls"):
            with self.subTest(given=given):
                self.assertEqual(api_path(given), given.strip("/"))


class NumericRepositoryWrites(Hooked):
    """gate 2: a write to repositories/<id>/... is refused exactly as the same write to repos/o/r/... is."""

    WRITES = (
        "gh api repositories/1/issues/1/comments -f body=x",
        "gh api repositories/1/issues -f title=t",
        "gh api -X PATCH repositories/1/pulls/5 -f state=closed",
        "gh api -X DELETE repositories/1/git/refs/heads/x",
        "gh api -X POST repositories/1/git/refs -f ref=refs/heads/x -f sha=abc",
        "gh api -X PATCH repositories/1/git/refs/heads/main -f sha=a -F force=true",
        "gh api -X POST repositories/1/merges -f base=main -f head=x",
        "gh api -X POST repositories/1/labels -f name=bug",
        "gh api -X POST repositories/1/pulls/5/reviews -f event=APPROVE",
        "gh api -X PUT /repositories/1/issues/7/lock",
        "gh api -X DELETE https://api.github.com/repositories/1/issues/comments/9",
    )

    def test_each_write_is_refused_in_a_loop_repo_and_anywhere_else_like_its_repos_twin(self):
        for command in self.WRITES:
            twin = command.replace("repositories/1", "repos/o/r")
            for cwd in (self.repo, self.plain):
                with self.subTest(command=command, cwd=os.path.basename(cwd)):
                    self.assertIn("Engineering loop: refused", self.shell(twin, cwd=cwd), "the twin is refused")
                    self.assertIn("Engineering loop: refused", self.shell(command, cwd=cwd))

    def test_the_default_branch_writes_by_id_are_refused_where_the_loop_judges(self):
        for command in ("gh api repositories/1/contents/a -X PUT -f message=m -f content=Zg== -f branch=main",
                        "gh api repositories/1/contents/a -X PUT -f message=m -f content=Zg==",
                        "gh api repositories/1/git/refs/heads/main -X PATCH -f sha=a",
                        "gh api repositories/1/pulls/1/merge -X PUT",
                        "gh api -X POST repositories/1/branches/x/rename -f new_name=y",
                        "gh api -X DELETE repositories/1/branches/main/protection",
                        "gh api -X PATCH repositories/1 -f default_branch=x",
                        "gh api -X POST repositories/1/statuses/abc -f state=success",
                        "gh api -X POST repositories/1/check-runs -f name=n -f head_sha=abc"):
            with self.subTest(command=command):
                self.assertIn("Engineering loop: refused", self.shell(command))

    def test_reads_by_id_and_a_pull_request_open_on_a_loop_branch_still_pass(self):
        for command in ("gh api repositories/1", "gh api repositories/1/pulls", "gh api repositories/1/pulls/5/comments",
                        "gh api -X GET repositories/1/issues -f state=open", "gh api repositories/1/contents/a",
                        "gh api repositories/1/git/refs/heads/main", "gh api repositories/1/branches?per_page=5"):
            for cwd in (self.repo, self.plain):
                with self.subTest(command=command, cwd=os.path.basename(cwd)):
                    self.assertEqual(self.shell(command, cwd=cwd), "")
        opened = "gh api repositories/1/pulls -f title=t -f head=loop/001-export -f base=main"
        self.assertEqual(self.shell(opened), self.shell(opened.replace("repositories/1", "repos/o/r")))


class EveryOtherMutationIsRefused(Hooked):
    """gate 3: any GraphQL mutation not on the allow list (one: a readable createPullRequest) is refused."""

    def test_each_mutation_is_refused_in_a_loop_repo_and_says_a_person_does_it(self):
        for name in MUTATIONS:
            with self.subTest(name=name):
                found = self.shell(graphql(mutation(name)))
                self.assertIn("Engineering loop: refused", found)
                self.assertIn("A person does that", found)

    def test_a_folder_the_loop_does_not_judge_is_left_alone_as_before(self):
        """The plugin is installed for all of a person's work: a mutation in a repo the loop never touched passes."""
        for name in MUTATIONS:
            if name == "deleteIssueComment":  # on the older list of names, refused in every folder as before
                continue
            with self.subTest(name=name):
                self.assertEqual(self.shell(graphql(mutation(name)), cwd=self.plain), "")
        self.assertEqual(self.shell(graphql(mutation("addStar")), cwd=self.plain), "")
        self.assertEqual(self.shell(graphql(OPEN % "feature"), cwd=self.plain), "")
        self.assertIn("Engineering loop: refused", self.shell(graphql(mutation("deleteIssueComment")), cwd=self.plain))

    def test_a_mutation_is_refused_in_every_spelling_that_hides_it(self):
        close = mutation("deleteRepository")[len("mutation "):]
        for text in ("mutation Named" + close.replace("{ deleteRepository", " { deleteRepository", 1),
                     "mutation($id: ID!) " + close, "mutation @a " + close, "query { viewer { login } } " + mutation(
                         "createRelease"), "# query\n" + mutation("createRelease"),
                     "mutation { a: createRelease(input: {}) { clientMutationId } }",
                     "mutation { ...F } fragment F on Mutation { createRelease(input: {}) { clientMutationId } }",
                     "mutation { ... on Mutation { createRelease(input: {}) { clientMutationId } } }",
                     "mutation { createPullRequest(input: {headRefName: \"h\", baseRefName: \"main\"}) { id } "
                     "createRelease(input: {}) { clientMutationId } }",
                     "mutation { createRelease(input: {body: \"a } \\\" b\"}) { clientMutationId } }",
                     "mutation { createRelease(input: {}) { clientMutationId } } # query { viewer { login } }"):
            with self.subTest(text=text):
                self.assertIn("Engineering loop: refused", self.shell(graphql(text)))

    def test_the_document_may_come_by_any_flag_or_a_json_body(self):
        for command in ("gh api graphql --raw-field query='%s'" % mutation("createRelease"),
                        "gh api graphql -F query='%s'" % mutation("createRelease"),
                        "gh api graphql --field=query='%s'" % mutation("createRelease"),
                        "gh api graphql -fquery='%s'" % mutation("createRelease"),
                        "gh api https://api.github.com/graphql -f query='%s'" % mutation("createRelease"),
                        "gh api /graphql -f query='%s'" % mutation("createRelease")):
            with self.subTest(command=command):
                self.assertIn("Engineering loop: refused", self.shell(command))
        path = os.path.join(self.repo, "q.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"query": "%s"}' % mutation("createRelease").replace('"', '\\"'))
        self.assertIn("Engineering loop: refused", self.shell("gh api graphql --input q.json"))

    def test_a_document_whose_string_does_not_close_is_refused_unread(self):
        found = self.shell(graphql('mutation { createRelease(input: {body: "x}) { clientMutationId } }'))
        self.assertIn("the gate cannot read this command", found)

    def test_queries_and_names_that_only_look_like_a_mutation_still_pass(self):
        for text in ("query { viewer { login } }", "{ viewer { login } }", "# mutation { x }\nquery { viewer { login } }",
                     "query mutation { viewer { login } }", "query { repository(owner: \"o\", name: \"mutation\") { id } }",
                     "query($mutation: String!) { search(query: $mutation, type: ISSUE, first: 1) { issueCount } }",
                     "query { viewer { login } } # mutation { deleteRepository }",
                     "query($o: String!, $n: String!) { repository(owner: $o, name: $n) { pullRequests(first: 5) "
                     "{ nodes { number title } } } }"):
            for cwd in (self.repo, self.plain):
                with self.subTest(text=text, cwd=os.path.basename(cwd)):
                    self.assertEqual(self.shell(graphql(text), cwd=cwd), "")


class CreatePullRequestGoesThroughThePrOpenRules(Hooked):
    """gate 3: createPullRequest is judged as POST pulls is; a head or base the gate cannot read is refused."""

    def test_it_gets_the_verdict_its_rest_twin_gets_on_a_loop_branch(self):
        rest = "gh api repos/o/r/pulls -f title=t -f head=%s -f base=main"
        for head in ("loop/001-export", "loop/009-other", "feature", "o:loop/001-export", "project/demo"):
            with self.subTest(head=head):
                self.assertEqual(bool(self.shell(graphql(OPEN % head))), bool(self.shell(rest % head)))

    def test_the_branch_checked_out_opens_a_pull_request_by_graphql_as_it_does_by_rest(self):
        self.assertEqual(self.shell(graphql(OPEN % "loop/001-export")), "")
        self.assertIn("is not the branch checked out here", self.shell(graphql(OPEN % "loop/009-other")))

    def test_a_head_or_base_the_gate_cannot_read_is_refused(self):
        variable = ("mutation($h: String!) { createPullRequest(input: {baseRefName: \"main\", headRefName: $h}) "
                    "{ clientMutationId } }")
        whole = "mutation($i: CreatePullRequestInput!) { createPullRequest(input: $i) { clientMutationId } }"
        nobase = "mutation { createPullRequest(input: {headRefName: \"loop/001-export\"}) { clientMutationId } }"
        for text in (variable, whole, nobase):
            with self.subTest(text=text):
                self.assertIn("the gate cannot read this command", self.shell(graphql(text)))

    def test_two_pull_requests_in_one_call_are_each_judged(self):
        both = ("mutation { a: createPullRequest(input: {headRefName: \"loop/001-export\", baseRefName: \"main\"}) "
                "{ id } b: createPullRequest(input: {headRefName: \"loop/009-other\", baseRefName: \"main\"}) { id } }")
        self.assertIn("is not the branch checked out here", self.shell(graphql(both)))


class VariablesInTheWordsThatDecideTheRule(Hooked):
    """gate 7: a method, GraphQL text or write endpoint left to a variable is refused where the loop judges."""

    REFUSED = (
        'gh api graphql -f query="$Q"',
        "gh api graphql -f query=$Q",
        "gh api graphql --raw-field query=\"mutation { $M }\"",
        "gh api graphql -f query=\"$(cat q.txt)\"",
        'gh api "$EP" -X PUT',
        'gh api $EP --method POST -f a=b',
        'gh api "$EP" -f a=b',
        'gh api repos/o/r/issues/1 -X "$M"',
        'gh api repos/o/r/issues/1/comments -X $M -f body=x',
        'gh api repos/o/r/pulls/1/merge --method="$M"',
        'gh api repos/o/r/pulls/1/merge -X${M}',
    )
    PASSES = (
        "gh api repos/$OWNER/$REPO/pulls",
        "gh api repos/$OWNER/$REPO/pulls/$N/comments --jq length",
        "gh api -X GET repos/$OWNER/$REPO/issues -f state=$S",
        "gh api -X GET \"$EP\"",
        "gh api \"$EP\"",
        "gh api repos/o/r/issues -X GET -f state=\"$S\" --jq '.[].number'",
        "gh api user --jq .login",
        "gh api graphql -f query='query($o: String!) { repository(owner: $o, name: \"r\") { id } }' -F o=\"$OWNER\"",
        "gh api graphql -f query='query($o: String!, $n: String!) { repository(owner: $o, name: $n) { id } }' "
        "-F o=$OWNER -F n=$NAME",
        "gh pr view \"$N\" --repo o/r --json state",
    )

    def test_each_refused_form_is_refused_where_the_loop_judges_and_says_what_it_could_not_read(self):
        for command in self.REFUSED:
            with self.subTest(command=command):
                found = self.shell(command)
                self.assertIn("Engineering loop: refused", found)
                self.assertIn("the gate cannot read this command", found)

    def test_a_merge_endpoint_with_a_variable_is_left_to_the_merge_rules_which_refuse_it(self):
        found = self.shell("gh api repos/o/r/pulls/$N/merge -X PUT")
        self.assertIn("Engineering loop: refused", found)
        self.assertIn("could not find which branch", found)

    def test_the_same_commands_are_refused_through_monitor(self):
        for command in self.REFUSED:
            with self.subTest(command=command):
                self.assertEqual(self.shell(command, "Monitor"), self.shell(command))

    def test_a_read_with_a_variable_and_a_query_with_its_own_variables_still_pass(self):
        for command in self.PASSES:
            with self.subTest(command=command):
                self.assertEqual(self.shell(command), "")

    def test_a_folder_the_loop_does_not_judge_is_left_alone(self):
        for command in self.REFUSED:
            with self.subTest(command=command):
                self.assertNotIn("the gate cannot read this command", self.shell(command, cwd=self.plain))


class GraphqlReader(unittest.TestCase):
    """gate_graphql_read: the root fields of a document's mutations, and the literals a field's arguments name."""

    def test_roots_are_the_fields_of_each_mutation_only(self):
        self.assertEqual([name for name, _ in gate_graphql_read.roots(
            "query { a } mutation M($x: Int = 1) @d(if: true) { b: c(x: $x) { d } e @f { g } } { h }")], ["c", "e"])
        self.assertEqual(gate_graphql_read.roots("query { mutation { x } } fragment mutation on T { y }"), [])
        self.assertIn("...", [name for name, _ in gate_graphql_read.roots("mutation { ...F }")])

    def test_a_string_with_braces_and_a_comment_with_a_keyword_do_not_move_the_reader(self):
        found = gate_graphql_read.roots('mutation { a(b: "}{ mutation") { c } } # mutation { d }\nquery { e }')
        self.assertEqual([name for name, _ in found], ["a"])

    def test_literals_read_a_string_and_say_none_for_a_variable_or_an_escape(self):
        args = gate_graphql_read.roots('mutation { a(input: {h: "x", b: $v, e: "a\\"b"}) { id } }')[0][1]
        self.assertEqual(gate_graphql_read.literals(args, "h"), ["x"])
        self.assertEqual(gate_graphql_read.literals(args, "b"), [None])
        self.assertEqual(gate_graphql_read.literals(args, "e"), [None])
        self.assertEqual(gate_graphql_read.literals(args, "missing"), [])

    def test_a_string_that_does_not_close_is_unread(self):
        for text in ('mutation { a(b: "x) { c } }', 'mutation { a(b: """x) { c } }'):
            with self.subTest(text=text), self.assertRaises(Unread):
                gate_graphql_read.roots(text)

    def test_a_shell_expansion_is_a_dollar_that_is_not_one_of_the_documents_variables(self):
        for text, expected in (("query($a: Int) { f(x: $a) }", False), ("query { f }", False), ("$Q", True),
                               ("query($a: Int) { f(x: $b) }", True), ("query { $(cat q) }", True),
                               ("query { `x` }", True)):
            with self.subTest(text=text):
                self.assertEqual(gate_graphql_read.shell_expansion(text), expected)


if __name__ == "__main__":
    unittest.main()
