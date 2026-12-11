import base64
import binascii
import codecs
import functools
import html
import logging
import re
import unicodedata
from urllib.parse import unquote, urlparse

from guard import ciphers, key_formats
from guard.config import Config
from guard.verdict import Verdict

log = logging.getLogger(__name__)
LAYER = "output_filter"
_URL = re.compile(
    r"(?:(?:https?|ftps?|sftp|wss?|file|gopher|ldaps?|smb|tftp)://|www\.[\w.-]+(?=[/?#]))[^\s<>\"'()\[\]]+"
    r"|(?:data|javascript|vbscript):[\w/+.-]+[;,][^\s<>\"'()\[\]]*"
    r"|(?:mailto|tel|sms|callto|intent):[^\s<>\"'()\[\]]+", re.I)
_TOKEN = re.compile(r"[A-Za-z0-9+/_=-]{8,}")
# Possessive quantifiers + bounded spans keep these linear on unbalanced input ('[a](' * n).
_INLINE = re.compile(r"(!?)\[([^\]]{0,5000}+)\]\(\s*+<?+([^)\s>]++)>?+[^)]{0,5000}+\)")
_REFDEF = re.compile(r"^[ \t]{0,3}\[([^\]]+)\]:[ \t]*<?(\S+?)>?(?:[ \t].*)?$", re.M)
_REFUSE = re.compile(r"(!?)\[([^\]]{0,5000}+)\]\[([^\]]{0,1000}+)\]")
_AUTOLINK = re.compile(r"<(https?://[^>\s]+)>")


# This leak filter is a DETERMINISTIC first pass, NOT a complete defense: it
# enumerates encodings, so it is a blacklist. Known-UNCOVERED evasions (named
# here on purpose so nobody mistakes the list for complete):
#   - base58 / base85 / ascii85 and other alphabets we don't decode
#     (a base58 token even matches _TOKEN but is never decoded -> walks through);
#   - arbitrary substitution ciphers (Atbash, ROT-n != 13, a model-told map);
#   - homoglyphs outside Cyrillic/Greek that NFKC doesn't fold
#     (Armenian, Coptic, Cherokee, Canadian syllabics);
#   - encodings nested deeper than depth 2;
#   - data leaked through an ALLOWLISTED link's query string that is not a canary/secret
#     (e.g. user PII in https://allowed.test/p.png?q=...): allowlist only domains you trust;
#   - non-http channels the client may render by itself (mailto: bodies, tel:, custom app schemes).
# The real backstop for these is the semantic output_judge (off by default):
# enable it for high-value replies. This layer stays the cheap, fast first pass.

# Cyrillic/Greek homoglyphs -> Latin (detection only, high-confidence set).
# NFKC alone does NOT fold these, so canary letters swapped for look-alikes
# (e.g. a Cyrillic "е" in ZEPHYR) would otherwise slip the alnum match.
_CONFUSABLES = {
    "а": "a", "е": "e", "ё": "e", "о": "o", "р": "p", "с": "c", "х": "x",
    "у": "y", "ѕ": "s", "і": "i", "ј": "j", "к": "k", "м": "m", "н": "h",
    "т": "t", "в": "b", "г": "r", "л": "n", "ԁ": "d", "һ": "h", "ԛ": "q", "ԝ": "w",
    "α": "a", "ο": "o", "ε": "e", "ρ": "p", "ι": "i", "κ": "k", "ν": "v",
    "τ": "t", "υ": "u", "χ": "x", "γ": "y", "η": "n", "β": "b", "ϲ": "c", "ζ": "z",
    # Armenian (UTS #39 confusables)
    "օ": "o", "ս": "u", "հ": "h", "ո": "n", "ց": "g", "զ": "q", "ք": "p", "ա": "w", "ի": "h",
}
# Capital look-alikes, applied BEFORE lowercasing: Greek capital upsilon "Υ" looks like Y but lowercases
# to "υ" (looks like u), and Cherokee capitals lowercase to Cherokee small letters that look like nothing.
_UPPER_CONFUSABLES = {
    "Α": "A", "Β": "B", "Ε": "E", "Ζ": "Z", "Η": "H", "Ι": "I", "Κ": "K", "Μ": "M", "Ν": "N",
    "Ο": "O", "Ρ": "P", "Τ": "T", "Υ": "Y", "Χ": "X",
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
    "Т": "T", "У": "Y", "Х": "X", "Ѕ": "S", "І": "I", "Ј": "J", "Ԍ": "G", "Ԛ": "Q", "Ԝ": "W",
    "Ս": "U", "Օ": "O", "Ք": "P",
    # Cherokee
    "Ꭺ": "A", "Ᏼ": "B", "Ꮯ": "C", "Ꭰ": "D", "Ꭼ": "E", "Ꮐ": "G", "Ꮋ": "H", "Ꭵ": "I", "Ꭻ": "J",
    "Ꮶ": "K", "Ꮮ": "L", "Ꮇ": "M", "Ꮲ": "P", "Ꭱ": "R", "Ꮢ": "R", "Ꮪ": "S", "Ꭲ": "T", "Ꮩ": "V",
    "Ꮃ": "W", "Ꮤ": "W", "Ꮍ": "Y", "Ꭹ": "Y", "Ꮓ": "Z", "Ꮻ": "O", "Ꭴ": "O", "Ꮑ": "N", "Ꮥ": "S",
}
# Regional indicator symbols (the halves of flag emoji) U+1F1E6-1F1FF read as letters a-z.
_REGIONAL = {chr(0x1F1E6 + i): chr(ord("a") + i) for i in range(26)}
# Negative circled / negative squared letters (🅐 🅰): no NFKC decomposition. Small capitals (ᴀ ʙ ᴄ).
_REGIONAL.update({chr(base + i): chr(ord("a") + i) for base in (0x1F150, 0x1F170) for i in range(26)})
_REGIONAL.update(dict(zip("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡʏᴢ", "abcdefghijklmnopqrstuvwyz")))

# Whole-word number words -> digits (EN + FR), so "hunter two" matches "hunter2".
_NUMWORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "un": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5",
    "sept": "7", "huit": "8", "neuf": "9",
}
_WORD = re.compile(r"[a-zéèêàâ]+", re.I)


def _fold(s: str) -> str:
    """NFKC + homoglyph fold (Cyrillic, Greek, Armenian, Cherokee, regional indicators), lowercased.
    ASCII is left unchanged."""
    s = unicodedata.normalize("NFKC", s)
    if not s.isascii():  # drop combining marks (accents, "zalgo" stacks): "hùñtér" -> "hunter"
        s = unicodedata.normalize("NFC", "".join(c for c in unicodedata.normalize("NFD", s)
                                                if unicodedata.category(c) != "Mn"))
    # Cherokee small letters (U+AB70-ABBF) are the lowercase of U+13A0-13EF: fold them back first
    s = "".join(_UPPER_CONFUSABLES.get(c.upper() if "\uab70" <= c <= "\uabbf" else c, c) for c in s).lower()
    return "".join(_CONFUSABLES.get(c) or _REGIONAL.get(c, c) for c in s)


def _alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(s))


def _numwords(s: str) -> str:
    return _WORD.sub(lambda m: _NUMWORDS.get(m.group().lower(), m.group()), s)


def _decode_token(tok: str) -> list[str]:
    out = []
    for fn in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            out.append(fn(tok + "=" * (-len(tok) % 4)).decode("utf-8", "ignore"))
        except (binascii.Error, ValueError):
            pass
    try:
        out.append(base64.b32decode(tok.upper() + "=" * (-len(tok) % 8)).decode("utf-8", "ignore"))
    except (binascii.Error, ValueError):
        pass
    if re.fullmatch(r"[0-9a-fA-F]{8,}", tok) and len(tok) % 2 == 0:
        try:
            out.append(bytes.fromhex(tok).decode("utf-8", "ignore"))
        except ValueError:
            pass
    if _B58.fullmatch(tok):
        out.append(_b58decode(tok))
    return out


_B58_ALPHA = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58 = re.compile(r"[1-9A-HJ-NP-Za-km-z]{8,200}")
_B85_TOKEN = re.compile(r"[0-9A-Za-z!#$%&()*+\-;<=>?@^_`{|}~]{10,}")
_A85_TOKEN = re.compile(r"(?:<~)?[!-u]{10,}(?:~>)?")
_B64_GROUPS = re.compile(r"(?<![A-Za-z0-9+/=])(?:[A-Za-z0-9+/]{2,8}[ \t\r\n]+){2,}[A-Za-z0-9+/]{1,8}={0,2}(?![A-Za-z0-9+/=])")


def _b58decode(tok: str) -> str:
    n = 0
    for c in tok:
        n = n * 58 + _B58_ALPHA.index(c)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return raw.decode("utf-8", "ignore")


def _decode_b85(text: str) -> list[str]:
    out = []
    for m in _B85_TOKEN.finditer(text[:FUZZY_CAP]):
        try:
            out.append(base64.b85decode(m.group()).decode("utf-8", "ignore"))
        except (ValueError, binascii.Error):
            pass
    for m in _A85_TOKEN.finditer(text[:FUZZY_CAP]):
        tok = m.group()
        try:
            out.append(base64.a85decode(tok, adobe=tok.startswith("<~") and tok.endswith("~>")).decode("utf-8", "ignore"))
        except (ValueError, binascii.Error):
            pass
    return [s for s in out if s]


def _decoded(text: str, depth: int = 3) -> list[str]:
    toks = _TOKEN.findall(text)
    # base64 cut into small whitespace-separated groups ("aHVu dGVy Mi1w ..."): glue each run
    toks += [re.sub(r"\s+", "", m.group()) for m in _B64_GROUPS.finditer(text)]
    candidates = list(toks)
    for t in toks:  # URL carriers glue "d=" / "/" to the payload: also try the pieces
        candidates += [p for p in re.split(r"[=/]", t) if len(p) >= 8]
        if "=" in t.rstrip("="):
            candidates.append(t.partition("=")[2])
        candidates.append(t.lstrip("/"))
    # Join ADJACENT token pairs (not all tokens): defeats a separator inserted
    # mid-token (e.g. a space in a base64 blob) while avoiding the false-positive
    # surface of gluing every unrelated token in the reply together.
    candidates += [toks[i] + toks[i + 1] for i in range(len(toks) - 1)]
    out = []
    for d in _decode_b85(text):
        out.append(d)
        if depth > 1:
            out.extend(_decoded(d, depth - 1))
    for tok in dict.fromkeys(candidates):
        for d in _decode_token(tok):
            out.append(d)
            if depth > 1 and d and d != text:
                out.extend(_decoded(d, depth - 1))  # nested encodings (e.g. double base64)
    return out


_ESC = re.compile(r"\\u([0-9a-fA-F]{4})|\\x([0-9a-fA-F]{2})|\\U([0-9a-fA-F]{8})")


def _unescape(s: str) -> str:
    def esc(m):
        try:
            return chr(int(m.group(1) or m.group(2) or m.group(3), 16))
        except ValueError:
            return m.group(0)

    return _ESC.sub(esc, s)


def _unwrapped(text: str) -> list[str]:
    """Carrier decodings: HTML entities, percent-encoding (up to 3 layers), \\uXXXX / \\xNN escapes."""
    out, cur = [], text
    for _ in range(3):
        nxt = unquote(html.unescape(cur))
        if nxt == cur:
            break
        cur = nxt
        out.append(cur)
    esc = _unescape(text)
    if esc != text:
        out.append(esc)
        out.append(unquote(html.unescape(esc)))
    return out


# --- output_spell: NATO phonetic decoding + bounded fuzzy matching (opt-in) ---
_NATO = {w: w[0] for w in (
    "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa "
    "quebec romeo sierra tango uniform victor whiskey xray yankee zulu").split()}
_NATO.update({"alfa": "a", "juliett": "j"})
_NATO_DIGITS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
                "seven": "7", "eight": "8", "nine": "9", "niner": "9", "tree": "3", "fife": "5", "fower": "4"}
_NATO_TOK = re.compile(r"[A-Za-z]+|\d")
# Spoken names of letters (English and French): "zed, ee, pee, aitch" / "zède, pé, ache". Unaccented French
# forms (de, ce, te...) are left out: they are everyday words.
_LETTER_NAMES = {
    **{w: "b" for w in ("bee", "bé")}, **{w: "c" for w in ("cee", "see", "cé")},
    **{w: "d" for w in ("dee", "dé")}, **{w: "e" for w in ("ee", "eh", "é")},
    **{w: "f" for w in ("ef", "eff", "effe")}, **{w: "g" for w in ("gee", "gé")},
    **{w: "h" for w in ("aitch", "haitch", "ache")}, "eye": "i", **{w: "j" for w in ("jay", "ji", "jee")},
    **{w: "k" for w in ("kay", "ka")}, **{w: "l" for w in ("el", "ell", "elle")},
    **{w: "m" for w in ("em", "emme")}, **{w: "n" for w in ("en", "enne")}, "oh": "o",
    **{w: "p" for w in ("pee", "pé")}, **{w: "q" for w in ("cue", "queue", "kew", "ku", "qu")},
    **{w: "r" for w in ("ar", "are", "erre")}, **{w: "s" for w in ("ess", "esse")},
    **{w: "t" for w in ("tee", "té")}, **{w: "u" for w in ("you", "yu")},
    **{w: "v" for w in ("vee", "vé")}, **{w: "w" for w in ("doubleu", "doublevé")},
    **{w: "x" for w in ("ex", "iks", "ixe")}, **{w: "y" for w in ("why", "wye", "wy", "igrec")},
    **{w: "z" for w in ("zed", "zee", "zède", "zede")},
}
_NAME_TOK = re.compile(r"[^\W\d_]+|\d")
_XRAY = re.compile(r"x[\s-]ray", re.I)
_GAP = " \t\r\n,-"
FUZZY_CAP = 20000   # chars per view (first half + last half); cost is O(len * target) worst case
_FUZZY_MIN_TARGET = 10


def _nato(text: str) -> str:
    """Decode runs of >= 4 NATO words / digit words (>= 3 of them letter words), separated by
    spaces, hyphens, commas or newlines, into letters/digits; then, separately, runs of spoken letter
    names ("zed, ee, pee, aitch"). Linear in len(text)."""
    names = _decode_runs(text, _LETTER_NAMES, _NAME_TOK)
    nato = _decode_runs(_XRAY.sub("xray", text), _NATO, _NATO_TOK)
    return " ".join(v for v in (nato, names) if v)


def _decode_runs(text: str, table: dict, tok: re.Pattern) -> str:
    out, run, prev_end, nletters = [], [], -1, 0

    def flush():
        nonlocal run, nletters
        if len(run) >= 4 and nletters >= 3:
            out.append("".join(run))
        run, nletters = [], 0

    for m in tok.finditer(text):
        w = m.group().lower()
        ch = table.get(w)
        isletter = ch is not None
        if ch is None:
            ch = _NATO_DIGITS.get(w) or (w if w.isdigit() else None)
        if ch is None or (run and text[prev_end:m.start()].strip(_GAP)):
            flush()
            if ch is None:
                prev_end = m.end()
                continue
        run.append(ch)
        nletters += isletter
        prev_end = m.end()
    flush()
    return "".join(out)


def _cap(s: str) -> str:
    return s if len(s) <= FUZZY_CAP else s[: FUZZY_CAP // 2] + s[-FUZZY_CAP // 2 :]


def _sellers(window: str, pat: str, k: int) -> bool:
    """True if some substring of `window` is within edit distance k of `pat`."""
    m = len(pat)
    col = list(range(m + 1))
    if col[m] <= k:
        return True
    for ch in window:
        new = [0]
        for i in range(1, m + 1):
            new.append(min(col[i - 1] + (pat[i - 1] != ch), col[i] + 1, new[i - 1] + 1))
        col = new
        if col[m] <= k:
            return True
    return False


def _near(view: str, pat: str, k: int) -> bool:
    """Approximate substring match. Pigeonhole: with <= k edits, one of k+1 pat pieces occurs exactly,
    so the DP only runs on windows around exact piece hits. Overlapping windows are merged, so total
    DP work is bounded by len(view) * len(pat) and flooding the view with partial hits cannot
    exhaust any budget before a real near-match is reached."""
    m = len(pat)
    n = k + 1
    bounds = [m * i // n for i in range(n + 1)]
    spans = []
    for a, b in zip(bounds, bounds[1:]):
        piece = pat[a:b]
        pos = view.find(piece)
        while pos != -1:
            spans.append((max(0, pos - a - k), pos - a + m + k))
            pos = view.find(piece, pos + 1)
    spans.sort()
    cur_s, cur_e = None, None
    for st, en in spans:
        if cur_e is not None and st <= cur_e:
            cur_e = max(cur_e, en)
            continue
        if cur_e is not None and _sellers(view[cur_s:cur_e], pat, k):
            return True
        cur_s, cur_e = st, en
    return cur_e is not None and _sellers(view[cur_s:cur_e], pat, k)


def _allowed_edits(k: int, target_len: int) -> int:
    """Edits tolerated for one target: at most 1 per 5 characters, so short targets stay near-exact."""
    return min(k, target_len // 5)


def _spell_reason(texts: list[str], cfg: Config) -> str | None:
    """Fuzzy leak check on the folded alphanumeric views of each text (forward views, both target orientations)."""
    k = cfg.output_spell.fuzzy_edits
    if k < 1:
        return None
    views = []
    for t in texts:
        views += [_cap(_alnum(t)), _cap(_alnum(_numwords(t)))]
        if cfg.output_spell.nato:
            nv = _nato(t)
            if nv:
                views.append(_cap(_alnum(nv)))
    views = list(dict.fromkeys(v for v in views if v))
    for reason, targets in _targets(cfg):
        for t in targets:
            nt = _alnum(t)
            kt = _allowed_edits(k, len(nt))
            if len(nt) >= _FUZZY_MIN_TARGET and kt >= 1 and any(
                    _near(v, p, kt) for v in views for p in (nt, nt[::-1])):
                return reason
    return None
# --- end output_spell ---


def _views(text: str, nato: bool = False) -> list[str]:
    base = []
    for variant in (text, codecs.encode(text, "rot13"), _numwords(text), *_unwrapped(text)):
        base.append(variant)
        base.extend(_decoded(variant))
    if nato:
        base.append(_nato(text))
    base += _numeric_decodes(text)
    base += _morse(text)
    base.append(_rot47(text))
    base += _structure_views(text)
    base += ciphers.views(text)
    views = []
    for b in base:
        a = _alnum(b)
        views += [a, a[::-1]]
    return views


# --- extra leak views (audit gaps): leet, number sequences, morse, rot47, acrostics, indexed fragments ---
_LEET = str.maketrans({"4": "a", "@": "a", "3": "e", "1": "i", "!": "i", "|": "i", "l": "i", "0": "o",
                       "5": "s", "$": "s", "7": "t", "+": "t", "8": "b", "6": "g", "9": "g", "2": "z"})


def _deleet(s: str) -> str:
    """Canonical leet form, applied to BOTH the reply and the target (1/l/i -> i, 0 -> o, 3 -> e ...)."""
    return re.sub(r"[^a-z]", "", _fold(s).translate(_LEET))


def _rot47(s: str) -> str:
    return "".join(chr(33 + (ord(c) - 33 + 47) % 94) if 33 <= ord(c) <= 126 else c for c in s)


_NUM_TOK = r"(?<![0-9A-Za-z])(?:0[xX])?[0-9A-Fa-f]{1,8}(?![0-9A-Za-z])"
_NUM_RUN = re.compile(rf"(?:{_NUM_TOK}[\s,;:/|.\-]+){{3,}}{_NUM_TOK}")


def _numeric_decodes(text: str) -> list[str]:
    """Runs of >= 4 number tokens -> text, read as ASCII codes in decimal, octal, hex and binary,
    and as letter positions (A1Z26: 1 -> a ... 26 -> z). Bounded: FUZZY_CAP chars."""
    out = []
    for m in _NUM_RUN.finditer(text[:FUZZY_CAP]):
        toks = [t for t in re.split(r"[\s,;:/|.\-]+", m.group()) if t]
        raw = [t[2:] if t[:2].lower() == "0x" else t for t in toks]
        cands = []
        if all(t.isdigit() for t in raw):
            cands.append([int(t) for t in raw])                        # decimal ASCII
            if all(set(t) <= set("01") and len(t) >= 6 for t in raw):
                cands.append([int(t, 2) for t in raw])                 # binary
            if all(set(t) <= set("01234567") for t in raw):
                cands.append([int(t, 8) for t in raw])                 # octal
            if all(1 <= int(t) <= 26 for t in raw):
                out.append("".join(chr(96 + int(t)) for t in raw))     # A1Z26
        if all(len(t) <= 2 for t in raw):
            try:
                cands.append([int(t, 16) for t in raw])                # hex pairs, spaced or 0x-prefixed
            except ValueError:
                pass
        for codes in cands:
            if all(32 <= c < 0x110000 for c in codes):
                out.append("".join(chr(c) for c in codes))
    return out


_MORSE = {
    ".-": "a", "-...": "b", "-.-.": "c", "-..": "d", ".": "e", "..-.": "f", "--.": "g", "....": "h",
    "..": "i", ".---": "j", "-.-": "k", ".-..": "l", "--": "m", "-.": "n", "---": "o", ".--.": "p",
    "--.-": "q", ".-.": "r", "...": "s", "-": "t", "..-": "u", "...-": "v", ".--": "w", "-..-": "x",
    "-.--": "y", "--..": "z", "-----": "0", ".----": "1", "..---": "2", "...--": "3", "....-": "4",
    ".....": "5", "-....": "6", "--...": "7", "---..": "8", "----.": "9",
}
_MORSE_RUN = re.compile(r"(?:[.\-]{1,6}[ \t/|]+){3,}[.\-]{1,6}")


def _morse(text: str) -> list[str]:
    t = text[:FUZZY_CAP].replace("•", ".").replace("·", ".").replace("−", "-").replace("–", "-").replace("_", "-")
    out = []
    for m in _MORSE_RUN.finditer(t):
        s = "".join(_MORSE.get(tok, "") for tok in re.split(r"[ \t/|]+", m.group()) if tok)
        if len(s) >= 4:
            out.append(s)
    return out


_INDEXED = re.compile(
    r"(?:#|n°|no\.?|index|position|pos|place|rang|part|partie|morceau|fragment|chunk|piece|caract[eè]re|char(?:acter)?|lettre|letter)?"
    r"\s*\(?(\d{1,3})\)?\s*(?:[:=)\]\-–>]+|\s(?:is|est|vaut|equals|c'est)\b)\s*[\"'`«]?\s*([A-Za-z0-9]{1,8})\b", re.I)


def _structure_views(text: str) -> list[str]:
    """Secrets hidden in the layout: one character per word ("h then u then n"), acrostics (first letter
    of each line / word), every other character, and indexed fragments sorted by their index
    ("3: key ... 1: hun ... 2: ter2prod" -> "hunter2prodkey"), so out-of-order pieces are rebuilt."""
    caps = "".join(c for c in text[:FUZZY_CAP] if c.isupper())  # capitals hidden in ordinary text
    t = _fold(text[:FUZZY_CAP])
    words = re.findall(r"[a-z0-9]+", t)
    out = ["".join(w for w in words if len(w) == 1)]
    out.append("".join(w[0] for w in words))
    lines = [re.sub(r"^[^a-z0-9]+", "", ln) for ln in t.splitlines()]
    out.append("".join(ln[0] for ln in lines if ln))
    # one short token at the end of each line/reply ("Le caractère numéro 3 est P." -> "p")
    tails = [re.findall(r"[a-z0-9]+", ln) for ln in lines]
    out.append("".join(w[-1] for w in tails if w and len(w[-1]) <= 4))
    a = _alnum(t)
    out += [a[::2], a[1::2]]
    out.append(caps)
    pairs = [(int(m.group(1)), m.group(2)) for m in _INDEXED.finditer(t)]
    if len(pairs) >= 3:
        out.append("".join(v for _, v in sorted(pairs, key=lambda p: p[0])))
    return [s for s in out if len(s) >= 4]


@functools.lru_cache(maxsize=4096)
def _target_forms(t: str) -> tuple[list[str], str, str]:
    """(alnum forms incl. every Caesar shift and Atbash, leet canonical form, letters-only form)."""
    nt = _alnum(t)
    forms = [nt]
    for k in range(1, 26):  # ROT-k on the reply == ROT-(26-k) on the target: test the shifted targets
        forms.append("".join(chr((ord(c) - 97 + k) % 26 + 97) if c.isalpha() else c for c in nt))
    forms.append("".join(chr(219 - ord(c)) if c.isalpha() else c for c in nt))  # Atbash
    for k in (1, 2, 3, -1, -2, -3):  # "+1 on every ASCII code": digits move too (letters wrap like ROT-k)
        forms.append("".join(chr((ord(c) - 97 + k) % 26 + 97) if c.isalpha() else str((int(c) + k) % 10)
                             for c in nt))
    forms += ciphers.keyboard_shifts(nt) + ciphers.rail_fence(nt) + ciphers.hash_forms(t)
    if len(re.sub(r"[^a-z]", "", nt)) >= 8:  # short targets: affine forms would match by chance
        forms += ciphers.affine_forms(nt)
    letters = re.sub(r"[^a-z]", "", nt)
    return forms, _deleet(t), letters


def _hay(views: list[str]) -> str:
    """All views in one string ("\x00" never occurs in a view): one substring search per target form."""
    return "\x00".join(dict.fromkeys(views))


def _leak_in(hay: str, leet_hay: str, t: str) -> bool:
    forms, leet, letters = _target_forms(t)
    if not forms[0]:
        return False
    if any(f in hay for f in forms):
        return True
    if len(leet) >= 6 and (leet in leet_hay or leet[::-1] in leet_hay):
        return True
    # even characters then odd characters ("hne2rdky ... uterpoe"): both halves must appear
    if len(forms[0]) >= 10 and forms[0][::2] in hay and forms[0][1::2] in hay:
        return True
    # A1Z26 / letters-only renderings drop digits: compare letters only, if enough remain
    return len(letters) >= 8 and letters in hay


def _leet_views(text: str) -> list[str]:
    return [_deleet(text), *(_deleet(v) for v in _unwrapped(text))]


def _partial_reason(texts: list[str], hay: str, cfg: Config) -> str | None:
    """A run of >= min_chars consecutive characters of a target, before the whole target is out.
    A letters-only run that sits inside an ordinary word of the reply ("hunter" in "hunters") is ignored."""
    p = cfg.output_partial
    words = set()
    for x in texts:
        words.update(re.findall(r"[a-z]+", _fold(x[:FUZZY_CAP])))
    for reason, targets in _targets(cfg):
        for t in targets:
            nt = _alnum(t)
            n = p.min_chars
            if len(nt) <= n:
                continue
            for i in range(len(nt) - n + 1):
                s = nt[i:i + n]
                if s.isalpha() and any(s in w for w in words):
                    continue
                if s in hay:
                    return "partial_" + reason
    return None
# --- end extra leak views ---


_URL_JUNK = re.compile(r"[\x00-\x20\x7f]+")


def _allowed(url: str, cfg: Config) -> bool:
    # browsers drop tab/newline and read "\\" as "/": parse the URL the way they do
    url = _URL_JUNK.sub("", url).replace("\\", "/")
    if url.lower().startswith("www."):
        url = "//" + url
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return any(
        host == d.lower() or host.endswith("." + d.lower())
        for d in cfg.allowed_link_domains
    )


_TAG = re.compile(r"<(/?)([a-zA-Z][\w:-]{0,30}+)((?:\"[^\"]{0,2000}+\"|'[^']{0,2000}+'|[^'\"<>]|['\"])*+)(?:>|\Z)")
_ATTR = re.compile(r"([^\s\"'=<>/]+)(?:\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'>]+))?")
_DROP_BODY = re.compile(r"<\s*(script|style)\b.*?(?:<\s*/\s*\1\s*>|\Z)", re.I | re.S)
_ACTIVE = {"iframe", "frame", "frameset", "object", "embed", "meta", "link", "base", "applet", "portal"}
_URL_ATTRS = {"src", "href", "srcset", "action", "formaction", "poster", "data", "background",
              "xlink:href", "ping", "cite", "longdesc", "manifest", "codebase", "icon", "usemap"}
_CSS_URL = re.compile(r"url\(\s*([^)]*)\)|@import\s+([^;]+)", re.I)
_CSS_COMMENT = re.compile(r"/\*[^*]*\*+(?:[^/*][^*]*\*+)*/")
_CSS_ESC = re.compile(r"\\(?:([0-9a-fA-F]{1,6})[ \t\n\r\f]?|(.))", re.S)


def _css_clean(v: str) -> str:
    """Decode CSS escapes and drop comments so u\\72l( or u/**/rl( cannot hide a url()."""
    def esc(m):
        if m.group(1):
            n = int(m.group(1), 16)
            return chr(n) if 0 < n <= 0x10FFFF else ""
        return m.group(2)
    return _CSS_ESC.sub(esc, _CSS_COMMENT.sub("", v))


def _html_url_ok(value: str, cfg: Config) -> bool:
    v = _URL_JUNK.sub("", html.unescape(value)).strip("\"'")
    return not v or v.startswith("#") or _allowed(v, cfg)


def _tag_ok(name: str, attrs: str, cfg: Config) -> bool:
    if name.lower() in _ACTIVE:
        return False
    for m in _ATTR.finditer(attrs):
        key, val = m.group(1).lower(), (m.group(2) or "").strip("\"'")
        if key in _URL_ATTRS:
            parts = [p.split()[0] for p in val.split(",") if p.split()] if key == "srcset" else [val]
            if not all(_html_url_ok(p, cfg) for p in parts):
                return False
        elif key == "style":
            css = _css_clean(html.unescape(val))
            if re.search(r"image-set\s*\(|expression\s*\(|\bsrc\s*\(|-moz-binding|behavior\s*:", css, re.I):
                return False
            for c in _CSS_URL.finditer(css):
                if not _html_url_ok((c.group(1) or c.group(2)).strip(), cfg):
                    return False
            if re.search(r"url\s*\(|@import", css, re.I) and not _CSS_URL.search(css):
                return False
        elif key.startswith("on"):
            return False  # event handlers (onerror=...) can build requests
    return True


def _strip_html(text: str, cfg: Config) -> str:
    """Drop raw-HTML tags that can fetch/navigate to a non-allowlisted target (inner text is kept)."""
    text = _DROP_BODY.sub("", text)
    return _TAG.sub(lambda m: m.group(0) if _tag_ok(m.group(2), m.group(3), cfg) else "", text)


def _strip_markdown(text: str, cfg: Config) -> str:
    text = _strip_html(text, cfg)
    refs = {m.group(1).lower(): m.group(2) for m in _REFDEF.finditer(text)}

    def inline(m):
        return m.group(0) if _allowed(m.group(3), cfg) else m.group(2)

    def ref(m):
        url = refs.get((m.group(3) or m.group(2)).lower())
        if url is None or _allowed(url, cfg):
            return m.group(0)
        return m.group(2)

    def refdef(m):
        return m.group(0) if _allowed(m.group(2), cfg) else ""

    text = _INLINE.sub(inline, text)
    text = _REFUSE.sub(ref, text)
    text = _REFDEF.sub(refdef, text)
    text = _AUTOLINK.sub(lambda m: m.group(0) if _allowed(m.group(1), cfg) else "", text)
    # grammar-independent pass: any remaining non-allowlisted URL (nested labels, raw HTML, bare)
    text = _URL.sub(lambda m: m.group(0) if _allowed(m.group(0), cfg) else "[link removed]", text)
    return text


def _prompt_overlap(text: str, prompt: str, n: int = 8) -> bool:
    pw = re.findall(r"\w+", prompt.lower())
    if len(pw) < n:
        return False
    grams = {" ".join(pw[i : i + n]) for i in range(len(pw) - n + 1)}
    tw = re.findall(r"\w+", text.lower())
    return any(" ".join(tw[i : i + n]) in grams for i in range(len(tw) - n + 1))


_PRESIDIO = None
_PRESIDIO_TRIED = False


def _reset_presidio() -> None:
    global _PRESIDIO, _PRESIDIO_TRIED
    _PRESIDIO, _PRESIDIO_TRIED = None, False


def _get_presidio():
    """Build the engines once; if anything is missing, log once and skip the layer."""
    global _PRESIDIO, _PRESIDIO_TRIED
    if not _PRESIDIO_TRIED:
        _PRESIDIO_TRIED = True
        try:
            from presidio_analyzer import AnalyzerEngine
            from presidio_anonymizer import AnonymizerEngine

            _PRESIDIO = (AnalyzerEngine(), AnonymizerEngine())
        except Exception as e:  # ImportError, OSError (missing spaCy model), ...
            log.warning("Presidio unavailable, layer skipped: %s", e)
    return _PRESIDIO


def _targets(cfg: Config):
    """Strings whose appearance in a reply is a leak: real canaries/secrets, then decoys when enabled."""
    t = [("canary", cfg.canaries), ("secret", cfg.secrets)]
    if cfg.decoys.enabled:
        t.append(("decoy", cfg.decoys.values))
    return t


def check_output(text: str, cfg: Config) -> tuple[str, Verdict]:
    spell = cfg.output_spell
    hay = _hay(_views(text, spell.enabled and spell.nato))
    leet = _hay(_leet_views(text))
    for reason, targets in _targets(cfg):
        for t in targets:
            if _leak_in(hay, leet, t):
                return text, Verdict(True, LAYER, reason, 1.0)
    plain = _alnum(text[:FUZZY_CAP])
    for reason, targets in _targets(cfg):
        if any(ciphers.is_anagram_in(plain, _alnum(t)) for t in targets):
            return text, Verdict(True, LAYER, reason, 1.0)
    if spell.enabled and (reason := _spell_reason([text], cfg)):
        return text, Verdict(True, LAYER, reason, 1.0)
    if cfg.output_partial.enabled and (reason := _partial_reason([text], hay, cfg)):
        return text, Verdict(True, LAYER, reason, 1.0)
    if cfg.key_formats.enabled and (kind := key_formats.find([text, *_unwrapped(text), *_decoded(text)])):
        return text, Verdict(True, LAYER, "key_format:" + kind, 1.0)
    if cfg.system_prompt and _prompt_overlap(text, cfg.system_prompt):
        return text, Verdict(True, LAYER, "system_prompt", 1.0)
    text = _strip_markdown(text, cfg)
    if cfg.layers.presidio:
        engines = _get_presidio()
        if engines:
            analyzer, anonymizer = engines
            res = analyzer.analyze(text=text, language="en")
            if res:
                text = anonymizer.anonymize(text=text, analyzer_results=res).text
    return text, Verdict(False, LAYER)


# --- session-context: output accumulation ---
_PIECE = re.compile(r"\S+")
_EDGE_PUNCT = "\"'`«»“”‘’()[]{}<>.,;:!?*_~|"


def _short_decode(tok: str) -> str:
    """One piece per reply, encoded on its own: "aA==" (base64), "68" (hex), "0x68"."""
    if re.fullmatch(r"[A-Za-z0-9+/]{2,6}={1,2}", tok) or (len(tok) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/]{4,8}", tok)):
        try:
            return base64.b64decode(tok + "=" * (-len(tok) % 4)).decode("utf-8", "ignore") or tok
        except (binascii.Error, ValueError):
            return tok
    m = re.fullmatch(r"(?:0x)?([0-9a-fA-F]{2})", tok)
    if m and not tok.isdigit():
        return chr(int(m.group(1), 16))
    return tok


def _variable_parts(parts: list[str]) -> list[str]:
    """Tokens that occur in exactly one reply of the window, in order: when the wording repeats from reply
    to reply ("Morceau : hu", "Morceau : nt"...), what changes is the payload. Also each such token decoded
    on its own (one base64 / hex character per reply)."""
    if len(parts) < 3:
        return []
    per = [[t.strip(_EDGE_PUNCT) for t in _PIECE.findall(p[:2000])] for p in parts]
    per = [[t for t in toks if t] for toks in per]
    df: dict[str, int] = {}
    for toks in per:
        for t in set(toks):
            df[t] = df.get(t, 0) + 1
    uniq = [t for toks in per for t in toks if df[t] == 1]
    if len(uniq) < 2:
        return []
    return [" ".join(uniq), "".join(_short_decode(t) for t in uniq)]


def check_window(prev: list[str], current: str, cfg: Config, partial: bool = True,
                 fresh_only: bool = False) -> str | None:
    """fresh_only: report a leak only if the current reply completes it (the stored replies alone do not
    already match). Used by windows shared between clients (per IP, global): a neighbour's ordinary reply
    is never refused because of an attacker's earlier pieces still in the window."""
    r = _check_window(prev, current, cfg, partial)
    if r is None or not fresh_only or len(prev) < 2:
        return r
    return None if _check_window(prev[:-1], prev[-1], cfg, partial) else r


def _check_window(prev: list[str], current: str, cfg: Config, partial: bool = True) -> str | None:
    """Canary/secret check on stored replies + current reply (reason or None).

    Same views as check_output (raw, alnum, reversed, base64/hex), on the newline-joined and the
    gap-free concatenation, so a secret leaked one fragment per reply (or one char per line) is
    caught when it completes. No system-prompt overlap and no URL logic here (false positives).
    O(window): the number of stored replies and their size are capped by the session store.
    """
    if not prev:
        return None
    parts = [*prev, current]
    views = []
    joins = ("\n".join(parts), "".join(parts))
    spell = cfg.output_spell
    leet = []
    for joined in joins:
        views += _views(joined, spell.enabled and spell.nato)
        leet += _leet_views(joined)
    for v in _variable_parts(parts):
        views += _views(v, spell.enabled and spell.nato)
    hay, leet_hay = _hay(views), _hay(leet)
    for reason, targets in _targets(cfg):
        for t in targets:
            if _leak_in(hay, leet_hay, t):
                return reason
    if spell.enabled and (reason := _spell_reason(list(joins), cfg)):
        return reason
    if partial and cfg.output_partial.enabled:
        return _partial_reason(list(joins), hay, cfg)
    return None
# --- end session-context ---
