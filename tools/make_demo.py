"""Make the README's demo: capture real commands to docs/assets/demo.json, render it as an animated SVG.

    python3 tools/make_demo.py capture   run the real commands in a throwaway folder and write demo.json
    python3 tools/make_demo.py render    write docs/assets/demo.svg (animated) and demo-static.svg from demo.json
    python3 tools/make_demo.py check     fail when either is not what demo.json renders

The capture is the output of onboard.py doctor, onboard.py status and dry_run.py start, with three things replaced
and said so in demo.json: the throwaway folder's path, the dry run's sandbox path and the GitHub login.
"""
import html
import json
import os
import re
import textwrap
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
DEMO = os.path.join(ROOT, "docs", "assets", "demo.json")
sys.path.insert(0, SCRIPTS)
import loop_paths  # noqa: E402

SVG = os.path.join(ROOT, "docs", "assets", "demo.svg")
STATIC = os.path.join(ROOT, "docs", "assets", "demo-static.svg")
STEPS = (("onboard.py", "doctor", None), ("onboard.py", "status", None), ("dry_run.py", "start", 8))
SHOWN = "python3 <plugin-folder>/scripts/"
NOTE = ("Captured from real runs on Linux in a throwaway folder. Replaced: the folder's path (~/work), the dry run's "
        "sandbox path (~/dry-run) and the GitHub login (you). The dry run's output is cut after its first lines.")
WIDTH, LINE, PAD, SECONDS, COLUMNS = 880, 20, 24, 30, 104


def run(words, folder, env):
    """Start one command in the throwaway folder and return the finished process, its text read as UTF-8."""
    return subprocess.run(words, cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=False)


def capture():
    """Run each command for real and return the record that demo.json holds."""
    top = os.path.realpath(tempfile.mkdtemp())
    try:
        project = os.path.join(top, "work", "my-app")
        os.makedirs(os.path.join(top, "home"))
        os.makedirs(project)
        config = os.path.join(top, "home", ".gitconfig")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write("[user]\n\tname = A Person\n\temail = person@example.com\n")
        env = {**os.environ, "HOME": os.path.join(top, "home"), "GIT_CONFIG_GLOBAL": config, "PYTHONUTF8": "1",
               "ENGINEERING_LOOP_HOME": os.path.join(top, "home", ".engineering-loop")}
        run(["git", "init", "-q", project], project, env)
        login = run(["gh", "api", "user", "--jq", ".login"], project, env).stdout.strip()
        steps = []
        for script, word, keep in STEPS:
            done = run([sys.executable, os.path.join(SCRIPTS, script), word], project, env)
            text = "\n".join(done.stdout.splitlines()[:keep])
            text = text.replace(os.path.join(top, "work"), "~/work")
            text = re.sub(r"/tmp/engineering-loop-dry-run-\w+", "~/dry-run", text)
            text = text.replace(login, "you") if login else text
            steps.append({"command": f"{SHOWN}{script} {word}", "exit": done.returncode, "output": text.split("\n")})
            if word == "start":
                run([sys.executable, os.path.join(SCRIPTS, "dry_run.py"), "clean"], project, env)
        return {"note": NOTE, "steps": steps}
    finally:
        loop_paths.rmtree(top, ignore_errors=True)


def rows(record):
    """Return (kind, text) for each line the terminal shows: a prompt line for each command, then its output."""
    out = []
    for step in record["steps"]:
        out.append(("cmd", step["command"]))
        for line in step["output"]:  # a terminal wraps a long line: so does this
            out.extend(("out", part) for part in (textwrap.wrap(line, COLUMNS, subsequent_indent="  ") or [""]))
        out.append(("out", ""))
    return out[:-1]


def render(record, animate=True):
    """Return the SVG: animated, each line appearing in turn (all of it shows where animation is off), or still."""
    lines = rows(record)
    height = PAD * 2 + 34 + LINE * len(lines)
    colours = {"cmd": "#e6edf3", "out": "#9fb3c8"}
    box = f'width="{WIDTH}" height="{height}" viewBox="0 0 {WIDTH} {height}"'
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" {box} '
             'role="img" aria-label="A terminal: onboard.py doctor, onboard.py status and dry_run.py start, as run">',
             "<style>text{font:13px ui-monospace,SFMono-Regular,Menlo,Consolas,'DejaVu Sans Mono',monospace;"
             "white-space:pre}"]
    shown = [(index, kind) for index, (kind, text) in enumerate(lines) if text.strip()]
    step = 90.0 / max(len(shown), 1)
    for number, (index, kind) in enumerate(shown if animate else []):
        at = 2 + number * step
        later = at + 0.4
        parts.append(f"@keyframes a{index}{{0%,{at:.2f}%{{opacity:0}}{later:.2f}%,94%{{opacity:1}}100%{{opacity:0}}}}"
                     f".l{index}{{animation:a{index} {SECONDS}s linear infinite}}")
    parts.append("@media (prefers-reduced-motion:reduce){text{animation:none!important}}</style>")
    parts.append(f'<rect width="{WIDTH}" height="{height}" rx="10" fill="#0b1a30"/>')
    for at, colour in ((24, "#ff5f57"), (44, "#febc2e"), (64, "#28c840")):
        parts.append(f'<circle cx="{at}" cy="22" r="6" fill="{colour}"/>')
    for index, (kind, text) in enumerate(lines):
        if not text.strip():
            continue
        shown_text = ("$ " + text) if kind == "cmd" else text
        weight = ' font-weight="700"' if kind == "cmd" else ""
        name = f' class="l{index}"' if animate else ""
        parts.append(f'<text{name} x="{PAD}" y="{PAD + 34 + LINE * index}" fill="{colours[kind]}"{weight}>'
                     f"{html.escape(shown_text, quote=False)}</text>")
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main(argv):
    """Run capture, render or check."""
    command = argv[0] if argv else ""
    if command == "capture":
        with open(DEMO, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(capture(), handle, indent=1, ensure_ascii=False)
            handle.write("\n")
        return 0
    with open(DEMO, encoding="utf-8") as handle:
        record = json.load(handle)
    if command == "render":
        for path, animate in ((SVG, True), (STATIC, False)):
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(render(record, animate))
        return 0
    if command == "check":
        same = True
        for path, animate in ((SVG, True), (STATIC, False)):
            with open(path, encoding="utf-8") as handle:
                same = same and handle.read() == render(record, animate)
        print("demo.svg and demo-static.svg are what demo.json renders" if same else "the demo svgs differ: run render")
        return 0 if same else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
