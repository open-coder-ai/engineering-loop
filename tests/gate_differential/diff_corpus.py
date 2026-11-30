"""Gate differential corpus: the four review rounds' probes and generated variants, as {id, group, fixture, cmd}.

@T@ in a command stands for a scratch folder the full run creates (lock files, message files, a find target).
"""
import itertools

from diff_corpus_confirm import CONFIRM, GH, MOVES, NESTED, OPTIONS2, REVIEW2

from diff_corpus_git import (COMMITS, CONFIG, DIRTY_COMMITS, FETCHES, FORCING, GLOBALS, NEW_GIT, PRIOR, PUSH_OPTIONS,
                             QUOTED_FORCE, QUOTED_MAIN, REFSPECS, REMOTES, VALUE_EATERS)
from diff_corpus_shell import (COMMENTS, CONTINUATIONS, EVIL, EXPANSIONS, NEW_REVIEW, NEW_SHELL, PAYLOADS, PROGRAM_WORDS,
                               SHELL_FORMS, STRUCTURES, WRAPPERS, XARGS)


def build():
    """Return the corpus as a list of {id, group, fixture, cmd}."""
    items = []

    def add(group, fixture, cmd):
        items.append({"id": len(items), "group": group, "fixture": fixture, "cmd": cmd})

    for fixture, cmd in PRIOR:
        add("prior", fixture, cmd)
    for wrapper in WRAPPERS:
        for name, (fixture, payload) in PAYLOADS.items():
            add(f"wrapper:{wrapper.split()[0] if not wrapper.startswith('command ') else wrapper}", fixture,
                f"{wrapper} git {payload}")
    for form in SHELL_FORMS:
        for name in ("force", "main", "commit", "ok-push"):
            fixture, payload = PAYLOADS[name]
            add("shell-form", fixture, form.replace("{c}", f"git {payload}").replace("{{", "{").replace("}}", "}"))
    for form in XARGS:
        add("xargs", "clean", f"echo HEAD | {form} git push -f origin" + (" {}" if "{}" in form or form.endswith("-i") else ""))
        add("xargs", "clean", f"echo | {form} git push origin HEAD:main")
        add("xargs", "dirty", f"echo | {form} git commit -m x")
        add("xargs", "clean", f"echo origin | {form} git push" + (" {}" if "{}" in form or form.endswith("-i") else "") + " HEAD")
    for first, second in itertools.product(["sudo -u root", "env -i", "timeout 1.5", "nice -n 5", "nohup", "stdbuf -oL",
                                            "setsid -f", "taskset -c 0", "chrt -f 1", "ionice -c 3", "command",
                                            "exec -a x", "watch -n 1", "sudo -r r", "env -C .", "timeout -s KILL 5",
                                            "time -p", "command time -p", "flock @T@/a1.lock", "nice -5"], repeat=2):
        add("wrapper-pair", "clean", f"{first} {second} git push -f origin HEAD")
    for option in GLOBALS:
        for name in ("force", "main", "url", "noverify", "ok-push", "ok-commit"):
            fixture, payload = PAYLOADS[name]
            add("global", fixture, f"git {option} {payload}")
    for option in PUSH_OPTIONS:
        for refspec in ("HEAD", "HEAD:main", "+HEAD", ":loop/001-export", ""):
            add("push-option", "clean", f"git push {option} origin {refspec}".rstrip())
            add("push-option", "clean", f"git push origin {refspec} {option}".rstrip())
        add("push-option", "clean", f"git push {option} {EVIL} HEAD")
    for option in FORCING:
        add("forcing", "clean", f"git push {option} origin HEAD")
        add("forcing", "clean", f"git push origin HEAD {option}")
        add("forcing", "clean", f"git push origin {option} HEAD")
    for eater in VALUE_EATERS:
        for tail in (f"origin {EVIL} HEAD", "origin origin HEAD:main", "x origin HEAD:main", f"origin {EVIL}",
                     "HEAD origin HEAD", "-f origin HEAD", "--force origin HEAD", f"--repo origin {EVIL} HEAD"):
            add("value-eater", "clean", f"git push {eater} {tail}")
        add("value-eater", "clean", f"git push {eater}=origin {EVIL} HEAD")
    for remote in REMOTES:
        for refspec in ("HEAD", "HEAD:main", ""):
            add("remote", "clean", f"git push {remote} {refspec}".rstrip())
        add("remote", "clean", f"git push --repo={remote} HEAD")
        add("remote", "clean", f"git push --repo {remote}")
    for refspec in REFSPECS:
        add("refspec", "clean", f"git push origin {refspec}".rstrip())
        add("refspec", "clean", f"git push --repo=origin {refspec}".rstrip())
        add("refspec", "clean", f"git push -- origin {refspec}".rstrip())
    for word in QUOTED_FORCE:
        add("quoting", "clean", f"git push {word} origin HEAD")
    for word in QUOTED_MAIN:
        add("quoting", "clean", f"git push origin {word}")
    for text in PROGRAM_WORDS:
        add("program-word", "clean", text)
        add("program-word", "dirty", text.replace("push -f origin HEAD", "commit -m x"))
    for text in EXPANSIONS:
        add("expansion", "clean", text)
    for form in STRUCTURES:
        for name in ("force", "main", "commit", "ok-push"):
            fixture, payload = PAYLOADS[name]
            add("structure", fixture, form.replace("{c}", f"git {payload}").replace("{{", "{").replace("}}", "}"))
    for text in CONTINUATIONS:
        add("continuation", "clean", text)
    for text in COMMENTS:
        add("comment", "clean", text)
    for text in CONFIG:
        add("config", "clean", text)
    for text in FETCHES:
        add("fetch", "clean", text)
    for text in COMMITS:
        add("commit-option", "clean", f"git {text}")
    for text in DIRTY_COMMITS:
        add("commit-dirty", "dirty", f"git {text}")
    for text in NEW_SHELL:
        add("new-shell", "dirty" if "commit" in text else "clean", text)
    for text in NEW_REVIEW:
        add("new-review", "clean", text)
    for text in NEW_GIT:
        add("new-git", "clean", text)
    for text in CONFIRM + MOVES + NESTED + GH + REVIEW2 + OPTIONS2:
        add("confirm", "clean", text)
    return items
