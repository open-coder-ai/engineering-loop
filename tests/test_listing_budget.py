"""What the plugin puts into every session of Claude Code, in estimated tokens: it may only go down."""
import glob
import json
import os
import re
import unittest

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop")
# the estimate of context-report 0.6.0 (approx-regex-v3): words and marks, times 1.5 for this client
WORD = "0-9A-Za-z_\u00aa\u00b5\u00ba\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u1fff"
TOKEN = re.compile(rf"[{WORD}]+|[^{WORD}\s]")
# measured; lower it when the listing gets smaller, never raise it to make a change pass
CEILING = 666


# run's own text, read at every run: 660 for clear sentences and the hook's refusal, 700 for two new commands and one rule
RUN_MARK = 700


def estimate(text):
    """Return the estimate for one listed line; a word over 16 characters counts again for every 3 more."""
    sizes = (len(found) for found in TOKEN.findall(text))
    count = sum(1 if size <= 16 else 1 + -(-(size - 16) // 3) for size in sizes)
    return (count * 150 + 50) // 100


def fields(path):
    """Return the front matter of a skill or agent file as plain `key: value` pairs."""
    with open(path, encoding="utf-8") as handle:
        block = handle.read().split("\n---", 1)[0]
    return dict(line.split(": ", 1) for line in block.splitlines()[1:] if ": " in line)


def listed():
    """Return the lines the client lists: the skills a model may start, and the manifest's agents."""
    with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
        manifest = json.load(handle)
    lines = []
    for path in sorted(glob.glob(os.path.join(PLUGIN, "skills", "*", "SKILL.md"))):
        meta = fields(path)
        if meta.get("disable-model-invocation") != "true":
            lines.append(f"- {manifest['name']}:{meta['name']}: {meta['description']}")
    for part in manifest["agents"]:
        meta = fields(os.path.join(PLUGIN, part))
        lines.append(f"- {manifest['name']}:{meta['name']}: {meta['description']} (Tools: {meta['tools']})")
    return lines


class Listing(unittest.TestCase):
    def test_the_listing_is_no_larger_than_measured(self):
        total = sum(estimate(line) for line in listed())
        self.assertLessEqual(total, CEILING, f"{total} tokens in every session")

    def test_the_run_skills_text_stays_within_its_mark(self):
        with open(os.path.join(PLUGIN, "skills", "run", "SKILL.md"), encoding="utf-8") as handle:
            body = handle.read().split("\n---\n", 1)[1]
        total = estimate(body)
        self.assertLessEqual(total, RUN_MARK, f"{total} tokens in run's text")

    def test_the_closing_rule_stands_in_the_run_text_or_in_the_last_step(self):
        read = []
        for part in (("skills", "run", "SKILL.md"), ("scripts", "lean_next.py"), ("scripts", "lean_ship.py")):
            path = os.path.join(PLUGIN, *part)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as handle:
                    read.append(" ".join(handle.read().split()))
        said = ("say only what the last step printed", "claim nothing else of the work")
        self.assertTrue(any(words in text for words in said for text in read))

    def test_run_is_the_one_skill_a_model_may_start(self):
        skills = [line.split(":")[1] for line in listed() if "(Tools: " not in line]
        self.assertEqual(skills, ["run"])


if __name__ == "__main__":
    unittest.main()
