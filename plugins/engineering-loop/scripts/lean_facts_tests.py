"""The tests a test file holds, read as data: what each one checks, and what keeps it from running."""
import ast
import collections
import copy
import re

# a check is (how, subject, expected); "eq" holds its two sides in one order
Test = collections.namedtuple("Test", "chain checks skips body")
SKIPS = re.compile(r"(?i)\b(?:skip\w*|xfail|expectedFailure)\b")
CHECK_CALL = re.compile(r"(?i)^_?(?:assert|expect|verify|check|should|fail)")
BROAD = {"", "Exception", "BaseException", "AssertionError"}
SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
KNOWN = (".py", ".go", ".rs", ".java", ".kt", ".rb", ".php", ".cs", *SCRIPT)


class _Put(ast.NodeTransformer):
    """Write a local name's value where the name is read, so a renamed or extracted value stays the same check."""

    def __init__(self, env):
        self.env = env

    def visit_Name(self, node):
        found = self.env.get(node.id) if isinstance(node.ctx, ast.Load) else None
        return copy.deepcopy(found) if found is not None else node


def _said(node, env):
    """Return an expression as text, its local names replaced."""
    text = ast.dump(_Put(env).visit(copy.deepcopy(node)))
    return text if len(text) < 4000 else ast.dump(node)


def _equal(one, two, env):
    return ("eq", *sorted([_said(one, env), _said(two, env)]))


def _expression(node, env):
    """Return the check an asserted expression makes."""
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, op, right = node.left, node.ops[0], node.comparators[0]
        if isinstance(op, (ast.Eq, ast.Is)):
            return _equal(left, right, env)
        if isinstance(op, ast.In):
            return ("in", _said(right, env), _said(left, env))
        if isinstance(op, ast.IsNot) and isinstance(right, ast.Constant) and right.value is None:
            return ("notnone", _said(left, env), "")
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "isinstance" and len(node.args) == 2:
        return ("isa", _said(node.args[0], env), _said(node.args[1], env))
    return ("true", _said(node, env), "")


def _call(node, name, env):
    """Return the check an assertion call makes; a message is no part of it."""
    args = node.args
    if name in ("assertEqual", "assertEquals", "assertIs", "assertListEqual", "assertDictEqual", "assertSetEqual",
                "assertTupleEqual", "assertSequenceEqual", "assertMultiLineEqual") and len(args) > 1:
        return _equal(args[0], args[1], env)
    if name == "assertTrue" and args:
        return _expression(args[0], env)
    if name == "assertIn" and len(args) > 1:
        return ("in", _said(args[1], env), _said(args[0], env))
    if name == "assertIsNotNone" and args:
        return ("notnone", _said(args[0], env), "")
    if name == "assertIsInstance" and len(args) > 1:
        return ("isa", _said(args[0], env), _said(args[1], env))
    if name == "assertAlmostEqual" and len(args) > 1:
        return ("almost", *sorted([_said(args[0], env), _said(args[1], env)]))
    said = ",".join([_said(one, env) for one in args] + [f"{k.arg}={_said(k.value, env)}" for k in node.keywords
                                                          if k.arg != "msg"])
    return (name, _said(node.func, env), said)


def _name_of(node):
    return getattr(node, "attr", None) or getattr(node, "id", "")


def _cases(node, env):
    """Return a check for each item of a written list, so that taking one out is seen and adding one is not."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [("case", _said(one, env), "") for one in node.elts]
    if isinstance(node, ast.Dict):
        return [("case", _said(k, env), _said(v, env)) for k, v in zip(node.keys, node.values) if k is not None]
    return [("over", _said(node, env), "")]


class _Body:
    """Walk one test's statements in order and gather its checks and skips."""

    def __init__(self, env, helpers):
        self.env, self.helpers, self.checks, self.skips = dict(env), helpers, [], set()

    def walk(self, statements, under="", depth=0):
        """Gather from the statements; return False once nothing after them runs."""
        for node in statements:
            if not self.one(node, under, depth):
                return False
        return True

    def add(self, check, under):
        self.checks.append((under + check[0], *check[1:]))

    def one(self, node, under, depth):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            value = _Put(self.env).visit(copy.deepcopy(node.value))
            if isinstance(target, ast.Name) and len(ast.dump(value)) < 4000:
                self.env[target.id] = value
        elif isinstance(node, ast.Assert):
            self.add(_expression(node.test, self.env), under)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            return self.call(node.value, under, depth)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                call = item.context_expr
                if isinstance(call, ast.Call) and re.search(r"(?i)raises|warns|logs", _name_of(call.func)):
                    inside = ";".join(_said(one.value, self.env) for one in node.body if isinstance(one, ast.Expr))
                    self.add((_name_of(call.func).replace("assert", "").lower(),
                              ",".join(_said(one, self.env) for one in call.args), inside), under)
            return self.walk(node.body, under, depth)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            before = len(self.checks)
            self.walk(node.body, under, depth)
            if len(self.checks) > before:
                for case in _cases(_Put(self.env).visit(copy.deepcopy(node.iter)), {}):
                    self.add(case, under)
        elif isinstance(node, ast.If):
            held = _said(node.test, self.env)
            self.walk(node.body, f"{under}if {held}: ", depth)
            self.walk(node.orelse, f"{under}unless {held}: ", depth)
        elif isinstance(node, ast.Try):
            swallowed = any(_name_of(h.type) in BROAD and not any(isinstance(x, ast.Raise) for x in ast.walk(h))
                            for h in node.handlers)
            self.walk(node.body, under + ("swallowed: " if swallowed else ""), depth)
            self.walk(node.orelse, under, depth)
            self.walk(node.finalbody, under, depth)
        elif isinstance(node, ast.Raise):
            if "SkipTest" in ast.dump(node):
                self.skips.add(under + "skip")
            return bool(under)
        elif isinstance(node, ast.Return):
            return bool(under)
        return True

    def call(self, node, under, depth):
        name = _name_of(node.func)
        if name in ("skip", "skipTest", "xfail"):
            self.skips.add(under + name)
            return bool(under)
        helper = self.helpers.get(name)
        if helper is not None and depth < 2:
            params = [a.arg for a in helper.args.args if a.arg not in ("self", "cls")]
            env = {key: _Put(self.env).visit(copy.deepcopy(value)) for key, value in zip(params, node.args)}
            inner = _Body(env, self.helpers)
            inner.walk(helper.body, under, depth + 1)
            if inner.checks:
                self.checks += inner.checks
                return True
        if CHECK_CALL.search(name):
            self.add(_call(node, name, self.env), under)
        return True


def _marks(node):
    """Return the skip markers on a def or a class."""
    return {ast.dump(mark) for mark in node.decorator_list if SKIPS.search(ast.dump(mark))}


def _constants(body):
    """Return the names a module or a class body sets to a written value."""
    return {node.targets[0].id: node.value for node in body
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and not any(isinstance(x, (ast.Name, ast.Call, ast.Attribute)) for x in ast.walk(node.value))}


def _python(source):
    try:
        top = ast.parse(source).body
    except (SyntaxError, ValueError, RecursionError):
        return None
    found = {}
    outer = {ast.dump(node) for node in top
             if isinstance(node, (ast.Assign, ast.Expr, ast.Raise, ast.If)) and "__name__" not in ast.dump(node)
             and re.search(r"(?i)SkipTest|pytestmark.*skip|'skip'|__test__", ast.dump(node))}

    def visit(body, chain, skips, env, helpers):
        env = {**env, **_constants(body)}
        helpers = {**helpers, **{n.name: n for n in body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                                 and not n.name.startswith("test")}}
        for node in body:
            if isinstance(node, ast.ClassDef):
                off = {"__test__"} if "__test__" in ast.dump(ast.Module(node.body[:3], [])) else set()
                visit(node.body, [*chain, node.name], skips | _marks(node) | off, env, helpers)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                walk = _Body(env, helpers)
                walk.walk(node.body)
                for mark in node.decorator_list:
                    if isinstance(mark, ast.Call) and _name_of(mark.func) == "parametrize" and len(mark.args) > 1:
                        walk.checks += _cases(mark.args[1], env)
                text = ast.dump(ast.Module(node.body, []))
                found["::".join([*chain, node.name])] = Test(
                    (*chain, node.name), walk.checks, skips | _marks(node) | walk.skips, text)

    visit(top, [], outer, {}, {})
    return found


STRING = r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)"""
COMMENTS = re.compile(rf"({STRING})|//[^\n]*|/\*.*?\*/", re.S)
STARTS = {
    "script": r"""^[ \t]*(?P<mark>[xf])?(?:it|test)(?P<mods>(?:\.\w+)*)\s*(?:\([^()]*\)\s*)?\(\s*(?P<q>['"`])"""
              r"""(?P<name>(?:\\.|(?!(?P=q)).)*)(?P=q)""",
    ".go": r"^func\s+(?P<name>(?:Test|Fuzz|Example)\w*)\s*\(",
    ".rs": r"#\[(?:\w+::)*(?:test|rstest)\b[^\]]*\](?P<mods>[^{;]*?)\bfn\s+(?P<name>\w+)",
    ".java": r"@(?:Test|ParameterizedTest|RepeatedTest)\b(?P<mods>[^{;]*?)\b(?P<name>\w+)\s*\(",
    ".rb": r"""^[ \t]*(?P<mark>x)?(?:(?:it|specify)\s+(?P<q>['"])(?P<name>.*?)(?P=q)|def\s+(?P<def>test_\w+))""",
    ".php": r"function\s+(?P<name>test\w+)\s*\(",
    ".cs": r"\[(?:Fact|Test|Theory|TestMethod)\b(?P<mods>[^{;]*?)\b(?P<name>\w+)\s*\(",
}
STARTS[".kt"] = r"@(?:Test|ParameterizedTest)\b(?P<mods>[^{;=]*?)\bfun\s+(?P<name>`[^`]+`|\w+)\s*\("
ABOVE = re.compile(r"(?:(?:#\[ignore[^\]]*\]|@(?:Disabled|Ignore)\b[^\n]*|\[Ignore[^\]]*\])\s*)+$")
CHECK_LINE = re.compile(r"\b(?:assert\w*!?|expect\w*|should\w*|verify|XCTAssert\w*|panic)\b|\bAssert\.|\brequire\."
                        r"|\bt\.(?:Error|Fatal|Fail)\w*|\.should\b|\$this->assert")
LOCAL = re.compile(r"^(?:(?:const|let|var|val|final)\s+(?:mut\s+)?)?([A-Za-z_]\w*)\s*(?::=|=(?![=>]))\s*(.+)$")
CASE = re.compile(r"^[\[{(].*[\]})],?$")


def _block(source, start):
    """Return where the first block or call that opens at `start` closes."""
    depth, opened = 0, False
    for found in re.finditer(rf"{STRING}|[(){{}}]", source[start:]):
        char = found.group(0)
        if char in ("(", "{"):
            depth, opened = depth + 1, opened or char == "{"
        elif char in (")", "}"):
            depth -= 1
            if depth <= 0 and (opened or char == "}"):
                return start + found.end()
    return len(source)


def _statements(body):
    """Join lines until their round and square brackets close."""
    held, depth = "", 0
    for line in body.splitlines():
        line = line.strip()
        held = f"{held} {line}".strip() if held else line
        bare = re.sub(STRING, "", line)
        depth += sum(bare.count(c) for c in "([") - sum(bare.count(c) for c in ")]")
        if depth <= 0 and held:
            yield held.rstrip(";").strip()
            held, depth = "", 0
    if held:
        yield held


def _lines(body):
    """Return the checks of a test in a language read line by line."""
    env, checks, condition = {}, [], ""
    for line in _statements(body):
        line = re.sub(rf"({STRING})|\b([A-Za-z_]\w*)\b(?!\s*:)",
                      lambda m: m[1] or (env.get(m[2], m[2]) if m.string[m.start() - 1:m.start()] != "." else m[2]),
                      line) if not LOCAL.match(line) else line
        if local := LOCAL.match(line):
            if len(local[2]) < 300:
                env[local[1]] = local[2]
            if not CHECK_LINE.search(local[2]):
                continue
        if re.match(r"(?:\}\s*else\s+)?if\b", line):
            condition = line
        if CHECK_LINE.search(line):
            said = re.sub(r"(\bt\.(?:Error|Fatal)\w*)\(.*\)", r"\1", line)
            if said.startswith("t."):
                said = f"{condition} {said}"
            checks.append(_line_check(said))
        elif CASE.match(line):
            checks.append(("case", line.rstrip(","), ""))
    return checks


def _line_check(line):
    found = re.match(r"(?:await\s+)?expect\((?P<subject>.*)\)\.(?P<matcher>(?:not\.)?\w+)\((?P<value>.*)\)$", line)
    if found:
        return ("expect " + found["matcher"], found["subject"], found["value"])
    return ("line", " ".join(line.split()), "")


def _other(path, source):
    suffix = "script" if path.endswith(SCRIPT) else path[path.rfind("."):]
    source = source if suffix == ".rb" else COMMENTS.sub(lambda m: m[1] or "", source)
    starts = list(re.finditer(STARTS[suffix], source, re.M))
    off = [(m.start(), _block(source, m.start())) for m in re.finditer(r"\b(?:describe\.skip|xdescribe)\s*\(", source)]
    only = suffix == "script" and re.search(r"\b(?:it|test|describe)\.only\s*\(|^\s*f(?:it|describe)\(", source, re.M)
    found = {}
    for number, start in enumerate(starts):
        groups = start.groupdict()
        name = groups.get("name") or groups.get("def")
        if suffix in (".rb", ".php"):
            end = starts[number + 1].start() if number + 1 < len(starts) else len(source)
        else:
            end = _block(source, start.start() if suffix == "script" else start.end() - 1)
        body = source[start.end():end]
        above = ABOVE.search(source[:start.start()])
        skips = {above[0].strip()} if above else set()
        mods = f"{groups.get('mods') or ''}"
        skips |= {word for word in re.findall(r"skip|todo|skipIf|Disabled|Ignore\b|ignore\b", mods)}
        skips |= {"x"} if groups.get("mark") == "x" else set()
        skips |= {"describe.skip" for begin, stop in off if begin < start.start() < stop}
        skips |= {"only elsewhere"} if only and ".only" not in mods and groups.get("mark") != "f" else set()
        skips |= set(re.findall(r"\bt\.Skip\w*|\bthis\.skip\(|\bmarkTestSkipped|^\s*(?:skip|pending)\b", body, re.M))
        inner = body[body.find("{") + 1:body.rfind("}")] if "{" in body and suffix != ".rb" else body
        if suffix == "script" and "=>" in body and not body[body.find("=>") + 2:].lstrip().startswith("{"):
            inner = body[body.find("=>") + 2:].rstrip(") ;\n")
        key = name if name not in found else f"{name}#{number}"
        found[key] = Test((key,), _lines(inner), skips, " ".join(inner.split()))
    return found


def tests_of(path, source):
    """Return {chain: Test} of a test file's text; None when this language or this text cannot be read."""
    if path.endswith(".py"):
        return _python(source)
    return _other(path, source) if path.endswith(KNOWN) else None
