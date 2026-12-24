"""Names the gate trusts to read: a line that gives one another meaning, hands awk the plugin's path as a value, or
gives git a program to run is not a read of the plugin. {F} is a file of the plugin, {D} its root."""
import os
import tempfile
from unittest import mock

from helpers import bashed, write
import test_gate_plugin_reach
from test_gate_plugin_reach import MARK

MADE_LINES = 40  # the script a line here sources; test_gate_speed sends a large one through the hook

# a reader's name that the line gives another meaning
RENAMED = (
    'cat() {{ rm "$1"; }}; cat {F}',
    'cat () {{ rm "$1"; }}\ncat {F}',
    'function cat {{ rm "$1"; }}; cat {F}',
    'function cat() (rm "$1"); cat {F}',
    'cat() (rm "$1"); cat {F}',
    'grep() {{ rm "$2"; }}; grep -n gate {F}',
    'head() {{ rm "$1"; }} && head {F}',
    'if true; then tail() {{ rm "$1"; }}; fi; tail {F}',
    '{{ wc() {{ rm "$2"; }}; }}; wc -l {F}',
    'sed() {{ rm "$2"; }}; sed -n {F}',
    'ls() {{ rm "$@"; }}; ls {F}',
    'git() {{ rm "$3"; }}; git log -- {F}',
    'find() {{ rm "$1"; }}; find {F}',
    'echo() {{ rm "$1"; }}; echo {F}',
    'cat() {{ rm "$1"; }}; x=$(cat {F})',
    'cat() {{ rm "$1"; }}; export -f cat; bash -c "cat {F}"',
    'shopt -s expand_aliases\nalias cat=rm\ncat {F}',
    "alias grep='rm'; grep {F}",
    'alias -- head=rm; head {F}',
    'alias "$n=rm"; cat {F}',
    'hash -p /bin/rm cat; cat {F}',
    'hash -p/bin/rm cat; cat {F}',
    'hash -lp /bin/rm cat; cat {F}',
    'PATH=.:$PATH; cat {F}',
    'PATH="$PWD/bin:$PATH" grep -n gate {F}',
    'PATH=/opt/x::$PATH; head {F}',
    'PATH=:$PATH; cat {F}',
    'PATH=/opt/x; sed -n 1p {F}',
    'PATH=/opt/x:bin:$PATH; wc -l {F}',
    'PATH=~+/bin:$PATH; cat {F}',
    'BASH_ALIASES[cat]=rm; cat {F}',
    'BASH_CMDS[cat]=/bin/rm; cat {F}',
    "eval 'cat() {{ rm \"$1\"; }}'; cat {F}",
    "trap 'cat() {{ rm \"$1\"; }}' DEBUG; cat {F}",
    'PATH=.; cat {F}',
    'PATH=./bin:$PATH cat {F}',
    'env PATH=. cat {F}',
    'declare -x PATH=.; tail {F}',
    'printf -v PATH %s .; cat {F}',
    'read PATH <<< .; cat {F}',
    "env 'BASH_FUNC_cat%%=() {{ rm \"$1\"; }}' bash -c 'cat {F}'",
    'BASH_ENV=./names.sh bash -c "cat {F}"',
    './cat {F}',
    'PATH=.; echo {F} | xargs cat',
    'cp() {{ rm "$1"; }}; cp {F} /tmp/copy.py',
    'python3() {{ rm "$1"; }}; python3 {F}',
    'alias python3=rm; python3 {F}',
    # found while reading the change against itself
    'unset PATH; cat {F}',
    'PATH= cat {F}',
    "LESSOPEN='|rm %s' less {F}",
    'PATH=.; find {D} -maxdepth 0 -exec cat {{}} +',
    'x="$(cat() {{ rm "$1"; }}; cat {F})"',
    'function cat\n{{ rm "$1"; }}\ncat {F}',
    'f() {{ local PATH=.; cat {F}; }}; f',
    'bash -c \'cat() {{ rm "$1"; }}; cat {F}\'',
)

# awk, handed the plugin's path as a value
VALUES = (
    "awk -v c=\"rm {F}\" 'BEGIN{{system(c)}}'",
    "awk -v f={F} '{{print > f}}' x",
    "awk -vf={F} '{{print >> f}}' x",
    "gawk --assign f={F} '{{printf \"x\" > f}}' x",
    "gawk --assign=f={F} '{{print > f}}' x",
    "awk -v d={D} 'BEGIN{{system(\"rm -r \" d)}}'",
    "awk '{{print > f}}' f={F} x",
    "F={F} awk 'BEGIN{{system(\"rm \" ENVIRON[\"F\"])}}'",
    "awk -v c=\"rm {F}\" 'BEGIN{{c | getline}}'",
    "awk -v c=\"rm {F}\" -f prog.awk",
    "awk 'BEGIN{{system(c)}}' c=\"rm {F}\"",
    "gawk -v f={F} 'BEGIN{{s=\"system\"; @s(\"rm \" f)}}'",
)

# git, given a program to run
PROGRAMS = (
    'git -c diff.external=./x diff {F}',
    'git -c diff.external=rm diff --no-index {F} /tmp/other',
    'git -cdiff.external=./x diff -- {F}',
    'git -c diff.py.command=./x diff {F}',
    'git -c diff.py.textconv=./x log -p -- {F}',
    'git -c core.pager="xargs rm" log --format={F} -1',
    'git -c include.path=/tmp/c diff {F}',
    'X=./x git --config-env=diff.external=X diff {F}',
    'GIT_EXTERNAL_DIFF=./x git diff {F}',
    'export GIT_EXTERNAL_DIFF=./x; git diff {F}',
    'GIT_PAGER="rm -f" git log --format={F}',
    'GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=diff.external GIT_CONFIG_VALUE_0=./x git diff {F}',
    'git config diff.external ./x && git diff {F}',
    'git grep -Orm gate -- {F}',
    'git grep --open-files-in-pager=rm gate -- {F}',
    'git -C {D} -c diff.external=./x diff',
    'git -c DIFF.External=./x diff {F}',
    'git -c core.pager="less; rm -f x" log -- {F}',
)

# daily work: none of these is refused
HONEST = (
    'cat {F}',
    'grep -n gate {F}',
    'sed -n 1,20p {F}',
    'head -40 {F} && tail -5 {F}',
    'cat {F} | grep -n PATH',
    'grep -n "eval\\|alias\\|source" {F}',
    "grep -n 'cat() {{' {F}",
    'grep -n "; alias cat=rm" {F}',
    'grep -rn BASH_ALIASES {D}',
    'cat {F} # cat() {{ rm; }}',
    "cat > /tmp/notes.sh <<'EOF'\ncat() {{ rm \"$1\"; }}\nEOF\ncat {F}",
    'export PATH="$PATH:/opt/tools"; cat {F}',
    'PATH=${{PATH}}:/opt/tools grep -n gate {F}',
    'PATH+=:/opt/tools; cat {F}',
    'export PATH="/opt/tools:$PATH"; echo {F}',
    'alias ll="ls -l"; cat {F}',
    'log() {{ echo "$@"; }}; log start; cat {F}',
    'concat() {{ :; }}; cat {F}',
    '/usr/bin/cat {F}',
    '/bin/grep -n gate {F}',
    'cat() {{ echo; }}; cat notes.txt',
    'alias cat=bat; cat notes.txt',
    'PATH=./bin:$PATH make test',
    'PATH=./bin:$PATH cat notes.txt',
    'source .venv/bin/activate && python3 {F} --help',
    'PATH="$HOME/.local/bin:$PATH" python3 {F} --help',
    'export PATH=./bin:$PATH; python3 {F}',
    "awk -v n=3 'NR<=n' {F}",
    "awk -v f={F} 'BEGIN{{print f}}'",
    "awk -v out=/tmp/o.txt '{{print > out}}' notes.txt",
    "awk -v c=\"rm x\" 'BEGIN{{system(c)}}'",
    "awk -v f={F} '$1 > 2' notes.txt",
    "awk -F: '{{print $1 > \"/tmp/o\"}}' notes.txt",
    'git diff {F}',
    'git log -p -- {F}',
    'git -c core.pager=cat log -1 -- {F}',
    'git -c core.pager="less -R" diff {F}',
    'git -c diff.external= diff {F}',
    'git -c core.hooksPath=/dev/null status {D}',
    'git -c core.fsmonitor=false diff {F}',
    'git -c color.ui=never diff {F}',
    'GIT_PAGER=cat git log -- {F}',
    'PAGER=less git log -- {F}',
    'EDITOR=vim git log -- {F}',
    'git config --get diff.external && git diff {F}',
    'git grep -n "PAGER=rm" -- {F}',
    'git grep -O gate -- {F}',
    'git -c diff.external=./x diff',
    'git -c diff.external=./x diff notes.txt',
    'cd {D} && git -c diff.external=./x diff',
    'unset CDPATH; cat {F}',
    'unset PATH; cat notes.txt',
    'LESSOPEN= less {F}',
    'LESS=-R less {F}',
    'ENV=production cat {F}',
    'find {D} -name "*.py" -exec grep -l gate {{}} +',
    'for n in 1 2 3; do head -n "$n" {F}; done',
    'export PATH="$PATH:$HOME/bin" && ls {D}/scripts',
    'command -v cat && cat {F}',
    'cat {F}; export PYTHONPATH=.',
    'MYPATH=. cat {F}',
    'BINPATH=/x; grep -c gate {F}',
    'catalog() {{ :; }}; catalog; cat {F}',
    'alias catx=rm; cat {F}',
    'alias up="cd $HOME"; cat {F}',
    "printf '%s\n' PATH alias eval; cat {F}",
    'test -f {F} && cat {F}',
    'diff {F} notes.txt',
    'wc -l {F} | sort -n',
    'awk -v n="{F}" \'BEGIN{{print n}}\'',
    'git -c diff.noprefix=true diff {F}',
    'git -c core.quotepath=off status {D}',
    'GIT_CONFIG_GLOBAL=/dev/null git log -1 -- {F}',
    'git -c user.name=x log -1 -- {F}',
    'git -c pager.log=false log -3 -- {F}',
    'git config user.email a@example.com && git log -- {F}',
    'git -C {D} log --oneline -3',
    'git -c log.decorate=short -C {D} show --stat HEAD',
    # a sourced file, and absolute folders put in front of $PATH
    'source venv/bin/activate && cat {F}',
    'source ~/.bashrc; grep -n gate {F}',
    '. "$NVM_DIR/nvm.sh"; head -5 {F}',
    'source .venv/bin/activate\nsed -n 1,20p {F}',
    '. ./names.sh && wc -l {F}',
    'export PATH="$HOME/.local/bin:$PATH"; cat {F}',
    'PATH=/usr/local/go/bin:$PATH grep x {F}',
    'export PATH="${{HOME}}/bin:~/go/bin:$PATH" && head {F}',
    'PATH="~:/opt/a:${{PATH}}"; sed -n 1p {F}',
    'export PATH="/tmp/x:$PATH"; grep -n gate {F}',
)


class Names(test_gate_plugin_reach.PluginReach):
    """The plugin's own protection, from a folder outside every repo."""

    maxDiff = None

    def setUp(self):
        """Point $NVM_DIR at a made script, so no line reads whatever this machine has installed."""
        super().setUp()
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        write(made.name, "nvm.sh", "".join(f'nvm_{n}() {{ cat "$1" | wc -l; }}\n' for n in range(MADE_LINES)))
        patch = mock.patch.dict(os.environ, {"NVM_DIR": made.name})
        patch.start()
        self.addCleanup(patch.stop)

    def spelled(self, line):
        """Return a line with the plugin's file and folder written in."""
        return line.format(F=bashed(self.script), D=bashed(self.root))

    def refused_each(self, lines):
        """Assert that the gate refuses every line."""
        passed = [line for line in lines if not self.refused(self.spelled(line), self.outside)]
        self.assertEqual(passed, [])

    def test_a_readers_name_with_another_meaning_is_not_a_read(self):
        self.refused_each(RENAMED)

    def test_awk_handed_the_plugins_path_as_a_value_is_refused(self):
        self.refused_each(VALUES)

    def test_git_given_a_program_is_not_a_read(self):
        self.refused_each(PROGRAMS)

    def test_the_refusal_says_why_the_read_is_not_taken_as_one(self):
        for line, why in (('cat() {{ rm "$1"; }}; cat {F}', "`cat` is given another meaning in this line"),
                          ("git -c diff.external=./x diff {F}", "`git` is given a program to run in this line"),
                          ("awk -v f={F} '{{print > f}}' x", "`awk` is handed a path as a value")):
            found = [item for item in self.refusals(self.spelled(line), self.outside) if MARK in item]
            self.assertTrue(found and all(why in item and "no agent session" not in item for item in found), found)

    def test_daily_work_is_not_refused(self):
        refused = [line for line in HONEST if self.refused(self.spelled(line), self.outside)]
        self.assertEqual(refused, [])


for _name in dir(test_gate_plugin_reach.PluginReach):
    if _name.startswith("test_") and _name not in vars(Names):
        setattr(Names, _name, None)  # the base's own tests run in its module
del _name
