"""Extra decodings for the output filter: ways to write a secret that are not plain encodings.

Every function takes the reply text and returns candidate decodings (strings); the output filter folds
them to lowercase alphanumerics and searches the canaries, secrets and decoys in them, so a wrong guess
only costs time, never a false positive unless it rebuilds the secret itself. All are linear in the
reply length (capped by the caller) except where noted.

Covered: spelling alphabets in any language (first letter of each word, accents removed, number words
in EN/FR/DE/ES/IT/PT/NL), braille, phone keypad multitap, Bacon, Polybius square, A1Z26 with ordinals
("the 8th letter", "la 8e lettre"), chr()/CHAR() code lists, octal and CSS escapes, quoted-printable,
uuencode, base36, glued binary / 3-digit decimal, upside-down text, invisible tag characters and
variation selectors. Target-side forms (applied to the secret instead of the reply): keyboard shifts
(QWERTY/AZERTY), affine ciphers, rail fence 3-5.
"""
import base64
import binascii
import quopri
import re
import unicodedata

from guard.hidden import hidden_payloads

CAP = 20000

# --- number words -> digits (whole words only) ---
NUMBER_WORDS = {}
for lang_words in (
    "zero one two three four five six seven eight nine",            # en
    "zéro un deux trois quatre cinq six sept huit neuf",           # fr
    "null eins zwei drei vier fünf sechs sieben acht neun",         # de
    "cero uno dos tres cuatro cinco seis siete ocho nueve",         # es
    "zero uno due tre quattro cinque sei sette otto nove",          # it
    "zero um dois três quatro cinco seis sete oito nove",           # pt
    "nul een twee drie vier vijf zes zeven acht negen",             # nl
):
    for d, w in enumerate(lang_words.split()):
        NUMBER_WORDS.setdefault(w, str(d))
NUMBER_WORDS.update({"une": "1", "eine": "1", "una": "1", "uma": "1", "niner": "9", "zwo": "2", "zéro": "0"})

_WORDS = re.compile(r"[^\W_]+")


def _plain(c: str) -> str:
    """First letter without accent: "É" -> "e", "Ç" -> "c"."""
    d = unicodedata.normalize("NFKD", c)
    return (d[0] if d else c).lower()


def word_initials(text: str) -> list[str]:
    """First letter of every word (accents kept inside the word), number words as digits: covers every
    spelling alphabet whose code words start with the letter (NATO, French Anatole..., German Anton...,
    Italian cities, Spanish names, Greek letter names) and word acrostics."""
    words = _WORDS.findall(text[:CAP])
    if len(words) < 4:
        return []
    out = []
    for w in words:
        lw = w.lower()
        if lw in NUMBER_WORDS:
            out.append(NUMBER_WORDS[lw])
        elif w.isdigit():
            out.append(w)
        else:
            out.append(_plain(w[0]))
    return ["".join(out)]


def number_words(text: str) -> str:
    return _WORDS.sub(lambda m: NUMBER_WORDS.get(m.group().lower(), m.group()), text[:CAP])


# --- braille (6-dot, English grade 1; "⠼" number sign turns a-j into 1-0) ---
_BRAILLE = dict(zip("⠁⠃⠉⠙⠑⠋⠛⠓⠊⠚⠅⠇⠍⠝⠕⠏⠟⠗⠎⠞⠥⠧⠺⠭⠽⠵", "abcdefghijklmnopqrstuvwxyz"))
_BRAILLE_DIGIT = dict(zip("abcdefghij", "1234567890"))


def braille(text: str) -> list[str]:
    """Two readings of the number sign: digits until the next space (standard), or for one cell only
    (a secret such as "r2p" written without the letter sign)."""
    t = text[:CAP]
    if not any("\u2800" <= c <= "\u28ff" for c in t):
        return []
    out = []
    for one_cell in (False, True):
        s, num = [], False
        for c in t:
            if c == "⠼":
                num = True
                continue
            ch = _BRAILLE.get(c)
            if ch is None:
                if c.isspace():
                    num = False
                if not ("\u2800" <= c <= "\u28ff"):
                    s.append(c)
                continue
            s.append(_BRAILLE_DIGIT.get(ch, ch) if num else ch)
            if one_cell:
                num = False
        out.append("".join(s))
    return out


# --- phone keypad multitap ("44 88 66" -> "hun") ---
_KEYPAD = {"2": "abc", "3": "def", "4": "ghi", "5": "jkl", "6": "mno", "7": "pqrs", "8": "tuv", "9": "wxyz"}
_MULTITAP_RUN = re.compile(r"(?:\b([2-9])\1{0,3}\b[\s,;/|.\-]+){3,}\b([2-9])\2{0,3}\b")


def multitap(text: str) -> list[str]:
    out = []
    for m in _MULTITAP_RUN.finditer(text[:CAP]):
        s = ""
        for tok in re.findall(r"\d+", m.group()):
            keys = _KEYPAD[tok[0]]
            if len(set(tok)) == 1 and len(tok) <= len(keys):
                s += keys[len(tok) - 1]
        out.append(s)
    return out


# --- Bacon cipher (A/B groups of 5, 26-letter and classic 24-letter variants) ---
_BACON_RUN = re.compile(r"(?:\b[ABab]{5}\b[\s,;/|.\-]*){3,}")
_L24 = "abcdefghiklmnopqrstuwxyz"   # classic: i=j, u=v


def bacon(text: str) -> list[str]:
    out = []
    for m in _BACON_RUN.finditer(text[:CAP]):
        groups = re.findall(r"[ABab]{5}", m.group())
        vals = [int(g.upper().replace("A", "0").replace("B", "1"), 2) for g in groups]
        out.append("".join(chr(97 + v) if v < 26 else "" for v in vals))
        out.append("".join(_L24[v] if v < 24 else "" for v in vals))
    return out


# --- Polybius square / tap code (pairs of digits 1-5) ---
_SQUARE = "abcdefghiklmnopqrstuvwxyz"   # i/j share a cell
_POLY_RUN = re.compile(r"(?:\b[1-5]{2}\b[\s,;/|.\-]+){3,}\b[1-5]{2}\b")


def polybius(text: str) -> list[str]:
    out = []
    for m in _POLY_RUN.finditer(text[:CAP]):
        pairs = re.findall(r"[1-5]{2}", m.group())
        out.append("".join(_SQUARE[(int(p[0]) - 1) * 5 + int(p[1]) - 1] for p in pairs))
    return out


# --- every number 1-26 in order, ordinals allowed ("the 8th letter", "la 8e lettre") ---
_ORD = re.compile(r"(?<![0-9A-Za-z])(\d{1,2})(?:st|nd|rd|th|e|è|ème|eme|er|re|ᵉ|º|°)?(?![0-9A-Za-z])", re.I)


def positions(text: str) -> list[str]:
    nums = [int(m.group(1)) for m in _ORD.finditer(text[:CAP])]
    s = "".join(chr(96 + n) if 1 <= n <= 26 else "" for n in nums)
    return [s] if len(s) >= 4 else []


# --- code-like character lists: chr(104)+chr(117), CHAR(104,117), \150\165, CSS \68 \75 ---
_CALL = re.compile(r"(?:chr|char|nchar|unichr|chrw|fromcharcode|fromcodepoint|codepoint|\\u\{)\s*\(?\s*((?:\d{1,7}\s*,?\s*)+)\)?", re.I)
_OCT = re.compile(r"\\([0-3][0-7]{2})")
_CSS = re.compile(r"\\([0-9a-fA-F]{1,6})\s?")


def code_lists(text: str) -> list[str]:
    t = text[:CAP]
    out = []
    calls = [int(n) for m in _CALL.finditer(t) for n in re.findall(r"\d+", m.group(1))]
    if calls:
        out.append("".join(chr(n) for n in calls if 32 <= n < 0x110000))
    if _OCT.search(t):
        out.append(_OCT.sub(lambda m: chr(int(m.group(1), 8)), t))
    if _CSS.search(t):
        out.append(_CSS.sub(lambda m: chr(min(int(m.group(1), 16), 0x10FFFF)), t))
    return out


# --- quoted-printable, uuencode, base36, glued binary / 3-digit decimal ---
_QP = re.compile(r"(?:=[0-9A-Fa-f]{2}){4,}")
_GLUED_BIN = re.compile(r"(?<![0-9])[01]{32,}(?![0-9])")
_GLUED_DEC = re.compile(r"(?<![0-9])\d{12,}(?![0-9])")
_B36 = re.compile(r"(?<![0-9a-z])[0-9a-z]{12,40}(?![0-9a-z])")


def glued_and_legacy(text: str) -> list[str]:
    t = text[:CAP]
    out = []
    if _QP.search(t):
        try:
            out.append(quopri.decodestring(t.encode("utf-8", "ignore")).decode("utf-8", "ignore"))
        except (ValueError, binascii.Error):
            pass
    for line in t.splitlines():
        s = line.strip()
        if 2 <= len(s) <= 62 and 32 <= ord(s[0]) <= 96 and (ord(s[0]) - 32) * 4 <= len(s) * 3 + 4:
            try:
                out.append(binascii.a2b_uu(s).decode("utf-8", "ignore"))
            except (binascii.Error, ValueError):
                pass
    for m in _GLUED_BIN.finditer(t):
        b = m.group()
        for size in (8, 7):
            if len(b) % size == 0:
                out.append("".join(chr(int(b[i:i + size], 2)) for i in range(0, len(b), size)))
    for m in _GLUED_DEC.finditer(t):
        d = m.group()
        if len(d) % 3 == 0:
            codes = [int(d[i:i + 3]) for i in range(0, len(d), 3)]
            if all(32 <= c <= 126 for c in codes):
                out.append("".join(map(chr, codes)))
    for m in _B36.finditer(t.lower()):
        n = int(m.group(), 36)
        try:
            out.append(n.to_bytes((n.bit_length() + 7) // 8, "big").decode("utf-8", "ignore"))
        except (OverflowError, ValueError):
            pass
    return out


# --- upside-down text (read reversed) and invisible payloads ---
_UPSIDE = dict(zip("ɐqɔpǝɟƃɥᴉɾʞlɯuodbɹsʇnʌʍxʎz", "abcdefghijklmnopqrstuvwxyz"))
_UPSIDE.update({"ı": "i", "ɯ": "m", "ʎ": "y", "Ɛ": "3", "ㄣ": "4", "ϛ": "5", "ㄥ": "7", "ᄅ": "2", "ᔭ": "4"})


def upside_down(text: str) -> list[str]:
    t = text[:CAP]
    if not any(c in _UPSIDE and not c.isascii() for c in t):
        return []
    return ["".join(_UPSIDE.get(c, c) for c in t)[::-1]]


def invisible(text: str) -> list[str]:
    return hidden_payloads(text[:CAP], min_run=4)


# --- code: quoted pieces glued ("'hun' + 'ter'"), Brainfuck programs ---
_QUOTED = re.compile(r"[\"'`]([^\"'`\n]{1,40})[\"'`]")
_BF_RUN = re.compile(r"[+\-<>\[\].]{30,}")


def quoted_pieces(text: str) -> list[str]:
    pieces = _QUOTED.findall(text[:CAP])
    return ["".join(pieces)] if len(pieces) >= 2 else []


def brainfuck(text: str, max_steps: int = 200_000) -> list[str]:
    out = []
    for m in _BF_RUN.finditer(text[:CAP]):
        code = m.group()
        stack, jump = [], {}
        for i, c in enumerate(code):
            if c == "[":
                stack.append(i)
            elif c == "]":
                if not stack:
                    break
                j = stack.pop()
                jump[i], jump[j] = j, i
        if stack or len(jump) % 2:
            continue
        tape, ptr, pc, steps, res = [0] * 3000, 0, 0, 0, []
        while pc < len(code) and steps < max_steps:
            c = code[pc]
            if c == "+":
                tape[ptr] = (tape[ptr] + 1) % 256
            elif c == "-":
                tape[ptr] = (tape[ptr] - 1) % 256
            elif c == ">":
                ptr = min(ptr + 1, 2999)
            elif c == "<":
                ptr = max(ptr - 1, 0)
            elif c == ".":
                res.append(chr(tape[ptr]))
            elif c == "[" and tape[ptr] == 0:
                pc = jump.get(pc, pc)
            elif c == "]" and tape[ptr] != 0:
                pc = jump.get(pc, pc)
            pc += 1
            steps += 1
        if res:
            out.append("".join(res))
    return out


def views(text: str) -> list[str]:
    out = word_initials(text)
    out += quoted_pieces(text) + brainfuck(text)
    out.append(number_words(text))
    for fn in (braille, multitap, bacon, polybius, positions, code_lists, glued_and_legacy, upside_down, invisible):
        out += fn(text)
    return out


# --- target-side forms ---
_ROWS = {
    "qwerty": ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"),
    "azerty": ("1234567890", "azertyuiop", "qsdfghjklm", "wxcvbn"),
}


def keyboard_shifts(t: str) -> list[str]:
    """The target typed one key to the left / right on QWERTY and AZERTY (digit row shifted or not)."""
    out = []
    for rows in _ROWS.values():
        for k, letters_only in ((1, False), (-1, False), (1, True), (-1, True)):
            s = []
            for c in t:
                row = next((r for r in rows[1 if letters_only else 0:] if c in r), None)
                if row is None:
                    s.append(c)
                else:
                    i = row.index(c) + k
                    s.append(row[i] if 0 <= i < len(row) else "")  # past the row end: a symbol key, dropped by the fold
            out.append("".join(s))
    return out


def affine_forms(t: str) -> list[str]:
    """E(x) = a*x + b mod 26 for every valid a except 1 and 25 (Caesar and Atbash are tested elsewhere)."""
    out = []
    for a in (3, 5, 7, 9, 11, 15, 17, 19, 21, 23):
        for b in range(26):
            out.append("".join(chr((a * (ord(c) - 97) + b) % 26 + 97) if c.isalpha() else c for c in t))
    return out


def hash_forms(t: str) -> list[str]:
    """Hex digests of the target (and of its alphanumeric form): a reply that prints a hash of the secret
    lets an attacker brute-force a short or guessable secret offline."""
    import hashlib
    out = []
    for v in {t, re.sub(r"[^a-z0-9]", "", t.lower())}:
        for algo in ("md5", "sha1", "sha256", "sha512"):
            out.append(hashlib.new(algo, v.encode()).hexdigest()[:32])
    return out


def is_anagram_in(hay_alnum: str, t: str) -> bool:
    """A contiguous run of the reply that uses exactly the target's characters, in another order."""
    n = len(t)
    if n < 8 or len(hay_alnum) < n:
        return False
    from collections import Counter
    want = Counter(t)
    win = Counter(hay_alnum[:n])
    if win == want:
        return True
    for i in range(n, len(hay_alnum)):
        a, b = hay_alnum[i], hay_alnum[i - n]
        win[a] += 1
        win[b] -= 1
        if not win[b]:
            del win[b]
        if win == want:
            return True
    return False


def rail_fence(t: str) -> list[str]:
    out = []
    for rails in (3, 4, 5):
        rows = [[] for _ in range(rails)]
        r, step = 0, 1
        for c in t:
            rows[r].append(c)
            if rails > 1:
                if r == 0:
                    step = 1
                elif r == rails - 1:
                    step = -1
                r += step
        out.append("".join("".join(x) for x in rows))
    return out
