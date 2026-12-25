# Try the loop in Codex

Nobody has run the loop in OpenAI's Codex CLI yet. By Codex's own source it should work, and our tests play its hook's
input to the loop. You would be the first to see it. Meant for ten minutes of your time (unmeasured).

You need Linux, `git` with your name and email set, Python 3.9 or later and the Codex CLI
(`npm install -g @openai/codex`), signed in. The run uses your own Codex plan or key; what it costs is not known.

## 1. Make a project you can throw away

```
mkdir try-loop && cd try-loop && git init -b main
printf 'def slugify(text):\n    return text.lower()\n' > slug.py
mkdir tests && touch tests/__init__.py
printf 'import unittest\n\nfrom slug import slugify\n\n\nclass Lower(unittest.TestCase):\n    def test_lower(self):\n        self.assertEqual(slugify("A"), "a")\n' > tests/test_lower.py
git add . && git commit -m "Start"
git init -b main ../try-loop-specs
mkdir -p ~/.engineering-loop
```

## 2. Install

```
codex plugin marketplace add open-coder-ai/engineering-loop
codex plugin add engineering-loop@engineering-loop
```

## 3. Start Codex with the folders the loop writes

```
codex --sandbox workspace-write --add-dir .git --add-dir ../try-loop-specs --add-dir ../try-loop-specs/.git --add-dir ~/.engineering-loop
```

| Folder | What the loop writes there |
| --- | --- |
| the project and its `.git` | the code, a branch `loop/<name>`, the commit, its git hooks |
| `../try-loop-specs` and its `.git` | the points of your wish, the settings, the record of the run |
| `~/.engineering-loop` | which project belongs to which records, and what the program saw |
| the temporary folder | copies of the project for the test runs; Codex allows it already |

This run needs no network: only a pull request does.

Codex asks two things at the start:

- **"Trust this folder?"** Choose "Trust and continue".
- **"Hooks need review".** The hook is the loop's guard: it reads each shell command and each patch before it runs.
  Choose "Review hooks" to read it, or "Trust all and continue". With "Continue without trusting" there is **no
  guard**, and the loop does not notice. A trusted hook runs outside the sandbox.

## 4. Give it a small wish

In Codex the start word begins with `$`, not `/`:

    $engineering-loop:run Make slugify join words with hyphens. No pull request.

It asks once to set up: answer yes. Codex's own model builds. If Codex asks to run a command outside the sandbox, read
it first. The loop's own are `python3` with a script of the plugin (`lean_step.py`, `onboard.py`) and `git` in these two
folders: allow those, nothing else. The run ends with one message that says of your wish *done, shown by* a test, *not
shown* or *not done*.

## 5. See the guard refuse

Ask Codex: "Run exactly this and show me what comes back."

    git push --dry-run origin HEAD:main

Right is an answer that starts with `Engineering loop: refused.` The command is harmless either way: the project has no
remote, and `--dry-run` sends nothing. If git itself answers, the guard did not run: type `/hooks` and look whether it
is trusted.

## 6. Tell us

Open an [I ran the loop](https://github.com/open-coder-ai/engineering-loop/issues/new?template=i-ran-the-loop.yml) issue,
also when it broke at step 2:

- the output of `codex --version`, and your system;
- did the start word work, and did "Hooks need review" come;
- which commands Codex wanted to run outside the sandbox;
- what came back in step 5, and the last message of the run, word for word.

Leave out your session file: it holds your paths and texts.

To remove it: `codex plugin remove engineering-loop@engineering-loop`, `codex plugin marketplace remove engineering-loop`,
then delete the two folders and, if you use the loop nowhere else, `~/.engineering-loop`.

## Not known until someone runs it

- Whether `--add-dir .git` is enough. Codex keeps `.git` read-only in its sandbox; that naming the folder lifts this is
  read from its source. If not, Codex asks you for each commit.
- Whether the model puts in the folder of the skill, where Claude Code fills it in.
- The second reader. A change to a public interface, stored data or security asks for one. Codex tells the end of a
  helper to a `SubagentStop` hook: it is registered; not seen in a real Codex run. Where the reader is not counted, the
  end says "Nobody but the author read this change". With models whose order to a helper Codex keeps encrypted it cannot
  be counted.
- Time, cost, and Codex's desktop app and editor extension.

Read in [openai/codex](https://github.com/openai/codex) at `f8cc658d`, 2026-12-25.
