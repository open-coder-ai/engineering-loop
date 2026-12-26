"""The tests a test file holds, read as data: what each one checks, and what keeps it from running."""
import ast
import copy
import re

import lean_facts_tests_lines as lines
from lean_facts_tests_lines import Test

# a check is (how, subject, expected); "eq" holds its two sides in one order

SKIPS = re.compile(r"(?i)\b(?:skip\w*|xfail|expectedFailure)\b")
CHECK_CALL = re.compile(r"(?i)^_?(?:assert|expect|verify|check|should|fail)")
BROAD = {"", "Exception", "BaseException", "AssertionError"}


# unittest's comparisons that a plain assert writes as one expression
COMPARED = {"assertFalse": ast.Not, "assertIsNone": ast.Is, "assertNotEqual": ast.NotEq, "assertNotIn": ast.NotIn,
            "assertIsNot": ast.IsNot, "assertGreater": ast.Gt, "assertGreaterEqual": ast.GtE, "assertLess": ast.Lt,
            "assertLessEqual": ast.LtE}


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
    if (op := COMPARED.get(name)) and len(args) > (0 if name in ("assertFalse", "assertIsNone") else 1):
        if name == "assertFalse":
            return _expression(ast.UnaryOp(ast.Not(), args[0]), env)
        right = ast.Constant(None) if name == "assertIsNone" else args[1]
        return _expression(ast.Compare(args[0], [op()], [right]), env)
    if name == "assertRaises" and len(args) > 1:
        return ("raises", _said(args[0], env), _said(ast.Call(args[1], args[2:], node.keywords), env))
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
        if len(self.checks) == 1000:  # no honest test: values are no longer written out, so it stays quick
            self.env = {}

    def one(self, node, under, depth):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and len(self.checks) < 1000:
            target = node.targets[0]
            value = _Put(self.env).visit(copy.deepcopy(node.value))
            if isinstance(target, ast.Name) and _small(value):
                self.env[target.id] = value
        elif isinstance(node, ast.Assert):
            self.add(_expression(node.test, self.env), under)
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            return self.call(node.value, under, depth)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                call = item.context_expr
                if isinstance(item.optional_vars, ast.Name):  # `with client.get() as rv`: rv is that call
                    value = _Put(self.env).visit(copy.deepcopy(call))
                    if _small(value):
                        self.env[item.optional_vars.id] = value
                if isinstance(call, ast.Call) and re.search(r"(?i)raises|warns|logs", _name_of(call.func)):
                    inside = ";".join(_said(one.value, self.env) for one in node.body if isinstance(one, ast.Expr))
                    self.add((_name_of(call.func).replace("assert", "").lower(),
                              ",".join(_said(one, self.env) for one in (*call.args, *(
                                  k.value for k in call.keywords if k.arg != "msg"))), inside), under)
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


def _small(node):
    """Say whether a value is short enough to be written out wherever its name is read."""
    for number, _ in enumerate(ast.walk(node)):
        if number > 80:
            return False
    return True


def _constants(body):
    """Return the names a module or a class body sets to a written value."""
    return {node.targets[0].id: node.value for node in body
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
            and _small(node.value)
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
                        table = lists.get(_name_of(mark.args[1]), mark.args[1])  # a table kept under a name
                        walk.checks += _cases(table, env)
                text = ast.dump(ast.Module(node.body, []))
                found["::".join([*chain, node.name])] = Test(
                    (*chain, node.name), walk.checks, skips | _marks(node) | walk.skips, text)

    lists = {node.targets[0].id: node.value for node in top if isinstance(node, ast.Assign)
             and isinstance(node.targets[0], ast.Name) and isinstance(node.value, (ast.List, ast.Tuple))}
    visit(top, [], outer, {}, {})
    return found


def tests_of(path, source):
    """Return {chain: Test} of a test file's text; None when this language or this text cannot be read."""
    if path.endswith(".py"):
        return _python(source)
    return lines.tests_of(path, source) if path.endswith(lines.KNOWN) else None


def names_of(path, source):
    """Return {chain: Test} by the names alone; None for a language not read."""
    return lines.names_of(path, source) if path.endswith((".py", *lines.KNOWN)) else None
