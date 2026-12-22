"""Gate: the words bash brace expansion makes of a word, read in one pass however many braces it holds."""
import bisect
import re

LIMIT = 1000  # words made of one word
PATH_LIMIT = 4096  # no longer word is a path to bash: every one up to this length is made
MADE_LIMIT = 200_000  # characters of the longer words made of one word
WALK_LIMIT = 300_000  # in a longer word, the places passed over in all: thousands of pairs cannot hold the gate
MARK = re.compile(r"[{},]|\.\.(?!\})")  # bash counts a .. as a comma, unless a } follows it
SEQUENCE = re.compile(r"(-?\d+)\.\.(-?\d+)(?:\.\.(-?\d+))?|([A-Za-z])\.\.([A-Za-z])(?:\.\.(-?\d+))?")


class Sequence:
    """The alternatives of a bash {a..b[..step]} of numbers or letters, at most LIMIT, each made when it is read."""

    def __init__(self, found, resume):
        numbers = found.group(1) is not None
        first, last = (int(found.group(1)), int(found.group(2))) if numbers else (ord(found.group(4)),
                                                                                 ord(found.group(5)))
        step = abs(int(found.group(3) or found.group(6) or 1)) or 1
        values = range(first, last + 1, step) if first <= last else range(first, last - 1, -step)
        ends = (found.group(1), found.group(2))
        padded = numbers and any(re.match(r"-?0\d", end) for end in ends)  # {001..003} is 001 002 003, as in bash
        self.width = max(len(end) for end in ends) if padded else 0
        self.values, self.numbers, self.resume = values[:LIMIT], numbers, resume

    def __len__(self):
        return len(self.values)

    def __getitem__(self, index):
        value = self.values[index]
        return f"{value:0{self.width}d}" if self.numbers else chr(value), self.resume


def sequence(inner):
    """Return the words a bash {a..b[..step]} sequence of numbers or letters makes, else None."""
    found = SEQUENCE.fullmatch(inner)
    values = Sequence(found, 0) if found else []
    return [values[index][0] for index in range(len(values))] if found else None


class Word:
    """A word's braces and commas, each question about them answered from one reading."""

    def __init__(self, word):
        self.word = word
        self.marks = [(found.start(), found[0]) for found in MARK.finditer(word)]
        count, stack, self.pairs = len(self.marks), [], {}
        for index, (_, mark) in enumerate(self.marks):
            if mark == "{":
                stack.append(index)
            elif mark == "}" and stack:
                self.pairs[stack.pop()] = index
        self.comma, brace = [None] * (count + 1), [None] * (count + 1)  # the next of each at the same level
        self.commas = [where for where, mark in self.marks if mark == ","]
        self.nested = False  # a pair whose only commas are nested, which bash alone takes apart
        self.closes = {}  # bash's own pairing: the first } at the level after a comma or .., earlier ones text
        for index in range(count - 1, -1, -1):
            mark = self.marks[index][1]
            self.comma[index] = index if mark in (",", "..") else self.comma[self.after(index)]
            brace[index] = index if mark == "}" else brace[self.after(index)]
            if mark == "{":
                first = self.comma[index + 1]
                end = None if first is None else brace[first + 1]
                if end is not None:
                    self.closes[index] = end

    def after(self, index):
        """Return the next mark at the same level: past a whole nested pair, or past everything after an open one."""
        return self.pairs.get(index, len(self.marks) - 1) + 1 if self.marks[index][1] == "{" else index + 1

    def reading(self, chosen):
        """Return {where a { stands: (where its } stands, the indexes of both)} of a pairing."""
        return {self.marks[start][0]: (self.marks[end][0], start, end) for start, end in chosen.items()
                if self.word[self.marks[start][0] - 1:self.marks[start][0]] != "$"}

    def group(self, start, end, bash):
        """Return (alternatives, the places that end one) of the pair at two marks, or None where it is ordinary text:
        each alternative is (text, where to go on). With no comma of its own and no sequence, a pair holding a comma
        deeper is to bash a list of one, its braces dropped."""
        at, close = self.marks[start][0], self.marks[end][0]
        commas, index = [], self.comma[start + 1]
        while index is not None and index < end:
            if self.marks[index][1] == ",":
                commas.append(self.marks[index][0])
            index = self.comma[index + 1]
        if commas:
            return [("", one + 1) for one in (at, *commas)], (*commas, close)
        found = SEQUENCE.fullmatch(self.word, at + 1, close)
        if found:
            return Sequence(found, close + 1), ()
        first = bisect.bisect_right(self.commas, at)
        if first == len(self.commas) or self.commas[first] >= close:
            return None
        self.nested = True
        return ([("", at + 1)], (close,)) if bash else None


def outside(word, opens):
    """Return how many characters of the word no pair holds: each result has them all."""
    held, upto = 0, 0
    for at in sorted(opens):
        close = opens[at][0]
        if close >= upto:
            held, upto = held + close + 1 - max(at, upto), close + 1
    return len(word) - held


def expand(read, opens, bash):
    """Return (the words one pairing makes, whether all of them), its groups read as the walk first meets them."""
    word, stops = read.word, sorted({*opens, *(where for where, mark in read.marks if mark in (",", "}"))})
    groups = {}
    found, picks, long, walked, whole = [], [], 0, 0, True
    never_short = outside(word, opens) > PATH_LIMIT
    for _ in range(LIMIT):
        out, sizes, inside, at, index = [], [], [], 0, 0  # inside: (where the taken alternative ends, where to go on)
        while index < len(stops):
            stop = stops[index]
            index += 1
            if inside and stop == inside[-1][0]:
                out.append(word[at:stop])
                at = inside.pop()[1]
                index = bisect.bisect_left(stops, at, index)
                continue
            pair = opens.get(stop)
            if not pair or inside and pair[0] >= inside[-1][0]:
                continue  # text: no pair, or one that runs past its alternative
            if stop not in groups:
                groups[stop] = read.group(*pair[1:], bash)
            if not groups[stop]:
                continue
            alternatives, ends = groups[stop]
            out.append(word[at:stop])
            if len(sizes) == len(picks):
                picks.append(0)
            pick = picks[len(sizes)]
            text, at = alternatives[pick]
            out.append(text)
            sizes.append(len(alternatives))
            if ends:
                inside.append((ends[pick], pair[0] + 1))
            index = bisect.bisect_left(stops, at, index)
        out.append(word[at:])
        length, walked = sum(map(len, out)), walked + len(out) + len(sizes)
        if length > PATH_LIMIT:
            long += length
        if length <= PATH_LIMIT or long <= MADE_LIMIT:
            found.append("".join(out))
        else:
            whole = False
        while picks and picks[-1] + 1 >= sizes[len(picks) - 1]:
            picks.pop()
        if not picks:
            break
        picks[-1] += 1
        if len(word) > PATH_LIMIT and walked > WALK_LIMIT or never_short and long > MADE_LIMIT:
            return found, False
    return found, whole


def braces(word):
    """Return the words bash brace expansion makes of a word (comma lists and sequences, nested), at most LIMIT.

    Two pairings are read: each { with the } that balances it, and bash's own, which may pass over a }. Where words
    too long to be a path are left out, the word as written comes with those made, so all it says is still read."""
    if "{" not in word:
        return [word]
    read = Word(word)
    found, whole = [], True
    for chosen, bash in ((read.pairs, False), (read.closes, True)):
        opens = read.reading(chosen)
        if bash and word.startswith("{}"):
            opens.pop(0, None)  # bash leaves a {} that begins a word as it is
        if opens and (not bash or read.nested or read.closes != read.pairs):
            made, all_made = expand(read, opens, bash)
            found, whole = found + made, whole and all_made
    found = list(dict.fromkeys(found)) if found else [word]
    return found if whole else [*found, word]
