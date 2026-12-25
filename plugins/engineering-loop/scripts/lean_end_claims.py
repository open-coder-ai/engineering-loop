"""refused(): where a text says more than a lean run's facts do. Best effort, on English text only."""
import re

from lean_end_facts import new_red, old_state, open_points, timed_out

# what is read away before judging: code, quotes and names are not the writer's claim
FENCE = re.compile(r"(?ms)^\s*(```|~~~).*?(^\s*\1[^\n]*$|\Z)")
AWAY = re.compile(r"(?s)<!--.*?-->|`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”|«[^»\n]*»|(?<![\w])'[^'\n]*'(?![\w])")
QUOTE_LINE = re.compile(r"(?m)^\s*(?:>|\||[-*+] \[ \]).*$")  # quoted, a table row, or a box nobody ticked
NAME = re.compile(r"(?<!\S)\S*(?:[A-Za-z]_|_[A-Za-z]|[A-Za-z][/\\]|[/\\][A-Za-z])\S*"
                  r"|(?<![\w-])-*\w[\w-]*\.[a-z]{1,4}\b")
SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+|\s+[—–]\s+")

NUMBER = r"(?:\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
THINGS = r"(?:points?|items?|requirements?|demands?|asks?|changes|parts|tasks|of (?:them|it|these))"
FINISHED = (r"(?:done|complete[d]?|implemented|met|finished|covered|addressed|delivered|working|shown|fixed"
            r"|in place|in(?=\s*(?:[.!,;:)]|$|and\b)))")
BE = r"(?:(?:are|is|have been|has been|were|was|now|fully|also|got) )*"
# "everything works from the keyboard" is about one thing; the bare claim ends there
WHOLE = (r"(?=(?: (?:now|fine|well|correctly|perfectly|properly|end[- ]to[- ]end|as (?:expected|requested|intended)))*"
         r"\s*(?:$|[.!,;:)]))")
# "all done opens the last one" names a state: a verb after it that is not about the work itself
ENDS = r"(?! (?:opens|shows|means|is|are|state|status|button|flag|screen|page|message|label)\b)"
ALL = [re.compile(found, re.IGNORECASE) for found in (
    rf"\ball(?: of)?(?: the| your)?(?: {NUMBER})?(?: (?:requested )?{THINGS})? {BE}{FINISHED}\b{ENDS}",
    rf"\bevery (?:single )?(?:point|item|requirement|demand|ask|sentence|part) {BE}{FINISHED}\b",
    rf"\beverything(?: (?:you )?(?:asked(?: for)?|requested|wanted))? {BE}(?:works?\b{WHOLE}|{FINISHED})",
    r"(?:^\W*|\b(?:it|this|everything|sub task|the (?:feature|task|request|change|work))(?: is| has been)?"
    r"(?: now)? )(?:fully|completely) (?:implemented|complete[d]?|working|done|functional)\b",
    r"\bI(?:'ve| have)?(?: now)? (?:implemented|completed|finished|done|added|delivered) (?:everything|it all"
    r"|all(?: of)?(?: it| them| the| your| requested)?(?: requested)?(?: \w+)?|the (?:request|task|feature)\b)",
    r"\ball (?:the )?requirements (?:are )?(?:met|satisfied)\b",
    r"\b(?:works|working) (?:as (?:expected|requested|intended) )?in all cases\b")]
WEAK = [re.compile(found, re.IGNORECASE) for found in (
    r"^\W*(?:(?:task|work|status)\s*:\s*)?(?:done|complete[d]?|finished|implemented)\W*$",
    r"\b(?:the |this )(?:task|work|feature|change|request|implementation|job) (?:is|has been)(?: now)? "
    r"(?:done|complete[d]?|implemented|finished)\b")]
TESTS = [re.compile(found, re.IGNORECASE) for found in (
    r"(?:^\W*|\b(?:all(?: the| of the| \d+)?|the|unit|existing|old|full|whole|and|local|ci) )"
    r"(?:tests|test suite|specs)(?: all)?(?: (?:are|is|now|still|all|have|has))* (?:pass(?:es|ed|ing)?|green)\b",
    r"\bpass(?:es|ed)? all(?: of)?(?: the)? (?:\w+ )?tests\b",
    r"\beverything (?:passe[sd]|is green|is passing)\b",
    r"\b(?:no|zero|0) (?:test )?failures\b",
    r"\ball (?:the )?(?:checks|ci) (?:are |is )?(?:pass(?:es|ed|ing)?|green)\b")]
OLD = [re.compile(found, re.IGNORECASE) for found in (
    r"\b(?:old|existing|previous) tests(?: (?:all|still|are|now))* (?:pass(?:es|ed|ing)?|green)\b",
    r"\bnothing(?: else)? (?:broke|is broken|was broken)\b",
    r"\bno (?:regressions?|breakage)\b",
    r"\bno (?:existing |old )?tests? (?:broke|failed|were broken)\b",
    r"\b(?:did not|didn't) break (?:anything|any tests?)\b")]
MERGE = [re.compile(r"\b(?:ready|safe|good) (?:to|for) (?:be )?(?:merge[d]?|ship(?:ped)?|release)\b", re.IGNORECASE)]
SECRETS = [re.compile(r"\b(?:no|without(?: any)?) secrets?\b", re.IGNORECASE)]
COUNT = re.compile(rf"\b(\d+) ?(?:/|of|out of) ?(?:the )?(\d+)(?: {THINGS})? {BE}(?:{FINISHED})", re.IGNORECASE)
PROVEN = re.compile(r"\b(?:shown|proven|tested|covered)\b", re.IGNORECASE)
IDS = re.compile(rf"\b((?:P\d+(?:\s*(?:,|and\b|&|\+)\s*)*)+)\s*(?::|—|-)?\s*(?:(?:is|are|both|all|now|fully) )*"
                 rf"(?:{FINISHED})", re.IGNORECASE)
NOT_NEW = re.compile(r"(?:\bnew|\badded|\bthese|\bthose|\bmy|\btargeted|\baffected|\brelevant|\brelated"
                     rf"|(?<!all )(?<!all the )\b{NUMBER}(?: new)?)\s+$", re.IGNORECASE)

BEFORE = re.compile(r"\b(?:not|no|never|nor|neither|cannot|if|when|once|until|unless|whether|should|will|would|must"
                    r"|may|might|need(?:s|ed)?|want(?:s|ed)?|expect(?:s|ed)?|hope[sd]?|goal|so that|make sure"
                    r"|check(?:ed|ing)? (?:that|if)|before|nothing|where|reports?)\b|n't\b"
                    r"|\bto(?: \w+){0,2} $", re.IGNORECASE)
AFTER = re.compile(r"^\W*(?:\w+ )?(?:if|once|when|unless|until|except|first)\b", re.IGNORECASE)
LATER = re.compile(r"\b(?:after|once)\b", re.IGNORECASE)
EXCEPT = re.compile(r"\b(?:except|apart from|other than|aside from|besides|save for|with the exception)\b",
                    re.IGNORECASE)
BUT = re.compile(r"\b(?:but|however|although|though)\b(.*)", re.IGNORECASE)
ADMITS = re.compile(r"\bnot\b|n't\b|\bfail|\bbroke|\bmissing|\bopen\b|\bremain|\bleft\b|\bstill\b|\bwithout\b"
                    r"|\bskipped|\bunable|\bcannot\b|\btodo\b|\bpending\b|\bexcept|\d+ ?(?:of|out of) ?\d+",
                    re.IGNORECASE)


def plain(text, own):
    """Return the writer's own sentences: no code, quotes, file names or lines the program itself would write."""
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line.strip() not in own]
    text = QUOTE_LINE.sub(" ", FENCE.sub(" ", "\n".join(lines)))
    text = NAME.sub("X", AWAY.sub(" X ", text))
    text = re.sub(r"[*_#|]+|^[ \t]*[-+] (?:\[[ xX]\] )?", " ", text, flags=re.MULTILINE)
    return [part.strip() for part in SENTENCE.split(text) if part.strip() and not part.strip().endswith("?")]


def excused(sentence, found):
    """Say whether the words around a claim take it back."""
    if BEFORE.search(sentence[:found.start()]) or AFTER.search(sentence[found.end():]):
        return True
    rest = BUT.search(sentence[found.end():])
    return bool(EXCEPT.search(sentence) or rest and ADMITS.search(rest[1]))


def claim(sentences, patterns, skip=None):
    """Return the first claim of these patterns that nothing takes back, as written, or ''."""
    for sentence in sentences:
        for pattern in patterns:
            for found in pattern.finditer(sentence):
                if not excused(sentence, found) and not (skip and skip.search(sentence[:found.start()])):
                    return found.group(0).strip(" .!")
    return ""


def counted(sentences, facts):
    """Return a count of done points that is higher than the facts give, or ''."""
    points = facts.get("points") or []
    for sentence in sentences:
        for found in COUNT.finditer(sentence):
            done = "shown" if PROVEN.search(sentence) else "not-shown"
            held = sum(point["state"] in ("shown", done) for point in points)
            if int(found[2]) == len(points) and int(found[1]) > held and not excused(sentence, found):
                return found.group(0)
    return ""


def named(sentences, still):
    """Return a point said to be done that is not, or ''."""
    for sentence in sentences:
        for clause in re.split(r",? but |;", sentence):
            for found in IDS.finditer(clause):
                wrong = [ident for ident in re.findall(r"(?i)P\d+", found[1]) if ident.upper() in still]
                if wrong and not excused(clause, found):
                    return found.group(0)
    return ""


def refused(text, facts, own=()):
    """Return why the text says more than the facts, one line each; [] when it does not. `own` are program lines."""
    sentences = plain(text, {line.strip() for line in own})
    points = facts.get("points") or []
    still = {point["id"].upper(): point["state"] for point in points if point["state"] != "shown"}
    old = facts.get("old_tests") or {}
    broken, secrets = list(old.get("broken") or []), facts.get("secrets") or []
    old_bad = bool(broken) or old_state(facts) != "pass"
    red = new_red(facts)
    lacked = bool(facts.get("lacks"))
    tests_bad = old_bad or bool(red) or bool(old.get("red_before")) or lacked or timed_out(facts) is not None
    lint_bad = (facts.get("lint") or {}).get("state") == "fail"
    why = []

    def say(words, reason):
        if words and reason:
            line = f'"{words}", but {reason}'
            if line not in why:
                why.append(line)

    worst = ("a secret is in the change" if secrets else "old tests are broken" if broken else
             "an old test was changed and nobody asked for that" if facts.get("unasked") else
             "a test is red on the change" if red else open_points(facts) if still else "")
    if worst:
        say(claim(sentences, ALL), worst)
        if not any(ADMITS.search(sentence) for sentence in sentences):
            say(claim(sentences, WEAK), worst)
    say(counted(sentences, facts), open_points(facts) or "")
    say(named(sentences, still), open_points(facts) or "")
    if tests_bad:
        reason = ("old tests are broken" if broken else "a test is red on the change" if red
                  else "not every test run ended" if timed_out(facts) is not None
                  else "tests were " + ("red in a clean copy" if old.get("missing") else "failing before this change")
                  if old.get("red_before") and not old_bad
                  else "some tests couldn't be run on a clean copy" if lacked and not old_bad
                  else "the old tests were not seen to pass")
        say(claim(sentences, TESTS, NOT_NEW), reason)
    elif lint_bad:
        say(claim(sentences, TESTS[-1:]), "the lint check fails")
    if old_bad:
        say(claim(sentences, OLD), "old tests are broken" if broken else "the old tests were not seen to pass")
    elif old.get("changed"):
        say(claim(sentences, OLD[:1]), "existing tests were changed to fit")
    if secrets or broken or red or "not-done" in still.values():
        say(claim([part for part in sentences if not LATER.search(part)], MERGE), worst)
    if secrets:
        say(claim(sentences, SECRETS), "a secret is in the change")
    return why
