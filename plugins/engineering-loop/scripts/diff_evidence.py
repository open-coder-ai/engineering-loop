"""List evidence in a diff for a reviewer, one numbered item per hit: five Python detectors; it never gates (exit 0)."""
import argparse
import ast
import bisect
import collections
import os
import re
import stat
import sys
import time
import warnings

import loop_md
import loop_paths
from check_sizing import is_test
from loop_md import console_replace

MAX_FILE_BYTES = 256 * 1024
MAX_DIFF_CHARS = 16 * 1024 * 1024
MAX_CHANGED_LINES = 200_000
MAX_CHANGED_FILES = 2000
MAX_CHANGED_BYTES = 48 * 1024 * 1024
MAX_MATCH_WORK = 400_000
MAX_CACHED_BYTES = 512 * 1024
MAX_COPY_LINES = 300
MAX_USE_FILES = 1500
MAX_USE_BYTES = 32 * 1024 * 1024
SECONDS_PER_10K_LINES = 5.0
GREP_CHUNK = 50
TIER = "B"
READ_FLAGS = ("-c", "core.fsmonitor=false", "-c", "core.quotepath=off", "-c", "diff.external=", "-c",
              "protocol.allow=never")
# a partial clone fetches a missing object through the repo's own config: no lazy fetch, no transport, for every call
SAFE_ENV = {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
REGULAR = ("100644", "100755")
HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
TREE_ENTRY = re.compile(r"(\d{6}) (\w+) ([0-9a-f]{40,64}) +(\d+|-)\t(.*)", re.DOTALL)
STRING_CONSTANT = re.compile(r"""Constant\(value=(?:'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")\)""")
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
ASSERT_EQUAL = frozenset({"assertEqual", "assertEquals", "assertListEqual", "assertDictEqual", "assertTupleEqual",
                          "assertSetEqual", "assertSequenceEqual", "assertMultiLineEqual"})
STEADY_NAMES = ("deterministic", "stable", "same")
NOT_CHECKED_ALWAYS = (
    "Python only; the other languages are not read",
    "a file that does not parse is named above and gets no hits, so a guard deleted in it is not listed",
    "new-knob: dataclass fields, click options and defaults read from a config object are not read",
    ("dead-on-arrival: methods, names bound inside a function or a branch, and decorated definitions are not read; "
     "a variable of the same name in another file counts as a use"),
    "pass-through-wrapper: a call that forwards its parameters as keywords (`real(a=a)`) is not read",
    "removed-guard: `continue` and `sys.exit()` guards are not read",
    ("test-recomputes-expected: a call reached only through an alias, a loop or a second assignment, and a helper "
     "that calls the function under test, are not resolved"),
)

class Change:
    """The lines a diff added and removed in one file."""

    def __init__(self):
        """Start empty."""
        self.added, self.removed, self.created, self.deleted = set(), [], False, False
        self.sorted_lines = None

    def touches(self, first, last):
        """Say whether the diff added a line between two line numbers, inclusive."""
        if self.sorted_lines is None:
            self.sorted_lines = sorted(self.added)
        index = bisect.bisect_left(self.sorted_lines, first)
        return index < len(self.sorted_lines) and self.sorted_lines[index] <= last


class Budget:
    """The time the run may take: 5 seconds per 10,000 changed lines, at least 5."""

    def __init__(self, clock=None):
        """Not started; `clock` is a function that returns seconds, `time.monotonic` when None (tests pass a fake)."""
        self.deadline, self.clock = None, clock

    def now(self):
        """Return the seconds on the clock."""
        return (self.clock or time.monotonic)()

    def start(self, lines):
        """Set the deadline from the number of changed lines."""
        self.deadline = self.now() + SECONDS_PER_10K_LINES * max(1.0, lines / 10000)

    def over(self):
        """Say whether the time is up."""
        return self.deadline is not None and self.now() > self.deadline


def ask(repo, *args):
    """Run one read-only git command with fetching and transports off; return the process, or None on failure."""
    kept = {name: os.environ.get(name) for name in SAFE_ENV}
    os.environ.update(SAFE_ENV)
    try:
        return loop_paths.asked_git(repo, *READ_FLAGS, *args)
    except Exception:  # noqa: BLE001 - a missing git or a timeout is "cannot check", never a verdict
        return None
    finally:
        for name, value in kept.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def resolve(repo, revision):
    """Return the full commit id a revision names, or None."""
    done = ask(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{revision}^{{commit}}")
    return done.stdout.strip() if done is not None and done.returncode == 0 and done.stdout.strip() else None


def read_tree(repo, commit):
    """Return {path: (mode, type, object id, size)} for every file at a commit, or None."""
    done = ask(repo, "ls-tree", "-r", "--long", "-z", "--end-of-options", commit)
    if done is None or done.returncode != 0:
        return None
    tree = {}
    for entry in done.stdout.split("\0"):
        found = TREE_ENTRY.fullmatch(entry)
        if found:
            tree[found.group(5)] = (found.group(1), found.group(2), found.group(3),
                                    int(found.group(4)) if found.group(4).isdigit() else 0)
    return tree


def header_name(text, prefix):
    """Return (path, quoted) from a diff file header; path is None for /dev/null."""
    text = text.split("\t")[0]
    if text == "/dev/null":
        return None, False
    if text.startswith('"'):
        return None, True
    return text.removeprefix(prefix), False


def parse_diff(text, notes, budget):
    """Return {path: Change} from a zero-context diff; hunks are read by their counts, never by their first column."""
    changes, lines, index = {}, text.split("\n"), 0
    old = new = current = None
    while index < len(lines):
        line = lines[index]
        index += 1
        if index % 20000 == 0 and budget.over():
            notes.append("time limit: the diff was not read to its end")
            break
        if line.startswith("diff --git "):
            old = new = current = None
        elif line.startswith("--- ") and current is None:
            old = header_name(line[4:], "a/")
        elif line.startswith("+++ ") and old is not None:
            new = header_name(line[4:], "b/")
            path = new[0] or old[0]
            current = Change()
            current.created, current.deleted = old[0] is None, new[0] is None
            if path is None:
                notes.append("a changed file whose name needs quoting: not read")
            else:
                changes[path] = current
        elif current is not None and (found := HUNK.match(line)):
            old_at, old_left = int(found.group(1)), 1 if found.group(2) is None else int(found.group(2))
            new_at, new_left = int(found.group(3)), 1 if found.group(4) is None else int(found.group(4))
            while (old_left > 0 or new_left > 0) and index < len(lines):
                body = lines[index]
                index += 1
                if body.startswith("-"):
                    current.removed.append((old_at, body[1:]))
                    old_at, old_left = old_at + 1, old_left - 1
                elif body.startswith("+"):
                    current.added.add(new_at)
                    new_at, new_left = new_at + 1, new_left - 1
                elif not body.startswith("\\"):
                    break
    return changes


def parse_source(data):
    """Return (tree, reason): the syntax tree of Python source bytes, or why it cannot be read."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(data), None
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None, "unparseable"


def functions(tree):
    """Return {qualified name: function node} for every function in a tree, classes and functions nested."""
    found = {}

    def visit(node, prefix):
        """Walk one level of children."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, FUNCTIONS):
                found.setdefault(prefix + child.name, child)
                visit(child, prefix + child.name + ".")
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + ".")
            else:
                visit(child, prefix)

    visit(tree, "")
    return found


def span(node):
    """Return the first and last line of a definition, decorators included."""
    first = min([node.lineno] + [item.lineno for item in getattr(node, "decorator_list", [])])
    return first, node.end_lineno or node.lineno


def owner_map(tree):
    """Return a list indexed by line number: the qualified name of the innermost function holding that line."""
    spans = sorted((span(function)[0], -span(function)[1], name) for name, function in functions(tree).items())
    total = max([-negative for _, negative, _ in spans], default=0) + 2
    owner, stack, index = [""] * total, [], 0
    for line in range(1, total):
        while stack and stack[-1][0] < line:
            stack.pop()
        while index < len(spans) and spans[index][0] == line:
            stack.append((-spans[index][1], spans[index][2]))
            index += 1
        owner[line] = stack[-1][1] if stack else ""
    return owner


def owner_of(owner, line):
    """Return the function holding a line, or "" outside every function."""
    return owner[line] if 0 <= line < len(owner) else ""


def plain(node):
    """Return a node's dump with every string constant blanked, so a changed message does not make a new guard."""
    return STRING_CONSTANT.sub("Constant(value='')", ast.dump(node))


def dotted(node):
    """Return the last name of a call's function expression, or None."""
    func = node.func if isinstance(node, ast.Call) else node
    if isinstance(func, ast.Name):
        return func.id
    return func.attr if isinstance(func, ast.Attribute) else None


class Run:
    """One run: the two commits, their file lists, the parsed files and the notes about what was not read."""

    def __init__(self, repo, base, head, clock=None):
        """Keep the repository and the two commit ids; `clock` replaces the time box's clock."""
        self.repo, self.base, self.head = repo, base, head
        self.trees, self.notes, self.items = {}, [], []
        self.cache, self.cached_bytes = collections.OrderedDict(), 0
        self.uses, self.names = {}, {}
        self.budget, self.changes = Budget(clock), {}

    def note(self, text):
        """Record one thing that was not checked."""
        if text not in self.notes:
            self.notes.append(text)

    def add(self, path, line, detector, text):
        """Record one hit."""
        self.items.append((path, line, detector, text))

    def tree(self, side):
        """Return the file list of one side, or None when git cannot give it."""
        if side not in self.trees:
            self.trees[side] = read_tree(self.repo, self.base if side == "base" else self.head)
        return self.trees[side]

    def data(self, side, path):
        """Return (bytes, reason): a regular file at a commit, never a symlink, over the cap, or a submodule."""
        tree = self.tree(side)
        if tree is None:
            return None, "git cannot list the files"
        entry = tree.get(path)
        if entry is None:
            return None, "absent"
        if entry[0] not in REGULAR or entry[1] != "blob":
            return None, "not a regular file"
        if entry[3] > MAX_FILE_BYTES:
            return None, "over 256 KiB, not parsed"
        done = ask(self.repo, "cat-file", "blob", entry[2])
        if done is None or done.returncode != 0:
            return None, "git cannot read it"
        return done.stdout.encode("utf-8", errors="surrogateescape"), None

    def parsed(self, side, path):
        """Return the syntax tree of a file at one side, or None after noting why not.

        Trees are kept only while the source of the trees held stays under 4 MiB; the least recently used goes first.
        """
        key = (side, path)
        if key in self.cache:
            self.cache.move_to_end(key)
        else:
            data, reason = self.data(side, path)
            tree, size = None, 0
            if data is not None:
                size = len(data)
                tree, reason = parse_source(data)
            self.cache[key] = (tree, reason, size)
            self.cached_bytes += size
            while self.cached_bytes > MAX_CACHED_BYTES and len(self.cache) > 1:
                self.cached_bytes -= self.cache.popitem(last=False)[1][2]
        tree, reason, _ = self.cache[key]
        if tree is None and reason != "absent":
            self.note(f"{loop_md.shown(path)}: {reason}" + (" at the base commit" if side == "base" else ""))
        return tree

    def names_of(self, path):
        """Return the set of names a head file reads, without keeping its tree; None after noting why not."""
        if path not in self.names:
            data, reason = self.data("head", path)
            found = None
            if data is not None:
                tree, reason = parse_source(data)
                found = frozenset(name for name, _ in used_names(tree)) if tree is not None else None
            if found is None:
                self.note(f"{loop_md.shown(path)}: {reason}")
            self.names[path] = found
        return self.names[path]

    def sources(self, tests):
        """Yield (path, change) for the changed Python files that are tests or are not, skipping deleted files."""
        for path in sorted(self.changes):
            change = self.changes[path]
            if change.deleted or is_test(path) != tests:
                continue
            if self.budget.over():
                self.note("time limit: the remaining files were not read")
                return
            yield path, change


def exported(tree):
    """Return the names a module lists in __all__."""
    names = set()
    for node in tree.body:
        listed = isinstance(node, ast.Assign) and isinstance(node.value, (ast.List, ast.Tuple))
        if listed and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            names.update(item.value for item in node.value.elts
                         if isinstance(item, ast.Constant) and isinstance(item.value, str))
    return names


def is_environ(node):
    """Say whether a node is os.environ or a bare environ."""
    return (isinstance(node, ast.Attribute) and node.attr == "environ") or (isinstance(node, ast.Name)
                                                                          and node.id == "environ")


def reads_environment(node):
    """Say whether a node reads an environment variable: os.getenv(), environ.get() or environ[...]."""
    if isinstance(node, ast.Call):
        return dotted(node) == "getenv" or (dotted(node) == "get" and isinstance(node.func, ast.Attribute)
                                            and is_environ(node.func.value))
    return isinstance(node, ast.Subscript) and is_environ(node.value) and isinstance(node.ctx, ast.Load)


def parameters(function):
    """Return (all parameter names, names with a default) of a function."""
    args = function.args
    positional = args.posonlyargs + args.args
    defaulted = {arg.arg for arg, _ in zip(reversed(positional), reversed(args.defaults))}
    defaulted |= {arg.arg for arg, default in zip(args.kwonlyargs, args.kw_defaults) if default is not None}
    names = {arg.arg for arg in positional + args.kwonlyargs}
    names |= {arg.arg for arg in (args.vararg, args.kwarg) if arg}
    return names, defaulted


def new_knobs(run):
    """Detector 1: an added flag, environment read, or defaulted parameter in code that already existed.

    A new file and a new function are not listed: their options and parameters are the thing being added.
    """
    for path, change in run.sources(False):
        if change.created:
            continue
        head, base = run.parsed("head", path), run.parsed("base", path)
        if head is None or base is None:
            continue
        before, owner = functions(base), owner_map(head)
        for node in ast.walk(head):
            line = getattr(node, "lineno", 0)
            if line not in change.added or (owner_of(owner, line) and owner_of(owner, line) not in before):
                continue
            if isinstance(node, ast.Call) and dotted(node) == "add_argument":
                flag = next((a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)),
                            "an argument")
                run.add(path, line, "new-knob", f"adds the command-line option `{loop_md.shown(flag)}`")
            elif reads_environment(node):
                run.add(path, line, "new-knob", "adds a read of an environment variable")
        for name, function in functions(head).items():
            if name not in before:
                continue  # a parameter on a new function is not listed
            old_names, _ = parameters(before[name])
            _, defaulted = parameters(function)
            for arg in function.args.posonlyargs + function.args.args + function.args.kwonlyargs:
                if arg.arg in defaulted and arg.arg not in old_names:
                    run.add(path, arg.lineno, "new-knob", f"adds the parameter `{arg.arg}` with a default to `{name}`")


def module_names(tree):
    """Return the names a module binds at its top level by def, class or plain assignment."""
    names = set()
    for node in tree.body:
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def definitions(tree, change, old_names):
    """Yield (name, first line, last line) for the undecorated module-level names the diff added."""
    for node in tree.body:
        found = []
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)) and not node.decorator_list:
            found = [node.name]
        elif isinstance(node, ast.Assign):
            found = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
            found = [node.target.id]
        if node.lineno not in change.added:
            continue
        for name in found:
            if name not in old_names:
                yield name, node.lineno, node.end_lineno or node.lineno


def used_names(tree):
    """Yield (name, line) for every name a tree reads: names, attributes and imported names."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Store):
            yield node.id, node.lineno
        elif isinstance(node, ast.Attribute):
            yield node.attr, node.lineno
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                for part in alias.name.split("."):
                    yield part, node.lineno


def collect_uses(tree):
    """Return {name: [lines]} of every name a tree reads."""
    index = collections.defaultdict(list)
    for name, line in used_names(tree):
        index[name].append(line)
    return index


def use_index(run, path):
    """Return {name: [lines]} of every name a changed head file reads, or None when the file cannot be read."""
    if path not in run.uses:
        tree = run.parsed("head", path)
        run.uses[path] = collect_uses(tree) if tree is not None else None
    return run.uses[path]


def packaging_names(run):
    """Return the set of words in the files that name entry points, read once from the head commit."""
    if "packaging" not in run.names:
        text = ""
        for name in ("pyproject.toml", "setup.cfg"):
            data, reason = run.data("head", name)
            if reason not in (None, "absent"):
                run.note(f"{name}: {reason}; the entry points it names are not known, so a function it names may be "
                         "listed as dead")
            text += (data or b"").decode("utf-8", errors="replace") + "\n"
        run.names["packaging"] = frozenset(re.findall(r"\w+", text))
    return run.names["packaging"]


def candidates(run):
    """Return [(path, name, first line, last line)] of the added names with no use in their own file."""
    found, packaging = [], packaging_names(run)
    for path, change in run.sources(False):
        head = run.parsed("head", path)
        if head is None:
            continue
        old_names = set()
        if not change.created:
            base = run.parsed("base", path)
            if base is None:
                continue
            old_names = module_names(base)
        public = exported(head)
        index = use_index(run, path)
        for name, first, last in definitions(head, change, old_names):
            if run.budget.over():
                run.note("time limit: dead-on-arrival did not read the rest of the added names")
                return found
            if (name.startswith("__") and name.endswith("__")) or name in public or name == "main":
                continue
            if name.startswith("test") or name in packaging:
                continue
            if any(not first <= line <= last for line in index.get(name, ())):
                continue
            found.append((path, name, first, last))
    return found


def mentioned_in(run, names):
    """Return the head Python files that mention any of the names as a word, or None when git cannot say."""
    patterns = [item for name in names for item in ("-e", name)]
    done = ask(run.repo, "grep", "-l", "-z", "-w", "-F", "-I", "--no-color", *patterns, run.head, "--", "*.py")
    if done is None or done.returncode not in (0, 1):
        return None
    prefix = run.head + ":"
    return [entry[len(prefix):] for entry in done.stdout.split("\0") if entry.startswith(prefix)]


def dead_on_arrival(run):
    """Detector 2: an added module-level name that no tracked Python file uses, by AST name use."""
    pending = candidates(run)
    seen_files, seen_bytes = set(), 0
    for start in range(0, len(pending), GREP_CHUNK):
        chunk = pending[start:start + GREP_CHUNK]
        if run.budget.over():
            run.note("time limit: dead-on-arrival did not read the rest of the added names")
            return
        files = mentioned_in(run, sorted({name for _, name, _, _ in chunk}))
        if files is None:
            run.note("dead-on-arrival: git grep failed, the added names were not checked")
            continue
        seen_files.update(files)
        seen_bytes += sum(run.tree("head").get(name, (0, 0, 0, 0))[3] for name in files)
        if len(seen_files) > MAX_USE_FILES or seen_bytes > MAX_USE_BYTES:
            run.note("dead-on-arrival: too many files mention the added names, the rest were not checked")
            return
        indexes = {}
        for name in files:
            if run.budget.over():
                break
            indexes[name] = run.names_of(name)
        if run.budget.over():
            run.note("time limit: dead-on-arrival did not read the rest of the files that mention added names")
            return
        if any(index is None for index in indexes.values()):
            run.note("dead-on-arrival: a file that mentions an added name cannot be read, so those names were not "
                     "checked")
            continue
        for path, name, first, _ in chunk:
            if not any(name in index for other, index in indexes.items() if other != path):
                run.add(path, first, "dead-on-arrival",
                        f"`{name}` is added and no tracked Python file uses it (by AST name use; strings and "
                        "other languages are not read)")


def pass_through(function):
    """Return the callee's text when a function's whole body is one call passing its own parameters unchanged."""
    body = function.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    if len(body) != 1 or function.decorator_list or not isinstance(body[0], (ast.Return, ast.Expr)):
        return None
    value = body[0].value
    if isinstance(function, ast.AsyncFunctionDef) and isinstance(value, ast.Await):
        value = value.value
    args = function.args
    if not isinstance(value, ast.Call) or args.defaults or any(item is not None for item in args.kw_defaults):
        return None
    positional = [arg.arg for arg in args.posonlyargs + args.args]
    shapes = [positional]
    root = value.func
    while isinstance(root, ast.Attribute):
        root = root.value
    receiver = isinstance(root, ast.Name) and positional[:1] == [root.id] or (
        isinstance(root, ast.Call) and dotted(root) == "super")
    if positional[:1] in (["self"], ["cls"]) and receiver:
        shapes.append(positional[1:])
    wanted_keywords = [(arg.arg, arg.arg) for arg in args.kwonlyargs] + ([(None, args.kwarg.arg)] if args.kwarg else [])
    given_keywords = [(k.arg, k.value.id) for k in value.keywords if isinstance(k.value, ast.Name)]
    if len(given_keywords) != len(value.keywords) or given_keywords != wanted_keywords:
        return None
    given = [a.id if isinstance(a, ast.Name) else (f"*{a.value.id}" if isinstance(a, ast.Starred)
                                                    and isinstance(a.value, ast.Name) else None) for a in value.args]
    for names in shapes:
        if given == names + ([f"*{args.vararg.arg}"] if args.vararg else []):
            return ast.unparse(value.func)
    return None


def pass_through_wrappers(run):
    """Detector 3: a function that only calls another function with its own parameters, in order."""
    for path, change in run.sources(False):
        head = run.parsed("head", path)
        if head is None:
            continue
        for name, function in functions(head).items():
            if not change.touches(*span(function)) or function.name == "main" or function.name.startswith("__"):
                continue
            callee = pass_through(function)
            if callee:
                run.add(path, function.lineno, "pass-through-wrapper",
                        f"`{name}` only returns `{callee}(...)` with its own parameters unchanged")


def exception_name(node):
    """Return the name of an exception expression, "" for none."""
    if node is None:
        return ""
    return dotted(node) or plain(node)


def condition_tokens(node):
    """Return the names and constants an expression mentions: what a guard's condition is about."""
    found = set()
    for part in ast.walk(node) if node is not None else ():
        if isinstance(part, ast.Name):
            found.add(part.id)
        elif isinstance(part, ast.Constant):
            found.add(repr(part.value))
        elif isinstance(part, ast.Attribute):
            found.add(part.attr)
    return frozenset(found)


def messages_of(node):
    """Return the longer string constants in an expression: the text a raised error tells a person."""
    return frozenset(part.value for part in (ast.walk(node) if node is not None else ())
                     if isinstance(part, ast.Constant) and isinstance(part.value, str) and len(part.value) >= 12)


class Guard:
    """One guard in a function: what it does (the exception, or what it returns), what it is about, what it says."""

    def __init__(self, node, action, tokens, where, said=frozenset(), conjuncts=None):
        """Keep the node's lines, its action, the tokens of its condition, the function holding it and its message."""
        self.first, self.last = node.lineno, node.end_lineno or node.lineno
        self.action, self.tokens, self.where, self.said = action, tokens, where, said
        self.conjuncts = conjuncts


def conjuncts_of(test):
    """Return the dumps of the parts a condition requires together: an `and` splits, anything else is one part."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        return frozenset(ast.dump(part) for part in test.values)
    return frozenset({ast.dump(test)})


def guard_of(node, conditions, where):
    """Return a Guard for a statement that raises, asserts, catches, or is an if that raises or returns; else None.

    A bare raise or assert is about the conditions of the ifs around it; an if-guard is about its own condition.
    """
    if isinstance(node, ast.Raise):
        return Guard(node, ("raise", exception_name(node.exc)), conditions, where, messages_of(node.exc))
    if isinstance(node, ast.Assert):
        return Guard(node, ("assert", ""), conditions | condition_tokens(node.test), where, messages_of(node.msg),
                     conjuncts_of(node.test))
    if isinstance(node, ast.ExceptHandler):
        names = frozenset(exception_name(k) for k in (node.type.elts if isinstance(node.type, ast.Tuple)
                                                       else [node.type])) or frozenset({""})
        return Guard(node, ("except", ""), names if node.type is not None else frozenset({"<all>"}), where)
    if isinstance(node, ast.If) and not node.orelse and len(node.body) == 1:
        inner = node.body[0]
        if isinstance(inner, ast.Raise):
            return Guard(node, ("raise", exception_name(inner.exc)), condition_tokens(node.test), where,
                         messages_of(inner.exc), conjuncts_of(node.test))
        if isinstance(inner, ast.Return):
            value = {"=>" + token for token in condition_tokens(inner.value)}
            return Guard(node, ("return", ""), condition_tokens(node.test) | value, where, frozenset(),
                         conjuncts_of(node.test))
    return None


def guards(tree):
    """Return {function: [Guard]} for a tree: each guard knows the conditions that enclose it, variables expanded."""
    owner, assigned, found = owner_map(tree), collections.defaultdict(dict), collections.defaultdict(list)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            assigned[owner_of(owner, node.lineno)][node.targets[0].id] = condition_tokens(node.value)
    stack, inner = [(tree, frozenset())], set()
    while stack:
        node, conditions = stack.pop()
        where = owner_of(owner, getattr(node, "lineno", 0))
        expand = assigned.get(where, {})
        guard = guard_of(node, conditions, where) if id(node) not in inner else None
        if guard is not None:
            guard.tokens = frozenset(guard.tokens | {t for name in guard.tokens for t in expand.get(name, ())})
            found[where].append(guard)
            if isinstance(node, ast.If):
                inner.add(id(node.body[0]))
        enclosing = conditions
        if isinstance(node, ast.If):
            enclosing = conditions | condition_tokens(node.test)
        for child in ast.iter_child_nodes(node):
            stack.append((child, enclosing))
    return found


class TooMuch(Exception):
    """The matching of guards in one function would take longer than the time box or the work limit."""


def narrowed(old, new):
    """Say whether a condition now also needs something more: the old `and` parts are all there, plus others."""
    return old.conjuncts is not None and new.conjuncts is not None and new.conjuncts > old.conjuncts


def like(old, new, wider):
    """Say whether a guard still does what an old one did: the same action about the same things.

    `wider` allows what a rewording does to a condition: more names (widened, or moved to a variable), or most of
    them kept. It does not allow an `and` part to be added: that guards less (`and DEBUG`, `and False`).
    """
    if old.action != new.action:
        return False
    if old.tokens == new.tokens:
        return True
    if not wider or narrowed(old, new):
        return False
    both = len(old.tokens & new.tokens)
    return new.tokens >= old.tokens or (both > 0 and 2 * both >= len(old.tokens | new.tokens))


class Pool:
    """Guards of the new function (or of the functions this change added), indexed to find a match without a scan."""

    def __init__(self, guards, budget):
        """Index by action and condition, and by action and each token."""
        self.budget, self.work, self.alive = budget, 0, set(range(len(guards)))
        self.guards, self.exact = guards, collections.defaultdict(list)
        self.by_action, self.by_token = collections.defaultdict(list), collections.defaultdict(list)
        for number, guard in enumerate(guards):
            self.exact[(guard.action, guard.tokens)].append(number)
            self.by_action[guard.action].append(number)
            for token in guard.tokens:
                self.by_token[(guard.action, token)].append(number)

    def tick(self, count=1):
        """Count work, and stop when the time box is over or one function asks for too much."""
        self.work += count
        if self.work > MAX_MATCH_WORK or (self.work % 256 < count and self.budget.over()):
            raise TooMuch

    def take_exact(self, guard):
        """Remove and return a live guard with the same action and condition, or None."""
        found = self.exact.get((guard.action, guard.tokens), [])
        while found:
            self.tick()
            number = found.pop()
            if number in self.alive:
                self.alive.discard(number)
                return self.guards[number]
        return None

    def find_like(self, guard, consume):
        """Return a live guard that is the same action with a reworded or widened condition, or None."""
        if guard.tokens:
            seen = collections.Counter()
            for token in guard.tokens:
                for number in self.by_token.get((guard.action, token), ()):
                    self.tick()
                    if number in self.alive:
                        seen[number] += 1
            candidates = [number for number, count in seen.items() if 2 * count >= len(guard.tokens)]
        else:
            candidates = [number for number in self.by_action.get(guard.action, ()) if number in self.alive]
            self.tick(len(candidates))
        for number in sorted(candidates):
            self.tick()
            if like(guard, self.guards[number], True):
                if consume:
                    self.alive.discard(number)
                return self.guards[number]
        return None


def unmatched(old, new, removed, fresh, budget):
    """Return the guards of `old` that are gone from `new`, where the removed lines touch the guard.

    Guards are matched one to one: first the same action about the same things, then the same action with a reworded
    or widened condition. A guard that moved into a function this change added (and that the file calls) counts as
    still there; one that was added to another existing function does not. Raises TooMuch when the work is too large.
    """
    here = Pool(list(new.get(old[0].where, ())) if old else [], budget)
    spare = Pool([guard for place in fresh for guard in new.get(place, ())], budget)
    pending = []
    for guard in old:
        if here.take_exact(guard) is None and spare.take_exact(guard) is None:
            pending.append(guard)
    result = []
    for guard in pending:
        if here.find_like(guard, guard.action[0] != "except") is not None:
            continue  # one merged handler can stand for several
        found = spare.find_like(guard, True)
        if found is None and guard.said:
            for number in sorted(spare.alive):
                spare.tick()
                other = spare.guards[number]
                if other.action == guard.action and guard.said & other.said and not narrowed(guard, other):
                    spare.alive.discard(number)
                    found = other
                    break
        if found is not None:
            continue
        if any(guard.first <= line <= guard.last for line in removed):
            result.append(guard)
    return result


def called_functions(tree, names):
    """Return the new functions a guard may have moved to: those another file can reach, and the nested ones called.

    A function defined inside a function can only be reached from the file, so it counts only when the file uses it.
    """
    functions_here = functions(tree)
    used = {name for name in names if name.rsplit(".", 1)[0] not in functions_here}
    wanted = {name.rsplit(".", 1)[-1]: name for name in names if name not in used}
    for name, line in used_names(tree):
        if name in wanted:
            own = functions_here.get(wanted[name])
            first, last = span(own) if own is not None else (0, -1)
            if not first <= line <= last:
                used.add(wanted[name])
    return used


def removed_guards(run):
    """Detector 4: a deleted raise, assert, except or if-raise/return with no equivalent left in its function."""
    gone_with_function = []
    for path, change in run.sources(False):
        if change.created or not change.removed:
            continue
        base, head = run.parsed("base", path), run.parsed("head", path)
        if base is None or head is None:
            continue
        old, new = guards(base), guards(head)
        before, now = set(functions(base)), set(functions(head))
        fresh = sorted(called_functions(head, now - before))
        removed = [number for number, _ in change.removed]
        for place, group in old.items():
            if place and place not in now:
                gone_with_function += [(path, place, g) for g in group if any(g.first <= n <= g.last for n in removed)]
                continue
            if run.budget.over():
                run.note("time limit: removed-guard did not read the rest of the guards")
                return
            try:
                lost = unmatched(group, new, removed, fresh, run.budget)
            except TooMuch:
                run.note(f"removed-guard: `{place or 'the module level'}` in {loop_md.shown(path)} has too many "
                         "guards to match inside the limits: not checked")
                continue
            for guard in lost:
                kind, target = guard.action
                target = f" {target}" if target and kind != "return" else ""
                run.add(path, guard.first, "removed-guard",
                        f"a `{kind}{target}` guard was deleted or weakened at line {guard.first} of the base file; "
                        f"no equivalent is left in {'`' + place + '`' if place else 'the module'} (or in a function "
                        "this change added and the file calls)")
    for path, place, guard in gone_with_function[:20]:
        run.note(f"removed-guard: the `{guard.action[0]}` guard at line {guard.first} of {loop_md.shown(path)} was in "
                 f"`{place}`, which is gone from the file (deleted or renamed): not compared")
    if len(gone_with_function) > 20:
        run.note(f"removed-guard: {len(gone_with_function) - 20} more guards were in functions that are gone: not "
                 "compared")


def normal_body(function):
    """Return a function's body as a dump with its positional parameters renamed in order and the docstring dropped."""
    names = {arg.arg: f"_p{number}" for number, arg in enumerate(function.args.posonlyargs + function.args.args)}
    body = function.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    text = "|".join(ast.dump(statement) for statement in body)
    return re.sub(r"Name\(id='([^']*)'", lambda found: f"Name(id='{names.get(found.group(1), found.group(1))}'", text)


def copyable(function):
    """Say whether a function is short enough to compare as a copy."""
    first, last = span(function)
    return last - first < MAX_COPY_LINES


def comparisons(statement):
    """Yield (node, left, right) for each equality assertion inside one statement."""
    for node in ast.walk(statement):
        if isinstance(node, ast.Assert) and isinstance(node.test, ast.Compare) and len(node.test.ops) == 1 \
                and isinstance(node.test.ops[0], ast.Eq):
            yield node, node.test.left, node.test.comparators[0]
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ASSERT_EQUAL \
                and len(node.args) >= 2:
            yield node, node.args[0], node.args[1]


def statement_lists(function):
    """Yield each list of statements in a function: its body and every nested block's."""
    for node in ast.walk(function):
        for field in ("body", "orelse", "finalbody"):
            block = getattr(node, field, None)
            if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                yield block


class Bodies:
    """The normalised bodies of the functions the diff changed outside the tests, built only when a test asks."""

    def __init__(self, run):
        """Index the changed functions by name; nothing is dumped yet."""
        self.run, self.found, self.done, self.helper = run, collections.defaultdict(list), {}, {}
        for path, change in run.sources(False):
            head = run.parsed("head", path)
            for function in functions(head).values() if head is not None else ():
                if change.touches(*span(function)):
                    self.found[function.name].append(function)

    def normal(self, function):
        """Return a function's normalised body, computed once."""
        if id(function) not in self.helper:
            self.helper[id(function)] = normal_body(function)
        return self.helper[id(function)]

    def get(self, name, default=()):
        """Return the set of normalised bodies of the changed functions with this name."""
        if name not in self.done:
            self.done[name] = frozenset(self.normal(f) for f in self.found.get(name, ()) if copyable(f))
        return self.done[name] or default


def recomputes(function, helpers, bodies):
    """Yield (line, text) for each assertion in a test function whose expected value is recomputed.

    A name counts as the expected value only when it was assigned from a call in the statements right before the
    assertion, with nothing run in between: a value read before a change and compared after it is a snapshot.
    """
    for block in statement_lists(function):
        recent = {}
        for statement in block:
            if bodies.run.budget.over():
                return
            yield from recomputed_in(statement, recent, helpers, bodies)
            single = isinstance(statement, ast.Assign) and len(statement.targets) == 1 \
                and isinstance(statement.targets[0], ast.Name) and isinstance(statement.value, ast.Call)
            if single:
                recent[statement.targets[0].id] = statement.value
            elif not isinstance(statement, ast.Assert):
                recent.clear()


def recomputed_in(statement, recent, helpers, bodies):
    """Yield (line, text) for each recomputing assertion in one statement that holds no block of its own."""
    if any(isinstance(getattr(statement, field, None), list) for field in ("body", "orelse", "finalbody")):
        return
    for node, left, right in comparisons(statement):
        left = recent.get(left.id, left) if isinstance(left, ast.Name) else left
        right = recent.get(right.id, right) if isinstance(right, ast.Name) else right
        if not (isinstance(left, ast.Call) and isinstance(right, ast.Call)):
            continue
        if ast.dump(left) == ast.dump(right):
            yield node.lineno, f"compares `{ast.unparse(left)}` with the same call"
            continue
        for helper, other in ((left, right), (right, left)):
            copied = helpers.get(dotted(helper))
            if copied is not None and copyable(copied) and bodies.normal(copied) in bodies.get(dotted(other)) \
                    and [ast.dump(a) for a in helper.args] == [ast.dump(a) for a in other.args]:
                yield node.lineno, (f"compares `{ast.unparse(other)}` with `{ast.unparse(helper)}`, whose body in "
                                    f"this test file copies `{dotted(other)}`")
                break


def recomputed_expectations(run):
    """Detector 5: a test whose expected value comes from the same call, or from a copy of the code under test."""
    bodies = None
    for path, change in run.sources(True):
        head = run.parsed("head", path)
        if head is None:
            continue
        if bodies is None:
            bodies = Bodies(run)
        every = functions(head)
        helpers = {function.name: function for function in every.values()}
        for name, function in every.items():
            lowered = function.name.lower()
            if "." in name and name.rsplit(".", 1)[0] in every:
                continue  # a function inside a function is not a test of its own
            if not lowered.startswith("test") or any(word in lowered for word in STEADY_NAMES):
                continue
            if not change.touches(*span(function)) or any("given" in ast.dump(d) for d in function.decorator_list):
                continue
            for line, text in recomputes(function, helpers, bodies):
                run.add(path, line, "test-recomputes-expected", f"in `{function.name}`: {text}")


DETECTORS = (new_knobs, dead_on_arrival, pass_through_wrappers, removed_guards, recomputed_expectations)


def analyse(repo, base, head, clock=None):
    """Return (items, notes) for the changed Python files between two commits; items are sorted and unique."""
    run = Run(repo, resolve(repo, base), resolve(repo, head), clock)
    for name, commit in (("base", run.base), ("head", run.head)):
        if commit is None:
            return [], [f"nothing: the {name} revision names no commit in the repository"]
    run.budget.start(0)
    raw = ask(repo, "diff-tree", "-r", "-z", "--raw", "--no-renames", "--end-of-options", run.base, run.head, "--",
              "*.py")
    if raw is None or raw.returncode != 0:
        return [], ["nothing: git could not list the changed files"]
    parts = raw.stdout.split("\0")
    paths = [parts[n + 1] for n, entry in enumerate(parts[:-1]) if entry.startswith(":")]
    if len(paths) > MAX_CHANGED_FILES:
        return [], [f"nothing: not checked, {len(paths)} changed Python files is over the limit of {MAX_CHANGED_FILES}"]
    sizes = sum(((run.tree(side) or {}).get(path) or (0, 0, 0, 0))[3] for path in paths for side in ("base", "head"))
    if sizes > MAX_CHANGED_BYTES:
        return [], [("nothing: not checked, the changed Python files hold "
                     f"{sizes} bytes, over the limit of {MAX_CHANGED_BYTES}")]
    if run.budget.over():
        return [], ["nothing: time limit before the diff was read"]
    stat = ask(repo, "diff", "--shortstat", "--no-renames", "--end-of-options", run.base, run.head, "--", "*.py")
    if stat is None or stat.returncode != 0:
        return [], ["nothing: git could not size the diff"]
    changed = sum(int(count) for count in re.findall(r"(\d+) (?:insertion|deletion)", stat.stdout))
    if changed > MAX_CHANGED_LINES:
        return [], [f"nothing: not checked, {changed} changed Python lines is over the limit of {MAX_CHANGED_LINES}"]
    run.budget.start(changed)
    done = ask(repo, "diff", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--end-of-options",
               run.base, run.head, "--", "*.py")
    if done is None or done.returncode != 0 or len(done.stdout) > MAX_DIFF_CHARS:
        return [], ["nothing: git could not give the diff (it failed, timed out or is over 16 MiB)"]
    run.changes = parse_diff(done.stdout, run.notes, run.budget)
    done = None
    names = ask(repo, "diff", "--name-only", "--no-renames", "-z", "--end-of-options", run.base, run.head)
    others = [n for n in names.stdout.split("\0") if n and not n.endswith(".py")] if names else []
    if others:
        run.note(f"{len(others)} changed file(s) that are not Python were not read")
    for detector in DETECTORS:
        if run.budget.over():
            run.note(f"time limit: {detector.__name__.replace('_', '-')} was not run")
            continue
        try:
            detector(run)
        except RecursionError:
            run.note(f"{detector.__name__.replace('_', '-')}: a file is nested too deeply to read")
    deleted = sum(1 for c in run.changes.values() if c.deleted)
    if deleted:
        run.note(f"{deleted} deleted Python file(s) were not read")
    return sorted(set(run.items)), run.notes


def render(base, head, items, notes):
    """Return the report text: a numbered list of hits, then what was not checked."""
    out = [f"# Diff evidence: {loop_md.shown(base)}..{loop_md.shown(head)}", "",
           "Tier B evidence: a reviewer answers each item with `fix` or `keep: <reason>`. This list decides nothing.",
           ""]
    if items:
        for number, (path, line, detector, text) in enumerate(items, 1):
            out.append(f"{number}. {loop_md.shown(path)}:{line} [{detector}, tier {TIER}] {text}")
    else:
        out.append("0 items listed by the shapes below.")
    out += ["", "## Not checked", ""]
    out += [f"- {line}" for line in (*NOT_CHECKED_ALWAYS, *(loop_md.shown(n) for n in notes))]
    return "\n".join(out) + "\n"


def write_report(text, target):
    """Write the report to a file (a folder gets yagni-evidence.md), or to stdout; never through a symlink."""
    if not target:
        sys.stdout.write(text)
        return
    if os.path.isdir(target):
        target = os.path.join(target, "yagni-evidence.md")
    try:
        if os.path.lexists(target) and not stat.S_ISREG(os.lstat(target).st_mode):
            raise OSError("not a regular file")
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(target, flags, 0o600), "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError as error:
        print(f"note: the report was not written to {target}: {error}", file=sys.stderr)
        sys.stdout.write(text)


def main(argv=None):
    """List the evidence between two commits; always exit 0."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", help="the commit the work started from")
    parser.add_argument("head", help="the commit the work ended at")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--out", help="write the report to this file, or to yagni-evidence.md in this folder")
    args = parser.parse_args(argv)
    try:
        items, notes = analyse(args.repo, args.base, args.head)
    except Exception as error:  # noqa: BLE001 - this script lists evidence; a bug in it must never read as a verdict
        items, notes = [], [f"nothing: unexpected {type(error).__name__}"]
    write_report(render(args.base, args.head, items, notes), args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
