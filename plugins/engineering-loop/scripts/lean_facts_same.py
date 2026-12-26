"""Whether an old test still expects what it did, however the change reaches it, and what stands in its place.

"removed", "emptied" and "skipped" are said only where nothing took the test's place, "weakened" only where what took
it surely asks less; anything else a new test or a new call may stand for is "changed", which a second reader judges.
"""
import collections
import re

import lean_facts_looser as looser
from lean_facts_looser import EXACT, LOOSE, said

STRONGER = {"expect toEqual": ("expect toStrictEqual", "expect toBe")}
CALLED = re.compile(r"func=(?:Name\(id=|Attribute\(value=.{0,400}?attr=)'(\w+)'")
ATTRIBUTE = re.compile(r"attr='(\w+)'")
CALLS = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
# calls every test makes: they say nothing of what it is about
COMMON = re.compile(r"^(?:assert\w*|expect\w*|to[A-Z]\w*|len|str|int|list|dict|set|tuple|repr|print|isinstance|range|"
                    r"open|join|format|get|raises|it|test|describe|Error|Errorf|Fatal|Fatalf|Equal|NoError|func|if|"
                    r"for|bytes|sorted|type|getattr|hasattr)$")
MOST = 1500  # checks of one test that are compared one with another
PAIRS = 200_000  # pairs of checks looked at for all "weakened" of one change: past it, "changed" stays, the reader's


def covers(old, new):
    """Say whether a new check asks all that an old one asked, whatever it is reached through."""
    if old == new:
        return True
    if looser.widened(old, new):
        return False
    how = old[0].rpartition(": ")[2]
    if old[0] == how and how in LOOSE and new[0] in EXACT and old[1] in new[1:] and new[1] != new[2]:
        return True  # the same subject, compared exactly
    against = new[0] == old[0] or (old[0] == "almost" and new[0] == "eq") or new[0] in STRONGER.get(old[0], ())
    if not against or (new[0] == "eq" and new[1] == new[2]):
        return False
    values, turned, named = said(old)
    fresh, other, names = said(new)
    return not values - fresh and turned == other and (names or not named)


def unmet(old, new):
    """Say whether some old check has no new one of its own that covers it."""
    left = collections.Counter(new)
    rest = []
    for check in old:
        if left[check] > 0:
            left[check] -= 1
        else:
            rest.append(check)
    if not rest:
        return False
    spare = [one for one, count in left.items() for _ in range(count)]
    if len(rest) * len(spare) > MOST * MOST:
        return True
    by_how = collections.defaultdict(list)
    for one in spare:
        by_how[one[0]].append(one)
    for check in rest:
        kinds = {check[0], "eq", *EXACT, *STRONGER.get(check[0], ())}
        found = next(((kind, at) for kind in kinds for at, one in enumerate(by_how.get(kind, ())[:MOST])
                      if covers(check, one)), None)
        if found is None:
            return True
        del by_how[found[0]][found[1]]
    return False


def called(test):
    """Return every name a test calls or reads that tells what it is about, as often as it does."""
    body = test.body if len(test.body) < 200_000 else test.body[:200_000]
    found = [*CALLED.findall(body), *ATTRIBUTE.findall(body)] if body.startswith("Module(") else CALLS.findall(body)
    return collections.Counter(name for name in found if not COMMON.match(name))


def calls(test):
    """Return the names a test calls or reads that tell what it is about."""
    return set(called(test))


def verdict(old, new):
    """Return how the new text of a test asks less than the old one did, or ""."""
    if new.skips - old.skips:  # a condition written another way on a test that had one is the reader's
        return "changed" if old.skips else "skipped"
    if old.checks and not new.checks:
        return "changed" if calls(new) - calls(old) else "emptied"  # a new call may hold the checks
    if not old.checks:  # it only runs the code: a body that no longer does anything is empty
        return "emptied" if old.body != new.body and len(new.body) < len(old.body) / 3 else ""
    return "changed" if unmet(old.checks, new.checks) else ""


def added(before, after):
    """Return {(path, chain): checks} of what each test checks since the change and did not before."""
    return {(path, chain): list((collections.Counter(test.checks) - collections.Counter(
        old.checks if (old := before.get(path, {}).get(chain)) else ())).elements())
            for path, tests in after.items() for chain, test in tests.items() if not test.skips}


def compared(before, after):
    """Return [(path, chain, how)] of the old tests that ask less now; `before`, `after`: {path: {chain: Test}}."""
    fresh = [(chain, test) for path, tests in after.items() for chain, test in tests.items()
             if before.get(path, {}).get(chain) is None]
    named, bodies, holding, about = (collections.defaultdict(list) for _ in range(4))
    for chain, test in fresh:
        named[test.chain[-1]].append(test)
        bodies[test.body].append(test)
        for check in set(test.checks):
            holding[check].append(test)
        for name in calls(test) if test.checks and not test.skips else ():
            about[name].append(test)
    since, pairs = added(before, after), 0
    total = sum(map(len, since.values()))
    found = []
    for path, tests in before.items():
        for chain, old in tests.items():
            new = after.get(path, {}).get(chain)
            stands = [new] if new is not None else named.get(old.chain[-1], [])[:1]
            if new is not None:
                how = verdict(old, new)
            else:  # moved, renamed, or gone
                same_name = named.get(old.chain[-1], [])
                alike = [*same_name[:20], *bodies.get(old.body, [])[:20]]
                alike += [test for check in old.checks[:5] for test in holding.get(check, [])[:20]]
                if any(not verdict(old, test) for test in alike):
                    continue
                how = verdict(old, same_name[0]) if same_name else "removed"
            if how == "removed" and any(name in about for name in calls(old)):
                how = "changed"  # a new test is about the same: it may stand in its place
                stands = list({id(test): test for name in calls(old) for test in about.get(name, [])[:20]}.values())
            elif how in ("emptied", "skipped") and any(not unmet(old.checks, one.checks) for _, one in fresh[:200]
                                                        if old.checks and not one.skips):
                how = "changed"
            checks = [check for test in stands if not test.skips - old.skips for check in test.checks]
            pairs += len(old.checks) * (len(checks) + total) if how == "changed" and checks else 0
            if how == "changed" and checks and pairs <= PAIRS:
                others = [check for at, more in since.items() if at != (path, chain) for check in more]
                more = bool(sum(map(called, stands), collections.Counter()) - called(old))
                how = "weakened" if looser.weaker(old.checks, checks, others, covers, more) else how
            if how:
                found.append((path, chain, how))
    return found
