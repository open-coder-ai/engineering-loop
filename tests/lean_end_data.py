"""Made facts, choices and reader rows for the lean end's tests, in the shapes the lean record holds."""
import copy

SENTENCES = ["Add a --since option to the export command so that only newer rows are written",
             "Refuse a date in the future with a clear message",
             "Show the number of rows left out at the end of the run",
             "Write the same option into the help text",
             "Keep the old output unchanged when --since is not given"]


def point(number, state="shown", why=""):
    """Return one point of the facts."""
    return {"id": f"P{number}", "text": SENTENCES[number - 1], "state": state,
            "tests": [f"tests/test_export.py::test_p{number}"] if state == "shown" else [], "why": why}


def facts(states=("shown",) * 5, **more):
    """Return facts with these point states and any field replaced."""
    held = {"tree": "a" * 40, "base": "b" * 40, "at": 0,
            "old_tests": {"state": "pass", "why": "", "broken": [], "red_before": [], "changed": []},
            "points": [point(number + 1, state) for number, state in enumerate(states)],
            "files": {"changed": ["export.py", "tests/test_export.py"], "unsaid": []}, "secrets": [], "packages": [],
            "guard": [], "lint": {"state": "pass", "why": ""}, "signals": [],
            "commands": [{"line": "python -m unittest", "seconds": 3, "end": "pass"}]}
    held.update(copy.deepcopy(more))
    return held


DONE = facts()
OPEN = facts(("shown", "shown", "not-done", "shown", "shown"))
UNSHOWN = facts(("shown", "shown", "not-shown", "shown", "shown"))
BROKEN = facts(old_tests={"state": "fail", "why": "", "broken": ["tests/test_cli.py::test_help"], "red_before": [],
                          "changed": []})
SLOW = facts(("not-shown",) * 5,
             old_tests={"state": "not-run", "why": "the tests did not end in 600 s", "broken": [], "red_before": [],
                        "changed": []},
             commands=[{"line": "python -m unittest", "seconds": 600, "end": "time"}])
SECRET = facts(secrets=["export.py:3: a credential"])
CHANGED = facts(signals=["old-test"], old_tests={
    "state": "pass", "why": "", "broken": [], "red_before": [], "settings": [],
    "changed": [{"test": "tests/test_old.py::test_b", "how": "altered", "point": "P2"},
                {"test": "tests/test_old.py::test_c", "how": "removed", "point": "P2"}]})

SMALL = {"small": True, "model": "haiku", "who": "helper", "ran": True, "why": "few files"}
MIDDLE = {"small": False, "model": "sonnet", "who": "self", "why": "public interface"}
