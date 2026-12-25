"""Samples for runners read by their exit code: a stand-in prints what the real mocha and rake printed for them."""
import json
import os

from lean_samples import PY, write  # noqa: F401  (write: for the recording)
import lean_facts_cut as cutting

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "lean_runner_output.json")

MOCHA_HEAD = "const assert = require('assert');\nconst {slug} = require('../slug.js');\n"
MOCHA_OLD = MOCHA_HEAD + "it('one word stays', () => assert.equal(slug('a'), 'a'));\n"
MOCHA_NEW = MOCHA_HEAD + ("// it('cuts at 80 signs')\nit('hyphen', () => assert.equal(slug('a b'), 'a-b'));\n"
                          "it('joins words, in lower case', () => assert.equal(slug('c d'), 'c-d'));\n"
                          "for (const given of ['e f', 'g h']) {\n"
                          "  it(`joins ${given}`, () => assert.equal(slug(given), given.replace(' ', '-')));\n}\n"
                          "it('an empty text stays', () => assert.equal(slug(''), ''));\n")
RUBY_HEAD = "require 'minitest/autorun'\nrequire_relative '../slug'\n"
RUBY_OLD = RUBY_HEAD + ("class OldTest < Minitest::Test\n"
                        "  def test_a_word_stays\n    assert_equal 'a', slug('a')\n  end\nend\n")
RUBY_NEW = RUBY_HEAD + ("class NewTest < Minitest::Test\n"
                        "  def test_hyphen\n    assert_equal 'a-b', slug('a b')\n  end\n\n"
                        "  def test_empty\n    assert_equal '', slug('')\n  end\nend\n")
RAKE = "require 'rake/testtask'\nRake::TestTask.new(:test) do |t|\n  t.pattern = 'test/*_test.rb'\nend\n"
OWN_RAKE = "task :test do\n  ruby '-e', 'Dir.glob(\"./test/*_test.rb\").sort.each { |f| require f }'\nend\n"

SAMPLES = {
    "mocha": {
        "base": {"slug.js": "exports.slug = (t) => t;\n", "test/old.js": MOCHA_OLD},
        "change": {"slug.js": "exports.slug = (t) => t.split(' ').join('-');\n", "test/new.js": MOCHA_NEW},
        "args": [[], *(["-g", f"(^| ){name}$"] for name in (
            "hyphen", "cuts.at.80.signs", "joins.words..in.lower.case", "joins.g.h", "joins.x.y",
            "an.empty.text.stays"))]},
    "rake": {
        "base": {"slug.rb": "def slug(t)\n  t\nend\n", "test/old_test.rb": RUBY_OLD, "Rakefile": RAKE},
        "change": {"slug.rb": "def slug(t)\n  t.split.join('-')\nend\n", "test/new_test.rb": RUBY_NEW},
        "args": [["test"], *(["test", "TEST=test/new_test.rb", f"TESTOPTS=--name={name}"] for name in (
            "test_hyphen", "test_cut_at_80", "test_empty"))]}}
MODULE_HEAD = "import assert from 'assert';\n"
MODULE_NEW = MODULE_HEAD + ("import {slug, title} from '../slug.mjs';\n"
                            "it('hyphen', () => assert.equal(slug('a b'), 'a-b'));\n"
                            "it('capitals', () => assert.equal(title('a'), 'A'));\n"
                            "it('an empty text stays', () => assert.equal(slug(''), ''));\n")
SAMPLES["module-mocha"] = {
    "base": {"slug.mjs": "export const slug = (t) => t;\n", "test/old.mjs": MODULE_HEAD + (
        "import {slug} from '../slug.mjs';\nit('one word stays', () => assert.equal(slug('a'), 'a'));\n")},
    "change": {"slug.mjs": "export const slug = (t) => t.split(' ').join('-');\n"
                           "export const title = (t) => t.toUpperCase();\n", "test/new.mjs": MODULE_NEW},
    "args": [[], *(["-g", f"(^| ){name}$"] for name in ("hyphen", "capitals", "an.empty.text.stays"))]}
SAMPLES["own-rake"] = {**SAMPLES["rake"], "base": {**SAMPLES["rake"]["base"], "Rakefile": OWN_RAKE}}

# the stand-in: which tree it stands in is told by the files, what it was asked by its words
STAND_IN = '''import json, os, sys
folder = os.path.dirname(os.path.abspath(__file__))
source = next(name for name in ("slug.js", "slug.mjs", "slug.rb") if os.path.exists(name))
with open(source, encoding="utf-8") as handle:
    state = "change" if "split" in handle.read() else "base"
for name in os.listdir("test"):
    if name.startswith("new"):
        with open(os.path.join("test", name), encoding="utf-8") as handle:
            state += "+cut" if "= undefined;" in handle.read() else "+new"
with open(os.path.join(folder, "recorded.json"), encoding="utf-8") as handle:
    run = json.load(handle)[" ".join([state, *sys.argv[1:]])]
sys.stdout.reconfigure(encoding="utf-8")
sys.stdout.write(run["out"])
sys.exit(run["exit"])
'''


NO_TITLE = "SyntaxError: The requested module '../slug.mjs' does not provide an export named 'title'"


def states(sample):
    """Return {state: files}: the base, the base with the change's tests, and the change."""
    new = {path: text for path, text in sample["change"].items() if path.startswith("test/")}
    base = sample["base"]
    cut = {path: cutting.script(path, text, NO_TITLE) for path, text in new.items()}
    held = {"base": base, "base+new": {**base, **new}, "change+new": {**base, **sample["change"]}}
    return {**held, "base+cut": {**base, **cut}} if any(cut.values()) else held


def project(tool):
    """Return (base files, change, command) of a sample whose runner is the stand-in."""
    with open(FIXTURE, encoding="utf-8") as handle:
        runs = json.load(handle)[tool]["runs"]
    name = tool.rpartition("-")[2]
    base = {**SAMPLES[tool]["base"], f"bin/{name}": STAND_IN, "bin/recorded.json": json.dumps(runs)}
    return base, SAMPLES[tool]["change"], f"{PY} bin/{name}" + (" test" if name == "rake" else "")
