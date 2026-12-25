"""The paths a small Python script of a command line writes, when the whole script can be read.

The older reading takes every string of the code as a path it may write (gate_trust.written_words), so a "/" given to
split, or a made-up "../x" in the text of a test, counted as a write to a folder above the plugin. Here a script is read
with Python's own parser against a closed list of what it may do: build text, and read or write files whose paths are
plain strings. Anything else (another call or import, a path built at run time, a name given twice) is not read, and
the older reading stands."""
import ast
import re

LIMIT = 100_000
MODULES = ("json", "re", "os", "os.path", "sys", "textwrap", "pathlib", "glob")
CALLS = ("open", "Path", "print", "len", "range", "enumerate", "sorted", "reversed", "str", "int", "list", "dict",
         "set", "tuple", "min", "max", "sum", "zip", "isinstance", "repr", "any", "all", "SystemExit")
# all a script may take from a listed module; the module itself is never a value
PARTS = {"os": ("walk", "listdir", "getcwd", "environ", "path"), "glob": ("glob", "iglob"),
         "os.path": ("join", "basename", "dirname", "split", "exists", "isfile", "isdir", "expanduser"),
         "json": ("load", "loads", "dump", "dumps"), "textwrap": ("dedent",), "pathlib": (),
         "re": ("sub", "search", "match", "findall", "finditer", "split", "escape", "compile"),
         "sys": ("stdout", "stderr", "stdin", "argv", "exit")}
# methods of text, lists, dicts, open files, matches and the listed modules: none writes anywhere but an opened file
METHODS = frozenset((
    "replace", "split", "rsplit", "splitlines", "join", "strip", "rstrip", "lstrip", "startswith", "endswith", "format",
    "upper", "lower", "find", "index", "count", "partition", "rpartition", "append", "extend", "insert", "items",
    "keys", "values", "get", "isdigit", "encode", "decode", "read", "write", "writelines", "readlines", "readline",
    "sub",
    "search", "match", "findall", "finditer", "group", "escape", "compile", "loads", "dumps", "load", "dump", "dedent",
    "basename", "dirname", "expanduser", "exists", "isfile", "isdir", "exit", "sort", "add", "update",
    "setdefault", "pop", "close", "flush", "seek", "tell"))
PATH_METHODS = ("read_text", "write_text", "read_bytes", "write_bytes", "exists", "is_file")
SYS_NAMES = ("stdout", "stderr", "stdin", "argv")
COMMAND = (
    re.compile(r"""^\s*(?:cd\s+[\w./-]+\s*&&\s*)?python3?\s+(?:-\s+)?<<\s*(['"])(?P<end>\w+)\1(?P<after>[^\n]*)\n"""
               r"""(?P<code>.*?)\n\2(?:\n(?P<tail>.*)|\s*)$""", re.DOTALL),
    re.compile(r"""^\s*(?:cd\s+[\w./-]+\s*&&\s*)?python3?\s+-c\s+'(?P<code>[^']*)'\s*$"""),
    re.compile(r"""^\s*(?:cd\s+[\w./-]+\s*&&\s*)?python3?\s+-c\s+"(?P<code>[^"$`\\]*)"\s*$"""),
)

# what may stand beside a heredoc script: a git command that only shows, perhaps cut short; it runs no written file
SHOWS = re.compile(r"git (?:diff|status|log)(?: (?:--stat|--short|--oneline|--name-only|-\d{1,4}))*"
                   r"(?: 2>&1)?(?: \| (?:head|tail) -\d{1,4})?")


def only_shows(after, tail):
    """Say whether the rest of the script's first line and the lines after its end are only SHOWS commands."""
    after = after.strip(" \t")
    if after and not after.startswith("&&"):
        return False
    parts = re.split(r"&&|;|\n", after[2:] + "\n" + tail)
    return all(not part.strip(" \t") or SHOWS.fullmatch(part.strip(" \t")) for part in parts)


# Python reads a script in the encoding a comment near its top names; only utf-8 is the text seen here
CODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)", re.MULTILINE)
# what binds a name by a text the walk below does not count as a binding, or defines something of its own
BINDS_UNSEEN = tuple(getattr(ast, name) for name in ("Match", "TypeAlias") if hasattr(ast, name))


class Unread(Exception):
    """The script does something this reading does not hold."""


def written_paths(command):
    """Return the paths a command's Python script may write, else None when the line or the script is not read."""
    found = next((match for match in (form.match(command) for form in COMMAND) if match), None)
    if found is None or len(command) > LIMIT:
        return None
    delimiter = found.groupdict().get("end")
    if delimiter and not only_shows(found.group("after"), found.group("tail") or ""):
        return None
    if delimiter and delimiter in found.group("code").split("\n"):  # the shell ends the script there, not here
        return None
    top = "\n".join(found.group("code").split("\n")[:2])
    if any(name.lower().replace("_", "-") != "utf-8" for name in CODING.findall(top)):
        return None
    try:
        return Script(ast.parse(found.group("code"))).paths()
    except (Unread, SyntaxError, ValueError, RecursionError):
        return None


def text_of(node):
    """Return a plain string constant's text, else None."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def opens_to_write(call):
    """Say whether an open() call may write; a mode that is not a plain string may."""
    mode = call.args[1] if len(call.args) > 1 else next((k.value for k in call.keywords if k.arg == "mode"), None)
    return mode is not None and (text_of(mode) is None or bool(set(text_of(mode)) & set("wax+")))


class Script:
    """One parsed script: its names, and each node held against the closed list."""

    def __init__(self, tree):
        """Note each name the script binds, and the parent of each node."""
        self.tree, self.stored, self.values, self.modules, self.parents = tree, {}, {}, set(), {}
        for node in ast.walk(tree):
            if isinstance(node, BINDS_UNSEEN) or isinstance(node, ast.ExceptHandler) and node.name:
                raise Unread
            for child in ast.iter_child_nodes(node):
                self.parents[child] = node
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                self.stored[node.id] = self.stored.get(node.id, 0) + 1
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                self.values[node.targets[0].id] = node.value
            if isinstance(node, ast.Import):
                if any(one.asname or one.name not in MODULES for one in node.names):
                    raise Unread
                self.modules.update(one.name.partition(".")[0] for one in node.names)
            if isinstance(node, ast.ImportFrom):
                if node.module != "pathlib" or [(one.name, one.asname) for one in node.names] != [("Path", None)]:
                    raise Unread
        if set(self.stored) & (set(CALLS) | self.modules):
            raise Unread

    def plain(self, node):
        """Return the path a node names: a string, or a name given one string once."""
        if isinstance(node, ast.Name) and self.stored.get(node.id) == 1:
            node = self.values.get(node.id)
        found = text_of(node)
        if found is None or "\0" in found:
            raise Unread
        return found

    def is_path(self, node):
        """Say whether a node is Path(one plain path)."""
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Path" \
            and len(node.args) == 1 and not node.keywords

    def path_name(self, name):
        """Say whether a name holds a Path, given once."""
        return self.stored.get(name) == 1 and self.is_path(self.values.get(name))

    def paths(self):
        """Return every path the script may write; raise Unread for anything not on the list."""
        written = []
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda, ast.Global,
                                 ast.Nonlocal, ast.Starred, ast.Await, ast.Yield, ast.YieldFrom, ast.Delete)):
                raise Unread
            if isinstance(node, ast.keyword) and node.arg in (None, "opener"):
                raise Unread
            if isinstance(node, ast.Name):
                self.name(node)
            elif isinstance(node, ast.Attribute):
                self.attribute(node)
            elif isinstance(node, ast.Call):
                written += self.call(node)
        return list(dict.fromkeys(written))

    def name(self, node):
        """Hold one use of a name: bound here, a module, or a listed function where it is called."""
        parent = self.parents.get(node)
        if node.id.startswith("__"):
            raise Unread
        if not isinstance(node.ctx, ast.Load):
            return
        if node.id in self.modules:
            if not (isinstance(parent, ast.Attribute) and parent.value is node):
                raise Unread
            return
        if node.id == "Path" and isinstance(parent, ast.Attribute) and parent.attr == "home":
            self.home_as_text(parent)
        elif node.id in CALLS:
            if not (isinstance(parent, ast.Call) and parent.func is node):
                raise Unread
        elif self.path_name(node.id):
            if not (isinstance(parent, ast.Attribute) and parent.attr in PATH_METHODS):
                raise Unread
        elif node.id not in self.stored:
            raise Unread

    def home_as_text(self, node):
        """Hold Path.home() to where it only becomes text: an argument of print or str."""
        call = self.parents.get(node)
        outer = self.parents.get(call)
        if not (isinstance(call, ast.Call) and call.func is node and isinstance(outer, ast.Call) and call in outer.args
                and isinstance(outer.func, ast.Name) and outer.func.id in ("print", "str")):
            raise Unread

    def module_of(self, node):
        """Return the listed module a node names (os.path included), else None."""
        if isinstance(node, ast.Name):
            return node.id if node.id in self.modules else None
        inner = isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name)
        return "os.path" if inner and node.value.id == "os" and "os" in self.modules else None

    def part(self, module, node, parent, called):
        """Hold one part of a module to PARTS: called, or one of the few that are read as they are."""
        if node.attr not in PARTS[module]:
            raise Unread
        if module == "os" and node.attr in ("path", "environ"):
            if not (isinstance(parent, ast.Attribute) and (node.attr == "path" or parent.attr == "get")):
                raise Unread
        elif not (called or module == "sys" and node.attr in SYS_NAMES):
            raise Unread

    def attribute(self, node):
        """Hold one attribute: a listed method that is called, or a stream or argument list of sys."""
        parent, owner = self.parents.get(node), node.value
        called = isinstance(parent, ast.Call) and parent.func is node
        module = self.module_of(owner)
        if module:
            self.part(module, node, parent, called)
            return
        if isinstance(owner, ast.Name) and owner.id == "Path" and node.attr == "home":
            return  # held by name()
        path = self.is_path(owner) or isinstance(owner, ast.Name) and self.path_name(owner.id)
        if not called or node.attr not in (PATH_METHODS if path else METHODS):
            raise Unread

    def call(self, node):
        """Return the paths one call writes; hold that it is a listed call."""
        if isinstance(node.func, ast.Name):
            if node.func.id not in CALLS:
                raise Unread
            if node.func.id == "Path":
                held = self.parents.get(node)
                assigned = isinstance(held, ast.Assign) and len(held.targets) == 1 and isinstance(
                    held.targets[0], ast.Name) and self.path_name(held.targets[0].id)
                if not (assigned or isinstance(held, ast.Attribute) and held.attr in PATH_METHODS):
                    raise Unread
                self.plain(node.args[0]) if len(node.args) == 1 else None
                return []
            if node.func.id != "open":
                return []
            target = node.args[0] if node.args else None
            path = self.plain(target)
            return [path] if opens_to_write(node) else []
        if not isinstance(node.func, ast.Attribute):
            raise Unread
        if node.func.attr in ("write_text", "write_bytes"):
            owner = node.func.value
            owner = self.values.get(owner.id) if isinstance(owner, ast.Name) else owner
            if not self.is_path(owner):
                raise Unread
            return [self.plain(owner.args[0])]
        return []
