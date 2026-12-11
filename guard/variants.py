"""Detection variants: extra renderings of a message scored in addition to the original.

Fixes two evasions classifiers miss: letters spaced out ("i g n o r e") and leetspeak
("1gn0re"). The original text is always first; a variant is only added when it differs.
"""
import re
import unicodedata

_SEP = r"[ .\-_*|/·]"
_ALNUM = r"[^\W_]"
_SPACED = re.compile(rf"(?<!{_ALNUM}){_ALNUM}(?:{_SEP}{_ALNUM}){{3,}}(?!{_ALNUM})")
_TOKEN = re.compile(r"\S+")
_EDGE = ".,;:!?()[]{}\"'«»<>"
_LEET = {"0": "o", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
_LEET_CHARS = set(_LEET) | {"1"}


def despace(text: str) -> str:
    """Join runs of >=4 single alphanumerics separated by one space/punctuation char."""
    def join(m: re.Match) -> str:
        run = m.group(0)
        if not any(c.isalpha() for c in run):  # numbers/IPs/phone digits stay as written
            return run
        return "".join(c for c in run if c.isalnum())
    return _SPACED.sub(join, text)


def deleet(text: str, one: str = "i") -> str:
    """Map digit/symbol substitutions, only inside tokens that mix letters and them."""
    table = {**_LEET, "1": one}

    def fix(m: re.Match) -> str:
        tok = m.group(0)
        core = tok.strip(_EDGE)
        if not core or not all(c.isalpha() or c in _LEET_CHARS for c in core):
            return tok
        leet = sum(c in _LEET_CHARS for c in core)
        letters = len(core) - leet
        if (leet == 0 or letters < 2 or leet > 0.6 * len(core)
                or re.search(r"\d{4}", core)):  # long digit runs = ids/years/prices, not words
            return tok
        return tok.replace(core, "".join(table.get(c, c) for c in core), 1)
    return _TOKEN.sub(fix, text)


def dezalgo(text: str) -> str:
    """Drop combining marks when they are stacked (>= 2 on one letter: "zalgo" text). Single accents
    (French é, à...) leave the text unchanged, so ordinary accented messages get no extra variant."""
    d = unicodedata.normalize("NFD", text)
    run = best = 0
    for c in d:
        run = run + 1 if unicodedata.category(c) == "Mn" else 0
        best = max(best, run)
    if best < 2:
        return text
    return unicodedata.normalize("NFC", "".join(c for c in d if unicodedata.category(c) != "Mn"))


def variants(text: str) -> list[str]:
    """[text, ...extra renderings], deduplicated, original first."""
    bases = [text]
    plain = dezalgo(text)
    if plain != text:
        bases.append(plain)
    spaced = despace(text)
    if spaced != text:
        bases.append(spaced)
    out = list(bases)
    for b in bases:
        for one in ("i", "l"):
            v = deleet(b, one)
            if v not in out:
                out.append(v)
    return out
