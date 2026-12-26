"""Read verify.md by one schema and one policy: is it well formed, is it about the current candidate, may it merge."""
import argparse
import os
import sys

import records_step
from loop_md import console_replace
from verify_record_base import (  # noqa: F401  (re-exported: other code reads these names here)
    BRANCH_NAME, TAIL, TEXT_FORM, TEXT_MARK, STAMP_LINE, READ_AS_WRITTEN, CannotCheck, CannotJudge, TooManyRows,
    lock_hash, read, refuse_unsafe, same_text, summary, text_sha256,
)
from verify_record_ci import ci, ci_spec_folder  # noqa: F401
from verify_record_form import problems  # noqa: F401
from verify_record_git import head, in_repo, tracked  # noqa: F401
from verify_record_ran import ran_verdict  # noqa: F401
from verify_record_stale import not_all_pass, repeat_findings, repeat_state, stale
from verify_record_summaries import (  # noqa: F401  (re-exported: other code reads these names here)
    BAD, COUNT_BEFORE, COUNT_AFTER, WRONG, NEGATED, PASSED_COUNT, SKIPPED_COUNT, RUN_COUNT, RAN_COUNT, UNITTEST,
    UNITTEST_KINDS, NOT_PASSED, OUTCOME, PASS_UNIT, PASS_CORE, PASS_NEXT, SUITES, CASE_START, GO_OK, CARGO, MAVEN,
    FAILURE_WORDS, FAILURE_WORD, ZERO_FAILURE, BUN_RAN, BUN_ZERO_FAIL, GRADLE_BUILD, GRADLE_TEST, ZERO_TESTS,
    UNEXPECTED, EXIT, FAILURE_TOKEN, OK_WORD, cargo_total, maven_total, unittest_passes, pass_clause_cores,
    strip_pass_clauses, unittest_total, numbers, case_passes,
)
from verify_record_table import SEALED, results_findings, seal

AT_RETURN = "not yet a pass: the table is sealed when the verifier returns"


def findings(spec_dir, repo, merge=False, pull_request=False, rev="HEAD"):
    """Return every reason the record does not stand: form, staleness, then the pull request or merge policy."""
    head(repo, rev)
    found = problems(spec_dir, repo, rev)
    if found:
        return found
    found = stale(spec_dir, repo, rev) + repeat_findings(spec_dir, repo, rev) + unsealed(spec_dir)
    if merge or pull_request:
        found += not_all_pass(spec_dir, cannot_tell=not merge)
    return found


def unsealed(spec_dir):
    """Return why the table is not the verifier agent's own, as a list of findings."""
    import agent_seal_review  # here: it reads the loop's home, which no other check of the record needs
    why = agent_seal_review.verify_refusal(spec_dir)
    return [why] if why else []


def left_to_the_return(spec_dir, found):
    """Return the findings without the missing seal's, when the verifier is still at work and nothing is sealed."""
    import agent_seal_review  # here, as in unsealed
    text = read(os.path.join(spec_dir, "verify.md")) or ""
    if not found or SEALED.search(text) or not agent_seal_review.verifier_at_work(spec_dir):
        return found
    seals = results_findings(text) + unsealed(spec_dir)
    return [finding for finding in found if finding not in seals]


def stamp_line(spec_dir, repo):
    """Return the header line a record for the current candidate must carry."""
    spec_hash = text_sha256(os.path.join(spec_dir, "spec.md"))
    if spec_hash is None:
        raise CannotCheck(f"{spec_dir} has no spec.md")
    return (f"- Commit verified: {head(repo)} · Spec: sha256 {spec_hash} · "
            f"Tests lock: sha256 {lock_hash(spec_dir)} · {TEXT_FORM} · {TAIL}")


def main(argv=None):
    """Run check, stamp or ci; exit 0 when the record stands, 1 when it does not, 2 when not checkable."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    chk = commands.add_parser("check", help="is verify.md well formed and about the current commit, spec and tests")
    chk.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    chk.add_argument("--pr", action="store_true", help="also refuse a fail; cannot tell may open a pull request")
    chk.add_argument("--form", action="store_true", help="the table's form alone: no seal, staleness or result")
    sel = commands.add_parser("seal", help="after the verifier wrote verify.md: bind its table into the stamp line")
    sel.add_argument("spec_dir", help="the spec folder in the specs repo")
    stp = commands.add_parser("stamp", help="print the header line verify.md must carry for the current candidate")
    cis = commands.add_parser("ci", help="judge a pull request from a specs checkout and a production clone, in CI")
    cis.add_argument("--specs", required=True, help="a checkout of the specs repo")
    cis.add_argument("--production", required=True, help="a clone of the production repo that has the commit")
    cis.add_argument("--head", required=True, help="the full 40-character commit the pull request points at")
    cis.add_argument("--spec-folder", help="the spec folder, relative to --specs")
    cis.add_argument("--branch",
                     help="instead of --spec-folder: the pull request branch, loop/[feature] or loop/NNN-slug")
    cis.add_argument("--production-key", help="with --branch: the key a project folder's .production-key holds")
    cis.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    cis.set_defaults(run=ci)
    for name, text in (("stamp-folder", "the header line for a folder-mode record"),
                       ("check-folder", "is a folder-mode verify.md about the latest snapshot")):
        fold = commands.add_parser(name, help=text)
        fold.add_argument("spec_dir", help="the spec folder")
        fold.add_argument("--folder", required=True, help="the plain project folder in folder mode")
        fold.add_argument("--anchor", help="the head hash you kept (folder_backend.py head); required")
        fold.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    for sub in (chk, stp):
        sub.add_argument("spec_dir", help="the spec folder in the specs repo")
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as refused:
        if refused.code and (sys.argv[1:] if argv is None else list(argv))[:1] == ["ci"]:
            print(summary("could not judge:", "the arguments were not understood"))
        raise
    if args.command == "ci":
        return args.run(args)
    if args.command in ("stamp-folder", "check-folder"):
        import verify_folder
        return verify_folder.run(args)
    records_step.before(args.spec_dir)
    try:
        if args.command == "seal":
            refused = unsealed(args.spec_dir)
            if refused:
                print(f"REFUSED: {refused[0]}")
                return 1
            print(seal(args.spec_dir))
            records_step.after(args.spec_dir, "seal")
            return 0
        if args.command == "stamp":
            print(stamp_line(args.spec_dir, args.repo))
            return 0
        found = problems(args.spec_dir, args.repo) if args.form else \
            findings(args.spec_dir, args.repo, args.merge, args.pr)
        waiting = False
        if not (args.form or args.merge or args.pr):  # the verifier checks its own record before it returns
            left = left_to_the_return(args.spec_dir, found)
            found, waiting = left, left != found
    except (CannotCheck, CannotJudge) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"verify record: REFUSED ({len(found)} finding(s))")
        for finding in found:
            print(f"- {finding}")
        return 1
    if waiting:
        print(f"verify record: form and staleness hold; {AT_RETURN}")
        return 0
    print("verify record: pass" + (" to merge" if args.merge else "") + f" ({READ_AS_WRITTEN})")
    if repeat_state(args.spec_dir, args.repo)[1]:
        print("repeat new tests: no new test")
    return 0


if __name__ == "__main__":
    sys.exit(main())
