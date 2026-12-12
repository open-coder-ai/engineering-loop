"""One verdict on a Budget line: check_backlog.py approve and project_run.py read it through the same parse."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import project_run  # noqa: E402

RUNS, TAIL = "per item 80 agent runs", "none tokens · none hours"
BASE = f"{RUNS} · project 400 sessions · {TAIL}"


def sessions(value):
    """Return a Budget line whose project sessions read as value."""
    return f"{RUNS} · project {value} sessions · {TAIL}"


def preflight(budget):
    """Return a preflight.md holding the lines the driver needs and the given Budget line."""
    return ("- Project branch: project/demo\n- Default branch: main\n- Time limit per item: 2 hours\n"
            f"- Budget: {budget}\n- Stop after: 3 items failed or parked in a row\n")


# (budget line, the token a refusal must name, or None when both accept it)
CASES = (
    (BASE, None),
    (f"{BASE} · [12.5] usd", None),
    (sessions("[5]"), None),
    (sessions("- [5]"), "- [5] sessions"),
    (sessions("-[5]"), "-[5] sessions"),
    (sessions("note -5"), "-5"),
    (sessions("(-5)"), "(-5) sessions"),
    (f"{BASE} · note -5", None),
    (f"{BASE} - [5]", None),
    (sessions("[none]"), "none"),
    (sessions("none"), "none"),
    (f"project sessions 5 sessions · {RUNS} · {TAIL}", None),
    (f"{RUNS} · project note sessions · {TAIL}", "sessions"),
    (sessions("(5)"), "(5) sessions"),
    (sessions("1,5"), "1,5"),
    (sessions("5 > 1"), None),
    (f"{RUNS} · begin > 1 sessions · {TAIL}", None),
    (sessions("٣"), None),
    (f"{BASE} · -[5] usd", "-[5] usd"),
    (f"{BASE} · [0] usd", "[0] usd"),
    (f"project 400 sessions · {TAIL}", "agent runs"),
    (sessions("0"), "0"),
    (sessions("5.5"), "5.5 sessions"),
    (f"{RUNS} · project 5 sessions · -1 tokens · none hours", "-1"),
    (f"{RUNS} · project 5 sessions · none tokens · - 2 hours", "- 2 hours"),
)


def driver_verdict(budget):
    """Return the driver's refusal text for a Budget line, or None when it reads the line."""
    try:
        project_run.read_preflight(preflight(budget))
    except project_run.Refused as refused:
        return str(refused)
    return None


class OneBudgetVerdict(unittest.TestCase):
    """Every case gets the same verdict, and the same words, from the approval and from the driver."""

    def test_the_approval_and_the_driver_give_the_same_verdict_and_name_the_token(self):
        for budget, token in CASES:
            with self.subTest(budget=budget):
                findings = check_backlog.budget_findings(preflight(budget))
                driver = driver_verdict(budget)
                self.assertEqual(bool(findings), driver is not None, (findings, driver))
                if token is None:
                    self.assertEqual((findings, driver), ([], None))
                else:
                    self.assertIn(token, "; ".join(findings))
                    self.assertIn(token, driver)

    def test_a_refusal_always_names_what_it_refused(self):
        for budget, token in CASES:
            for finding in check_backlog.budget_findings(preflight(budget)):
                with self.subTest(budget=budget):
                    self.assertIn(": ", finding.split("Budget", 1)[1])

    def test_the_driver_takes_its_limits_from_the_approvals_parse(self):
        read = project_run.read_preflight(preflight(f"{BASE} · [12.5] usd"))
        self.assertEqual((read["limits"], read["usd_cap"]), ({"sessions": 400.0, "tokens": None, "hours": None}, 12.5))


if __name__ == "__main__":
    unittest.main()
