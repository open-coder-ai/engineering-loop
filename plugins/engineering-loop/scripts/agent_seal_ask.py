"""Ask an agent to approve a change of locked tests: print the one Agent call whose APPROVE `lock` will count.

`ask SPEC --task T01 --repo R FILE...` writes what the agent reads, notes the call in the loop's home and prints it.
It approves nothing: only the Agent hook, at the return of exactly that call, records an approval (agent_seal).
"""
import argparse
import os
import shlex
import sys

import agent_seal
import interpreter
import records_step
from check_tests_locked_parse import item_of, load_lock, locked_files, project_dir_of
from loop_md import console_replace, stop, write_atomic

AGENTS = ("reviewer-agent", "security-reviewer-agent", "verifier-agent")


def locked(spec_dir):
    """Return {file: hash} the locks hold for this spec folder, as `lock` reads them."""
    known = locked_files(load_lock(spec_dir))
    if item_of(spec_dir):
        known = {**locked_files(load_lock(project_dir_of(spec_dir))), **known}
    return known


def ask(spec_dir, task, repo, files, agent="reviewer-agent", model="[the review model]", raw=False):
    """Write the inputs, note the call and print it; return 0, or 1 when no locked file of these changed."""
    records_step.before(spec_dir)
    known = locked(spec_dir)
    now = agent_seal.hashes(repo, files, raw)
    changes = {name: (known[name], now[name]) for name in files if name in known and now.get(name) not in
               (None, known[name])}
    if not changes:
        print("nothing to approve: none of these files is locked with other content")
        return 1
    barred = agent_seal.barred(spec_dir, changes)
    if barred:
        print(f"refused already, change the test or ask a person: {', '.join(barred)}")
        return 1
    path = os.path.join(spec_dir, ".run", "prompts", "correction.md").replace("\\", "/")
    words = " ".join(shlex.quote(name) for name in sorted(changes))
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_git.py").replace("\\", "/")
    look = interpreter.script_command(script, "diff", shlex.quote(repo.replace("\\", "/")), "HEAD")
    diff = f"{look} for {words}" if not raw else f"read {words}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_atomic(path, "\n".join([
        "Approve or refuse a change of locked tests. This is not a findings review.",
        f"Production repo: {repo}", f"Spec folder: {spec_dir}", f"Run it yourself: {diff}, and read new files.",
        "Is each change right, and is no check weakened or removed?",
        "Your first line is one word, APPROVE or REFUSE, with no condition on it; the reason goes on the lines "
        "below. When in doubt, REFUSE."]) + "\n")
    spec_word = spec_dir.replace("\\", "/")
    spec_word = f'"{spec_word}"' if " " in spec_word else spec_word
    prompt = (f"RUN-LOG: spec={spec_word} stage=build agent={agent} task={task}\n"
              f"Your inputs are in {shlex.quote(path)}. Read that file first, then do what your instructions say.")
    agent_seal.ask(spec_dir, agent_seal.CORRECTION, agent, prompt, path, repo=repo, raw=raw, changes=changes)
    print(f"Start engineering-loop:{agent}, model {model}, in the foreground, with exactly this prompt:")
    print(prompt)
    return 0


def main(argv=None):
    """Run `ask`."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    command = parser.add_subparsers(dest="command", required=True).add_parser("ask")
    command.add_argument("spec_dir")
    command.add_argument("--task", required=True)
    command.add_argument("--repo", default=".")
    command.add_argument("--agent", default=AGENTS[0], choices=AGENTS)
    command.add_argument("--folder", action="store_true", help="folder mode: no git, the files are read as they are")
    command.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    if not os.path.isdir(args.spec_dir):
        stop(f"{args.spec_dir} is not a folder")
    return ask(args.spec_dir, args.task, os.path.abspath(args.repo), args.files, args.agent, raw=args.folder)


if __name__ == "__main__":
    sys.exit(main())
