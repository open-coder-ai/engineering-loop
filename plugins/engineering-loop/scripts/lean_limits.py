"""What the person said the run must not do: the `Limits:` line of points.md, the request's own words, and the end.

The words are a short list of plain English forms; a limit said in other words or another language is read by the lead
alone.
"""
import re
import shlex

NAMES = ("no commit", "no push", "no pull request")  # each includes the ones after it
START = r"(?:^|[.!?;:,(]\s*|\b(?:and|but|also|please|so|then)\s+)(?:please\s+)?(?:just\s+)?"
NOT = r"(?:do not|don't|dont|never|no need to)\s+"
REQUEST = r"(?:(?:a|an|any|the)\s+)?(?:pull[ -]request|merge request|pr)s?\b"
# the form ends its clause, after at most these words: `do not push the item` is about the product
END = (r"(?:\s+(?:anything|it|this|that|them|any of it|any changes?|the changes?|my changes?|your changes?|yet|"
       r"please|for now|for this(?: one)?|this time|just yet|either|to (?:origin|github|the remote)))*"
       r"(?=\s*(?:$|[.,;:!?)]|(?:or|and|nor|but|i|we|because|so)\b))")
FORMS = {
    "no commit": (START + NOT + r"(?:git\s+)?commit\b", r"\bwithout\s+(?:committing\b|(?:a\s+)?commits?\b)",
                  START + r"no\s+(?:git\s+)?commits?\b",
                  r"\bleave\s+(?:it|them|this|the changes|the files|everything)\s+uncommitted\b"),
    "no push": (START + NOT + r"(?:git\s+)?push\b", r"\bwithout\s+pushing\b", START + r"no\s+(?:git\s+)?push(?:es)?\b"),
    "no pull request": (START + NOT + r"(?:open|create|make|raise|send|submit)\s+" + REQUEST,
                        START + r"(?:open|create|make|raise|send|submit)\s+no\s+" + REQUEST,
                        r"\bwithout\s+(?:opening|creating|making|raising|sending|submitting)\s+" + REQUEST,
                        START + r"no\s+(?:pull[ -]request|merge request|pr)s?\b")}
def compiled(forms):
    """Return the pattern of these forms, or one that matches nothing."""
    return re.compile("(?:" + "|".join(forms) + ")" + END if forms else r"(?!)", re.IGNORECASE)


PATTERNS = {name: compiled(forms) for name, forms in FORMS.items()}
# a form that begins its clause speaks to the helper; `without committing` in the middle of one may mean the product
SURE = {name: compiled([form for form in forms if form.startswith(START)]) for name, forms in FORMS.items()}
LOOSE = {name: compiled([form for form in forms if not form.startswith(START)]) for name, forms in FORMS.items()}
# what opens a sentence, or stands before its colon, when it says how the program shall work: a flag, a mode, a case
RUN = (r"you|we|i|done|finished|ready|all|everything|anything|something|unsure|in doubt|not sure|it(?:'s| is)|tests?\b|"
       r"(?:the |any |a )?(?:tests?|work|changes?|build|run|checks?|code|suite|lint)\b")
PRODUCT = re.compile(r"(?i)^\W*(?:with|under|in)\b[^,]*(?:--\w|\b(?:mode|flag|option|switch)\b)[^,]*,|"
                     r"^\W*(?:with|under|in)\s*,|"
                     rf"^\W*(?:if|when|whenever|unless|while)\s+(?!{RUN})[^,]*,|"
                     r"^[^:]*(?:--\w|\b(?:mode|flag|option|switch|command)\b)[^:]*:")
ALLOWS = re.compile(r"(?i)^\W*(?:(?:ok(?:ay)?|actually|and|so|but)[,:]?\s+)*"
                    r"(?:(?:you (?:may|can)|go ahead and|please|now)\s+)+(?:now\s+)?"
                    r"(commit|push|open (?:a |the )?(?:pull[ -]request|pr))"
                    r"(?:\s+(?:it|them|this|that|the changes?))?"
                    r"(?:\s+(?:now|after all|too|as well|please))*\s*[.!]?\s*$")
LIFTS = {"commit": NAMES[:1], "push": NAMES[:2]}  # anything else is the pull request: all three
QUOTED = re.compile(r"""`[^`]*`|"[^"]*"|“[^”]*”|(?<!\w)'[^']*'(?!\w)""")
GENERIC = frozenset(("yet", "anyth", "origin", "github", "remot", "chang", "time", "one", "myself", "my", "check",
                     "first", "review", "see", "them", "it", "now", "just"))


# a sentence of only these words, a "no" among them, and the limit's own noun says that limit and nothing else
NOUNS = {"no commit": r"commit(?:s|ting)?", "no push": r"push(?:es|ing)?",
         "no pull request": r"pull[ -]requests?|merge requests?|prs?"}
DENIES = re.compile(r"\b(?:no|not|don't|dont|never|without|skip)\b")
AROUND = frozenset((
    "no not don't dont never without skip please i we you do does want need to open create make raise send submit a an "
    "any the for this one time yet now just anything it them changes also thanks").split())


def says_only(sentence, limits):
    """Say whether a sentence says exactly one of these limits, in words that ask for nothing else."""
    text = sentence.lower().replace("’", "'")
    nouns = [NOUNS[name] for name in limits if re.search(rf"\b(?:{NOUNS[name]})\b", text)]
    if not nouns or not DENIES.search(text):
        return False
    rest = re.sub(rf"\b(?:{'|'.join(nouns)})\b", " ", text)
    return all(word in AROUND for word in re.findall(r"[a-z']+", rest))


def expand(names):
    """Return the limits with what each includes, in their own order."""
    first = min((NAMES.index(name) for name in names), default=len(NAMES))
    return list(NAMES[first:])


def plain(request):
    """Return the request's paragraphs without code, quoted words and headings."""
    import lean_points  # here: lean_points imports this module
    return [QUOTED.sub(" ", block.replace("’", "'")) for block in lean_points.blocks(request)]


def said(request):
    """Return the limits the request's own words name."""
    texts = plain(request)
    return expand([name for name, form in PATTERNS.items() if any(form.search(text) for text in texts)])


def sentences(request):
    """Return the request's sentences, without code, quoted words and headings."""
    import lean_points  # here: lean_points imports this module
    return [part.strip() for block in plain(request) for part in re.split(lean_points.SPLIT, block) if part.strip()]


def of_the_product(sentence, form):
    """Say whether every place a form is found at stands after words on how the program shall work."""
    opening = PRODUCT.search(sentence)
    return bool(opening) and all(found.start() >= opening.end() - 1 for found in form.finditer(sentence))


def standing(request, first, written):
    """Return (the limits, sentences the program could not be sure of, sentences that lifted one).

    A limit the request plainly says stands, whatever the `Limits:` line says; `written` adds the lead's own reading.
    Only words the person added after the first request, plainly allowing it, lift one.
    """
    given, held, lifted, loose = len(sentences(first)), set(), [], []
    for at, sentence in enumerate(sentences(request)):
        plainly = [name for name in NAMES if SURE[name].search(sentence)]
        doubted = [name for name in plainly if of_the_product(sentence, SURE[name])]
        named = [name for name in NAMES if name in plainly and name not in doubted or says_only(sentence, [name])]
        if named:
            held.update(expand(named))
        elif at >= given and (found := ALLOWS.match(sentence)):
            gone = set(LIFTS.get(found[1].lower(), NAMES)) & held
            held -= gone
            lifted += [sentence] if gone else []
        elif maybe := [name for name in NAMES if name in doubted or LOOSE[name].search(sentence)]:
            loose.append((sentence, maybe))
    limits = expand([*held, *written])
    return limits, [(sentence, names) for sentence, names in loose if not set(names) <= set(limits)], lifted


def stand(ctx, held):
    """Put into the points what stands of the limits, whatever the lead wrote."""
    import lean_record
    wishes = lean_record.get(ctx.spec, "wishes")
    first = wishes[0]["request"] if wishes else held["request"]
    held["limits"], unsure, held["lifted"] = standing(held["request"], first, held["limits"])
    held["unheld"] = [sentence for sentence, _ in unsure]
    held["ask"] = expand([name for _, names in unsure for name in names])


def only_a_limit(sentence):
    """Say whether a sentence asks for nothing but a limit: no point of the request, and nothing to test."""
    import lean_points
    rest = sentence.replace("’", "'")
    found = 0
    for form in PATTERNS.values():
        rest, count = form.subn(" ", rest)
        found += count
    return bool(found) and not lean_points.content(rest) - lean_points.FILLED - GENERIC


def parse(value):
    """Return the limits of the `Limits:` line, or None when it is not `none` or a list of them."""
    named = [" ".join(part.strip(" `[].").lower().split()) for part in value.split(",")]
    named = [name for name in named if name]
    if named == ["none"]:
        return []
    return expand(named) if named and not set(named) - set(NAMES) else None


def of(spec):
    """Return the limits recorded for the run."""
    import lean_record
    return (lean_record.get(spec, "points") or {}).get("limits") or []


def stop(spec):
    """Return where the run stops: the first step it must not take, or ''."""
    return next(iter(of(spec)), "")


def where(ctx, facts, title):
    """Return the last words' line for a run that stopped at a limit: what was left out, and how to go on by hand."""
    limit = stop(ctx.spec)
    if not limit:
        return ""
    files = " ".join(shlex.quote(name) for name in (facts.get("files") or {}).get("changed") or [])
    push = f"`git push -u origin {ctx.branch}`"
    pull = f"`gh pr create --head {ctx.branch} --fill`"
    if limit == "no commit":
        commit = f"`git add -- {files} && git commit -s -m '{title}' -- {files}`"
        return (f"Not committed, as you asked: the files are in your folder, on branch {ctx.branch}. To go on "
                f"yourself: {commit}, then {push} and {pull}.")
    if limit == "no push":
        return (f"Not pushed, as you asked: the work is committed on {ctx.branch}. To go on yourself: {push}, then "
                f"{pull}.")
    return f"No pull request, as you asked: the work is pushed on {ctx.branch}. To open one yourself: {pull}."
