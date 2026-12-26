"""The gate's second question about a push: does a run's branch leave from another copy of its project (gate_elsewhere)?

It only ever adds. While the gate judges a line, the git commands that matter to it are noted and nothing is asked. Only
when the whole judgement is over and lets the line pass is the question asked, with a limit of its own; however it ends
(no time, a failure, the signal that stops a long search), the answer that was there stands."""
import contextlib
import copy
import os
import time

import gate_agents
import gate_last_net
import gate_values
from gate_base import BRANCH, CLOCK, check_clock
from gate_elsewhere import moved_to, push_found, pushed_places
from gate_gitrefs import HEADS, reaches_default, subtree_push
from gate_gitrepo import known

SECONDS, SPARE = 5, 3  # the most the question may take, and what is left to the hook to write its answer
WORDS = ("push", "subtree", "checkout", "switch")
NOTED = []  # (a text the gate reads, the git commands noted in it) of the line being judged


def noting(read):
    """Return the reader of a line's texts that keeps apart what each of them has to ask later."""
    NOTED.clear()

    def one(text, cwd):
        """Read one text as before."""
        NOTED.append((text, []))
        return read(text, cwd)
    return one


def note(judge, word, *place):
    """Keep a git command with what the judge knew when it stood there; `place` is what `added` takes."""
    if word in WORDS and NOTED:
        then = copy.copy(judge)  # `moved` is shared: it is filled when the questions are asked, in their order
        then.switched, then.started, then.swept = dict(judge.switched), set(judge.started), dict(judge.swept)
        NOTED[-1][1].append((then, word, *place))


def added(judge, word, args, folder, target, options, text):
    """Return the refusals for one git command: a push is asked about where git sends it from, also when that is another
    folder than the one the command acts on; so is the push a `git subtree push` ends in, onto a loop branch or the
    default one."""
    if word in ("checkout", "switch") and not known(target):
        here = os.path.realpath(target)
        judge.moved[here] = moved_to(word, args, target) or judge.moved.get(here)
    split = subtree_push(word, args)
    if split and not (BRANCH.match(HEADS.sub("", split[1].partition(":")[2]))
                      or reaches_default(split, None, target, options)):
        return []  # a history split off for another branch is the person's own
    found = judge.push_rules(split, target, options, text) if split else []
    for place in pushed_places(folder, target, options) if split or word == "push" else ():
        if not known(place):
            at = judge.moved.get(os.path.realpath(place))
            found += push_found(split or args, options, place, judge.start, at)
        elif os.path.realpath(place) != os.path.realpath(target):
            found += judge.push_rules(split or args, place, options, text)
    return found


def time_to_ask():
    """Return the seconds the question may take: its own, or less where the hook's time is nearly over."""
    left = [one for one in (gate_last_net.cut_in(), CLOCK["deadline"] and CLOCK["deadline"] - time.monotonic())
            if one is not None]
    return min([SECONDS, *(one - SPARE for one in left)])


def answer(command):
    """Return the refusal of a line the whole judgement lets pass, or '': it is asked here, and only here, about the
    line as typed and with its values written out."""
    seconds = time_to_ask()
    if seconds <= 0 or gate_agents.STATE.get("asked") or not any(asked for _, asked in NOTED):
        return ""
    found = []
    try:
        with gate_last_net.own_limit(seconds):
            texts = (command, gate_values.written_out(command))
            for one in (one for text, asked in NOTED if text in texts for one in asked):
                with contextlib.suppress(Exception, SystemExit):  # what fails about one push says nothing of the next
                    found += added(*one)
                check_clock()  # an answer that came of a question cut short is none
                if found:
                    break  # one refusal refuses the line
    except (Exception, SystemExit, gate_last_net.Cut):  # noqa: BLE001 - it ends nothing but itself
        return ""
    lines = list(dict.fromkeys(found))
    return "Engineering loop: refused.\n" + "\n".join(f"- {line}" for line in lines) if lines else ""
