"""Let bash say which commands a line runs, and compare that with the gate's reading of the line.

Every program a made-up line names is a stand-in that only writes down its words. bash runs in an empty folder whose
PATH holds the stand-ins and nothing else, with no other environment, so no real program can start.
Run: python3 tests/shell_words/bash_words.py [--seed N] [--count N] [--show N]
"""
import argparse
import collections
import os
import random
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "plugins", "engineering-loop", "scripts"))

STANDINS = ("git", "gh", "rm", "grep", "sed", "cat", "cut", "head", "tr", "ls")
BASH = shutil.which("bash") or "/bin/bash"
TAG = re.compile(r"t\d+$")
BUILT = ("$(", "`", "<(", ">(")


def all_closed(reader, seconds=10):
    """Wait until every process of a line has ended (each holds the pipe's other end); say whether it did in time."""
    return bool(select.select([reader], [], [], seconds)[0])


class Sandbox:
    """A folder of stand-ins and an empty folder to run in."""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="bash-words-")
        self.stubs, self.work = os.path.join(self.root, "bin"), os.path.join(self.root, "work")
        self.log = os.path.join(self.root, "log")
        os.mkdir(self.stubs)
        for name in STANDINS:
            path = os.path.join(self.stubs, name)
            with open(path, "w", encoding="utf-8") as out:  # one printf, so words of two stand-ins never mix
                out.write(f'#!{BASH}\nIFS=$\'\\x1f\'\nwords="$*"\n'
                          f'printf \'%s\\x1f%s\\x1e\' {name} "$words" >>"$LOG"\n')
            os.chmod(path, 0o755)

    def run(self, line):
        """Return (the [name, word...] of each stand-in bash ran, whether bash read the whole line)."""
        shutil.rmtree(self.work, ignore_errors=True)
        os.mkdir(self.work)
        open(self.log, "w").close()
        env = {"PATH": self.stubs, "LOG": self.log, "HOME": self.work}
        reader, writer = os.pipe()
        try:
            with subprocess.Popen([BASH, "--norc", "--noprofile", "-c", line], cwd=self.work, env=env, text=True,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  errors="replace", start_new_session=True, pass_fds=(writer,)) as running:
                os.close(writer)
                writer = None
                try:
                    _, errors = running.communicate(timeout=10)
                    ended = all_closed(reader)
                except subprocess.TimeoutExpired:
                    ended = False
                if not ended:
                    os.killpg(running.pid, signal.SIGKILL)  # only the group this call started
                    return [], False
        finally:
            os.close(reader)
            if writer is not None:
                os.close(writer)
        with open(self.log, encoding="utf-8", errors="replace") as log:
            records = [record.split("\x1f") for record in log.read().split("\x1e") if record]
        records = [[re.sub(r"^/dev/fd/\d+$", "/dev/fd/63", word) for word in record] for record in records]
        return records, not re.search(r"syntax error|unexpected EOF|bad substitution", errors)

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


def gate_reads(line, folder):
    """Return the word lists the gate reads in a line, and whether it said it could not read a part."""
    from gate_shell import programs
    from gate_base import UNPARSED
    found = [tokens for tokens, _, _ in programs(line, folder)]
    return found, any(tokens[0] == UNPARSED for tokens in found)


def tagged(records):
    """Return {(program, tag): words} of the records that carry a tag as a word."""
    out = {}
    for record in records:
        name = os.path.basename(record[0])
        if name in STANDINS:
            for word in record[1:]:
                if TAG.match(word):
                    out[(name, word)] = record[1:]
                    break
    return out


def compare(line, box):
    """Return None when bash cannot read the line, else (missed, extra, other words, unread said)."""
    ran, whole = box.run(line)
    if not whole:
        return None
    truth = tagged(ran)
    found, unread = gate_reads(line, box.work)
    seen = tagged(found)
    missed = sorted(set(truth) - set(seen))
    extra = sorted(set(seen) - set(truth))
    other = sorted(key for key in set(truth) & set(seen)
                   if truth[key] != seen[key] and not any(mark in word for word in seen[key] for mark in BUILT)
                   and not any("$" in word or "{" in word for word in seen[key]))
    return missed, extra, [(key, truth[key], seen[key]) for key in other], unread


class Maker:
    """Random lines: commands, quoting, substitutions, comments, heredocs, case patterns and line ends."""

    def __init__(self, seed):
        self.random = random.Random(seed)
        self.tags = 0

    def pick(self, *choices):
        return self.random.choice(choices)

    def chance(self, part):
        return self.random.random() < part

    def tag(self):
        self.tags += 1
        return f"t{self.tags}"

    def data(self):
        """Text that looks like a command or breaks a count of brackets and quotes; bash never runs it."""
        return self.pick(")", "(", "))", " body(", "#", "# x)", "a;b", "|", "&&", "<<E", "esac", ";;", "x y", "{", "}",
                         "git " + self.tag(), "; git push " + self.tag(), "$(git " + self.tag() + ")",
                         "`git " + self.tag() + "`", "it's", 'say "', "\n", "\n)", "\\", "case x in", "${", "$(")

    def single(self):
        return "'" + self.data().replace("'", "") + "'"

    def double(self, depth):
        parts = []
        for _ in range(self.random.randint(1, 3)):
            if depth < 3 and self.chance(0.3):
                parts.append(self.sub(depth + 1))
            else:
                text = self.pick(")", "(", " body(", "#", "'", "it's", ";", "a b", "<<E", "\\\"", "\\$(", "\\`",
                                 "\\\\", "}", ")\n", "esac", "$$", "$v", "${v}", "${v:-)}", "${v:-'}", "|")
                parts.append(text)
        return '"' + "".join(parts) + '"'

    def word(self, depth):
        kind = self.random.randrange(14)
        if kind == 0:
            return self.single()
        if kind == 1:
            return self.double(depth)
        if kind == 2 and depth < 3:
            return self.sub(depth + 1)
        if kind == 3:
            return "$'" + self.pick("\\'", ")", "a\\')", "\\\\", "#", "\\n", "(") + "'"
        if kind == 4:
            return self.pick("\\)", "\\(", "\\'", '\\"', "\\#", "\\;", "\\`", "\\\\", "\\$(", "a\\ b", "a\\\nb")
        if kind == 5:
            return self.pick("a#b", "#x" if depth else "x#", "$#", "${#v}", "x$", "$$", "a=b", "-n", "{a,b}", "[x]",
                             "!", "}", "{", "case", "esac", "in", "do", "done", "fi", "then")
        if kind == 6:
            return self.pick("${v:-)}", "${v:-'}'}", '"${v:-")"}"', "${v:-\\}}", '"${v:-\'}"', "${v:-#}", "${v#)}",
                             "${v:-a b}", '"${v:-`git ' + self.tag() + '`}"', "${v:-$(git " + self.tag() + ")}",
                             '"${v:-$(git ' + self.tag() + ')}"')
        if kind == 7:
            return self.pick("$((1+2))", "$(( (1) ))", "$((1<<2))", '"$((2))"', "$[1+1]")
        if kind == 8 and depth < 3:
            return "<(" + self.list(depth + 1) + ")"
        return self.pick("a", "f.txt", "x", "-d:", "-f1", "+5p", "A.java")

    def sub(self, depth):
        if self.chance(0.25):
            if self.chance(0.5):
                inner = self.list(depth, simple=True).replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")
            else:
                inner = f"{self.pick('git', 'grep')} {self.tag()} {self.pick('a', chr(39) + ')' + chr(39), '# )')}"
            return "`" + inner.replace("\n", " ") + "`" if "#" not in inner else "`" + inner + "`"
        inner = self.list(depth)
        pad = self.pick("", " ", "\n")
        if inner.startswith("("):
            pad = self.pick(" ", "\n")
        return "$(" + pad + inner + self.pick("", " ", "\n") + ")"

    def simple(self, depth):
        words = [self.pick(*STANDINS), self.tag()]
        words += [self.word(depth) for _ in range(self.random.choice((0, 0, 1, 1, 2, 3)))]
        if self.chance(0.12):
            words.insert(0, self.pick("v=1", "v=')'", 'v="("', "v=$(git " + self.tag() + ")", "v=a#"))
        if self.chance(0.08):
            words.append(self.pick("2>&1", ">o", "2>/dev/null", "<<<')'", '<<<"$(git ' + self.tag() + ')"'))
        return " ".join(words)

    def comment(self):
        return "# " + self.pick("it's", ":)", ")", "(", '"', "`", "$(", "git " + self.tag(), "<<E", "esac", "\\",
                                "x ; git push " + self.tag(), ":) `", "${")

    def heredoc(self, depth):
        mark = self.pick("E", "EOF")
        quoted = self.chance(0.6)
        dash = self.pick("", "", "-")
        lines = [self.pick(")", "(", "it's", '"', "`", "git " + self.tag(), "# )", "$(", mark + " x", " " + mark,
                           "a\\", "\\", "<<" + mark, "'") for _ in range(self.random.randint(0, 3))]
        if not quoted:
            lines = [line for line in lines if line not in ("`", "$(") and not line.endswith("\\")]
            if self.chance(0.5):
                lines.append(self.pick("$(git %s)", "x `git %s` y", "'$(git %s)'", "\\$(git %s)", "\"$(git %s ')')\"")
                             % self.tag())
        open_mark = self.pick(f"'{mark}'", f'"{mark}"', f"\\{mark}") if quoted else mark
        tail = self.pick("", "", " ; git " + self.tag(), " # )", " && git " + self.tag())
        end = ("\t" if dash else "") + mark
        return f"cat {self.tag()} <<{dash}{open_mark}{tail}\n" + "".join(line + "\n" for line in lines) + end + "\n"

    def command(self, depth, simple=False):
        kind = 0 if simple or depth >= 3 else self.random.randrange(16)
        if kind == 1:
            return "(" + self.list(depth + 1) + self.pick("", " ", "\n") + ")"
        if kind == 2:
            return "{ " + self.list(depth + 1) + "\n}"
        if kind == 3:
            pattern = self.pick("x", "(x", "x|')'", "\")\"|x", "(\"(\"|x", "*", "?", "[x]", "x|y", "(x|esac)", "$v*",
                                "@(x)|x", "x|\\)")
            body = self.list(depth + 1)
            end = self.pick(";;", " ;;", "\n;;", "")
            end = end or "\n"
            other = self.pick("", " *) ;;", " ')') ;;")
            return f"case x in{self.pick(' ', chr(10))}{pattern}) {body}{end}{other if end != chr(10) else ''} esac"
        if kind == 4:
            return self.heredoc(depth)
        if kind == 5:
            return f"if true; then {self.list(depth + 1)}\nfi"
        if kind == 6:
            return f"for i in {self.pick('a', chr(39) + ')' + chr(39), '1 2')}; do {self.list(depth + 1)}\ndone"
        if kind == 7:
            return self.pick("x=", "local_=", "x+=") + self.sub(depth + 1)
        if kind == 8:
            return 'x="' + self.sub(depth + 1) + '"'
        return self.simple(depth)

    def list(self, depth, simple=False):
        out = self.command(depth, simple)
        for _ in range(self.random.choice((0, 0, 0, 1, 1, 2))):
            if out.endswith("\n"):
                join = ""
            else:
                join = self.pick("; ", " && ", " | ", "\n", " & ", ";", "&&", " &&\n", " |\n", " \\\n; ",
                                 " " + self.comment() + "\n", "\n" + self.comment() + "\n", " |& ", "; \\\n")
            out += join + self.command(depth, simple)
        if not simple and self.chance(0.12) and not out.endswith("\n"):
            out += " " + self.comment() + "\n"
        return out

    def line(self):
        self.tags = 0
        return self.list(0)


def count(seed, wanted, show=0, out=sys.stdout):
    """Compare `wanted` lines bash reads whole; return the Counter and the lines that differ."""
    maker, box, totals, wrong = Maker(seed), Sandbox(), collections.Counter(), []
    try:
        while totals["lines"] < wanted:
            line = maker.line()
            got = compare(line, box)
            if got is None:
                totals["not bash"] += 1
                continue
            missed, extra, other, unread = got
            totals["lines"] += 1
            for name, hit in (("missed", missed), ("extra", extra), ("other words", other)):
                totals[name] += bool(hit)
            totals["missed, not said unread"] += bool(missed and not unread)
            if missed or extra or other:
                wrong.append((line, missed, extra, other, unread))
    finally:
        box.close()
    print(dict(totals), file=out)
    for case in sorted(wrong, key=lambda item: (not item[1], len(item[0])))[:show]:
        print(repr(case[0]), "\n    missed", case[1], "extra", case[2], "words", case[3], "unread", case[4], file=out)
    return totals, wrong


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--count", type=int, default=5000)
    parser.add_argument("--show", type=int, default=20)
    args = parser.parse_args()
    count(args.seed, args.count, args.show)
