"""Child of tests/test_hostile_home.py: the loop's production entry points under the HOME this process started with.

Unlike the modules of the suite it does not import tests/helpers.py, which gives a test process its own clean HOME and
so hides the person's git config from everything it runs. Here HOME, XDG_CONFIG_HOME and GIT_CONFIG_GLOBAL stay as the
parent set them (a hostile config), and only the fixtures are made with a clean environment of their own. It prints one
JSON object: the exit code or the error of each entry point. With the argument `leaky` the runner's neutralising of the
home (loop_paths.specs_env: GIT_CONFIG_GLOBAL at the null device) is switched off, to show that the parent's check
fails when the runner does not do it.
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop",
                       "scripts")
sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402
import project_verify  # noqa: E402
import suite_clone  # noqa: E402
import verify_checkout  # noqa: E402

if "leaky" in sys.argv[1:]:
    loop_paths.specs_env = lambda source=None: dict(os.environ if source is None else source)  # the home is not cut off


def fixture_git(folder, *args):
    """Run git for a fixture with a clean environment of its own (the hostile home never reaches it)."""
    root = tempfile.mkdtemp(prefix="el-fixture-home-")
    env = {name: value for name, value in os.environ.items() if not name.startswith(("GIT_", "XDG_"))}
    env.update({"HOME": root, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})
    done = subprocess.run(["git", "-C", folder, "-c", "user.name=T", "-c", "user.email=t@e.x", "-c",
                           "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args], env=env,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


def attempt(results, name, call):
    """Run one entry point; record what it returned, or the error that stopped it."""
    try:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            code = call()
        results[name] = {"code": code, "out": out.getvalue(), "err": err.getvalue()[-300:]}
    except SystemExit as stop:
        results[name] = {"code": stop.code, "out": "", "err": "stopped"}
    except Exception as error:  # a refusal (NotSet) or any other error is a result too
        results[name] = {"code": "error", "out": "", "err": f"{type(error).__name__}: {error}"[-300:]}


def main():
    """Make the fixtures, run each entry point, print the results as JSON."""
    base = tempfile.mkdtemp(prefix="el-hostile-")
    prod, specs, home = (os.path.join(base, name) for name in ("prod", "specs", "home"))
    for folder in (prod, specs, home):
        os.makedirs(folder)
    fixture_git(prod, "init", "-q")
    with open(os.path.join(prod, ".gitattributes"), "w", encoding="utf-8") as handle:
        handle.write("* filter=hostile\n")  # defined by the hostile home's config only
    with open(os.path.join(prod, "a.txt"), "w", encoding="utf-8") as handle:
        handle.write("a\n")
    fixture_git(prod, "add", "-A")
    fixture_git(prod, "commit", "-q", "-m", "one")
    commit = fixture_git(prod, "rev-parse", "HEAD")
    fixture_git(specs, "init", "-q")
    with open(os.path.join(specs, "status.json"), "w", encoding="utf-8") as handle:
        handle.write("{}\n")
    fixture_git(specs, "add", "-A")
    fixture_git(specs, "commit", "-q", "-m", "specs")
    os.environ.update({"ENGINEERING_LOOP_SPECS": specs, "ENGINEERING_LOOP_HOME": home})
    results, held = {}, {}

    def prepare():
        """Run `verify_checkout prepare`; keep the checkout it printed."""
        with io.StringIO() as buffer, contextlib.redirect_stdout(buffer):
            code = verify_checkout.main(["prepare", "--repo", prod])
            held["checkout"] = next(line[len("checkout: "):] for line in buffer.getvalue().splitlines()
                                    if line.startswith("checkout: "))
        return code

    attempt(results, "verify_checkout prepare", prepare)
    if "checkout" in held:
        attempt(results, "verify_checkout status", lambda: verify_checkout.main(["status", held["checkout"]]))
    suite = os.path.join(base, "suite")
    os.makedirs(suite)
    attempt(results, "suite_clone checkout", lambda: bool(suite_clone.checkout(prod, suite, commit)) - 1)
    attempt(results, "suite_clone git status", lambda: suite_clone.git(os.path.join(suite, "tree"), "status", "-s")[0])
    attempt(results, "loop_paths run_git status", lambda: loop_paths.run_git(specs, "status", "--short")[0])
    attempt(results, "loop_paths run_in commit", lambda: loop_paths.run_in(
        specs, ["-c", "user.name=T", "-c", "user.email=t@e.x", "commit", "-q", "--allow-empty", "-m", "x"], capture_output=True, check=False).returncode)
    attempt(results, "project_verify is_committed", lambda: 0 if project_verify.is_committed(specs, "status.json")
            else 1)
    if "checkout" in held:
        attempt(results, "verify_checkout clean", lambda: verify_checkout.main(["clean", held["checkout"]]))
    json.dump(results, sys.__stdout__)


if __name__ == "__main__":
    main()
