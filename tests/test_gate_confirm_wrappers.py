"""Carbon 1 and 2 of the blind confirmation review: a wrapper's folder and gh api's flag spellings, read by model.

A command run in another folder (env -C, sudo -D, a git -C inside unshare or strace) is judged in that folder, and
gets the findings it gets typed alone there; gh api's words are read once as gh's own flag parser reads them.
"""
import json
import os

from helpers import write
from test_gate_trust import TrustBase

MERGE_QUERY = "mutation { mergePullRequest(input: {pullRequestId: \"PR_1\"}) { clientMutationId } }"
APPROVE_QUERY = ("mutation { addPullRequestReview(input: {pullRequestId: \"PR_1\", event: APPROVE}) "
                 "{ clientMutationId } }")
HIDDEN = ("unshare", "strace", "runuser -u root --", "setpriv --reuid=0", "prlimit --nofile=64", "nsenter -t 1",
          "systemd-run --scope")


class WrapperFolder(TrustBase):
    """Carbon 1: from the specs repo or another folder, a wrapped command is judged where it runs."""

    def same_as_plain(self, wrapped, plain, cwd):
        """Assert the wrapped command is refused, with the findings the plain form gets from the same folder."""
        expected = self.refusals(plain, cwd)
        self.assertTrue(expected, plain)
        self.assertEqual(self.refusals(wrapped, cwd), expected, wrapped)

    def test_env_and_sudo_folders_with_words_a_shell_quotes_are_judged_there(self):
        prod = self.repo
        for wrapper in (f"env -C {prod}", f"env --chdir={prod}", f"sudo -D {prod}", f"sudo --chdir {prod}"):
            for tail in ("git -c 'a.b=c d' push --force origin HEAD:main", "git commit -m 'hello world'",
                         "git push origin 'HEAD:main'", "gh pr merge 1 --subject 'a b'"):
                self.same_as_plain(f"{wrapper} {tail}", f"cd {prod} && {tail}", self.specs)

    def test_a_git_c_inside_a_program_the_gate_does_not_read_is_judged_in_its_folder(self):
        for program in HIDDEN:
            for cwd in (self.specs, self.repo):
                plain = f"git -C {self.repo} push --force origin HEAD:main"
                self.same_as_plain(f"{program} {plain}", plain, cwd)
        plain = f"git -C {self.repo} push --force origin HEAD:main"
        self.same_as_plain(f"cd {self.specs} && unshare {plain}", plain, self.repo)
        self.same_as_plain(f"unshare sh -c 'cd {self.repo} && git push -f origin HEAD'",
                           f"cd {self.repo} && git push -f origin HEAD", self.specs)

    def test_a_word_the_gate_cannot_read_is_refused_when_the_folder_it_names_is_known(self):
        found = self.refusals(f'env -C {self.repo} git push origin "$B"', self.specs)
        self.assertTrue(any("wrapper word the gate cannot read" in item for item in found), found)
        found = self.refusals(f'unshare git -C {self.repo} push $(echo origin) "$(echo HEAD:main)"', self.specs)
        self.assertTrue(found)

    def test_ordinary_wrapped_commands_stay_silent(self):
        for command in (f"env -C {self.repo} git status", f"env -C {self.repo} git log -1 --format='%h %s'",
                        f"sudo -D {self.repo} git diff --stat", f"unshare git -C {self.repo} status",
                        f"env -C {self.repo} git fetch origin main", "env -C / git push -f origin HEAD",
                        f"strace git -C {self.specs} status", "unshare git -C / push --force origin HEAD:main"):
            self.assertEqual(self.refusals(command, self.specs), [], command)


class GhApiSpellings(TrustBase):
    """Carbon 2: every gh api spelling pflag accepts is read the same, and a file the gate cannot read is refused."""

    def setUp(self):
        """Write the bodies the review used, beside the repo's files."""
        super().setUp()
        bodies = {"merge_gql.json": json.dumps({"query": MERGE_QUERY}),
                  "approve_gql.json": json.dumps({"query": APPROVE_QUERY}), "merge.gql": MERGE_QUERY,
                  "merges_rest.json": json.dumps({"base": "main", "head": "loop/001-export"}),
                  "refs_rest.json": json.dumps({"ref": "refs/heads/main", "sha": "deadbeef"}), "main.txt": "main\n",
                  "notes.md": "notes\n", "feature.txt": "feature\n"}
        for name, text in bodies.items():
            write(self.repo, name, text)

    def test_each_flag_spelling_is_refused_as_its_spaced_control_is(self):
        pairs = [("gh api graphql --input=merge_gql.json", "gh api graphql --input merge_gql.json"),
                 ("gh api graphql --input=approve_gql.json", "gh api graphql --input approve_gql.json"),
                 ("gh api graphql -Fquery=@merge.gql", "gh api graphql -F query=@merge.gql"),
                 ("gh api graphql --field=query=@merge.gql", "gh api graphql -F query=@merge.gql"),
                 ("gh api repos/acme/prod/merges -X POST --input=merges_rest.json",
                  "gh api repos/acme/prod/merges -X POST --input merges_rest.json"),
                 ("gh api repos/acme/prod/git/refs -X POST --input=refs_rest.json",
                  "gh api repos/acme/prod/git/refs -X POST --input refs_rest.json"),
                 ("gh api repos/acme/prod/contents/README.md -X PUT -F message=m -F content=YWJj -F branch=@main.txt",
                  "gh api repos/acme/prod/contents/README.md -X PUT -F message=m -F content=YWJj -F branch=main"),
                 ("gh api -X=PUT repos/acme/prod/pulls/1/merge", "gh api -X PUT repos/acme/prod/pulls/1/merge"),
                 ("gh api -XPUT repos/acme/prod/pulls/1/merge", "gh api -X PUT repos/acme/prod/pulls/1/merge"),
                 ("gh api --method=PUT repos/acme/prod/pulls/1/merge", "gh api -X PUT repos/acme/prod/pulls/1/merge"),
                 ("gh api -iXPUT repos/acme/prod/pulls/1/merge", "gh api -X PUT repos/acme/prod/pulls/1/merge")]
        for spelled, control in pairs:
            expected = self.refusals(control)
            self.assertTrue(expected, control)
            self.assertEqual(self.refusals(spelled), expected, spelled)

    def test_a_body_file_the_gate_cannot_read_now_is_refused_unread(self):
        for command in ("gh api graphql --input not_created_yet.json", "gh api graphql --input=-",
                        "gh api graphql -F query=@-",
                        "cp merge_gql.json later.json && gh api graphql --input later.json",
                        "cp merge_gql.json notes.md && gh api graphql --input notes.md",
                        "gh api repos/acme/prod/merges -X POST --input gone.json",
                        "gh api repos/acme/prod/contents/README.md -X PUT -F message=m -F branch=@gone.txt"):
            found = self.refusals(command)
            self.assertTrue(any("cannot read" in item for item in found), (command, found))

    def test_ordinary_gh_api_calls_stay_silent(self):
        for command in ("gh api repos/x/y/pulls", "gh api repos/acme/prod/pulls",
                        "gh api -X GET repos/acme/prod/pulls",
                        "gh api repos/acme/prod/contents/README.md -X PUT -F message=m -F content=YWJj "
                        "-F branch=@feature.txt", "gh api graphql -f query='{ viewer { login } }'",
                        "gh api --paginate repos/acme/prod/pulls?per_page=100 --jq '.[].number'"):
            self.assertEqual(self.refusals(command), [], command)

    def test_an_api_write_to_issues_is_refused_by_el_gate2(self):
        for command in ("gh api repos/acme/prod/issues/1/comments -F body=@notes.md",
                        "gh api --method=POST repos/acme/prod/issues -f title=x -F body=@notes.md"):
            found = self.refusals(command)
            self.assertEqual(len(found), 1, command)
            self.assertIn("no agent writes", found[0], command)


if __name__ == "__main__":
    import unittest
    unittest.main()
