"""The texts, patterns and word lists the loop gate judge core shares (split out of gate_judge_core)."""
import re


DEFAULT_REF = re.compile(r"^(?:refs/)?(?:heads/|remotes/[^/]+/)?(?:origin/)?")  # a ref name as git expands it


HOOK_CALL_REFUSAL = ("loop_gate.py hook is run by the app before a tool call, with the call as its input: a command "
                     "that runs it could record a call that was never made (hook-seen.json). To judge a command, "
                     "use loop_gate.py check.")


AGENT_HOOK_REFUSAL = ("the Agent hook is run by the app around an Agent call, with the call as its input: a command "
                      "that runs it could seal a verifier's table no verifier returned. Start the agent; to record a "
                      "run by hand, use the run summary's begin and end.")


LINK_REFUSAL = ("loop settings: loop_paths.py set changes which specs folder, or which folder name in it, this repo's "
                "project is read from, and this repo has a project (its project/approval.json or status.json in the "
                "specs folder, or the driver's record in the loop's home). While a repo has a project its link is "
                "not changed by an agent's command: a person runs loop_paths.py set.")


WRAPPER_REFUSAL = ("a wrapper word the gate cannot read ({word} after {wrapper}): not an option, duration, mask or "
                   "priority it knows, so the command after it is not read. Write the wrapper's words out plainly, "
                   "or none.")


HIDDEN_PUSH = ("{program} runs a git push through a word the gate cannot read (a substitution or a variable): run "
               "the git push itself, written out.")


REF_WRITERS = ("push", "send-pack", "http-push", "fetch", "pull", "branch", "checkout", "switch", "symbolic-ref",
               "update-ref", "worktree", "config", "tag")


AFTER_SWITCH = ("merge", "commit", "cherry-pick", "pull", "rebase", "am")


FILTERS = ("env-filter", "tree-filter", "index-filter", "parent-filter", "msg-filter", "commit-filter",
           "tag-name-filter")


WRITERS = ("cp", "ln", "install", "tee", "truncate", "touch", "mkdir", "mkfifo", "mknod")


EDITORS = ("sed", "perl", "ruby", "dd", "rsync")


READ_BY_WORDS = ("rm", "unlink", "rmdir", "mv", "chmod", "chattr", "chown", "chgrp", "setfacl", *WRITERS,
                 *EDITORS)  # judged by their own words (hook_files)
