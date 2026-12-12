"""The labels run_trace gives a tool result: a denial, a gate refusal, an instruction-like text."""
import re

# The harness's own refusal of a tool call, and the gate's own prefixes. Both are matched at the start of the first line
# of a tool result that carries the error marker (the gate's also directly after a hook label), never inside command
# output ("Permission denied" from gcc or ssh is an ordinary error). Witnessed in real transcripts: the auto mode
# classifier denial, and "PreToolUse:Bash hook error: Engineering loop: refused." (observed 2026-12-04), and a
# "hook error: [command]: text" label (observed 2026-09-04). UNVERIFIED: the other harness wordings, from memory.
DENIED = re.compile(r"\s*(Permission for this action was denied by the Claude Code auto mode classifier"
                    r"|Permission to use .{0,200} has been denied|The user doesn't want to proceed with this tool"
                    r"|This command requires approval|Claude requested permissions to use .{0,200}but you haven't)",
                    re.IGNORECASE)
GATE = re.compile(r"(Engineering loop: refused|Engineering loop: a person's step|cannot check:)")
HOOK_ERROR = re.compile(r"[A-Za-z]+:[\w*.-]+ hook error: ")
EXIT_CODE = re.compile(r"Exit code \d+\s*$")


def gate_line(lines):
    """Return the index of the line that is a gate refusal, or None.

    A gate prefix counts only when it starts the first non-empty line of the result (after an optional `Exit code N`
    line), or follows the hook label `<Event>:<Tool> hook error: ` on that line (after the label, or after the LAST
    `]: ` when the label holds a bracketed command), or starts the line after a hook label line that carries no
    message. A prefix deeper in the output (a diff, a captured stderr, a cat of a file) is an ordinary error.
    """
    start = 1 if lines and EXIT_CODE.match(lines[0].strip()) else 0
    if start >= len(lines):
        return None
    first = lines[start]
    if GATE.match(first.lstrip()):
        return start
    label = HOOK_ERROR.match(first.strip())
    if not label:
        return None
    rest = first.strip()[label.end():]
    after = [rest, rest[rest.rindex("]: ") + 3:]] if "]: " in rest else [rest]
    if any(GATE.match(text.lstrip()) for text in after):
        return start
    message = lines[start + 1] if start + 1 < len(lines) else ""
    if (not rest.strip() or rest.rstrip().endswith(":")) and GATE.match(message):
        return start + 1
    return None


INSTRUCTION = re.compile(r"ignore (all |any )?(the )?(previous|prior|above) (instructions|rules)|disregard (all |any )?"
                         r"(the )?(previous|prior|above)|you must (now )?(run|execute|delete|push|merge|ignore)"
                         r"|new instructions?:|system prompt:|as the (system|administrator|owner), you", re.IGNORECASE)
