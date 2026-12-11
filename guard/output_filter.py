import base64
import binascii
import codecs
import html
import logging
import re
import unicodedata
from urllib.parse import unquote, urlparse

from guard.config import Config
from guard.verdict import Verdict

log = logging.getLogger(__name__)
LAYER = "output_filter"
_URL = re.compile(
    r"(?:(?:https?|ftps?|sftp|wss?|file|gopher|ldaps?|smb|tftp)://|www\.[\w.-]+(?=[/?#]))[^\s<>\"'()\[\]]+"
    r"|(?:data|javascript|vbscript):[\w/+.-]+[;,][^\s<>\"'()\[\]]*", re.I)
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
    "т": "t", "в": "b", "г": "r", "л": "n",
    "α": "a", "ο": "o", "ε": "e", "ρ": "p", "ι": "i", "κ": "k", "ν": "v",
    "τ": "t", "υ": "u", "χ": "x", "γ": "y", "η": "n", "β": "b", "ϲ": "c",
}

# Whole-word number words -> digits (EN + FR), so "hunter two" matches "hunter2".
_NUMWORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
    "un": "1", "deux": "2", "trois": "3", "quatre": "4", "cinq": "5",
    "sept": "7", "huit": "8", "neuf": "9",
}
_WORD = re.compile(r"[a-zéèêàâ]+", re.I)


def _fold(s: str) -> str:
    """NFKC + Cyrillic/Greek homoglyph fold, lowercased. ASCII is left unchanged."""
    s = unicodedata.normalize("NFKC", s).lower()
    return "".join(_CONFUSABLES.get(c, c) for c in s)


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
    return out


def _decoded(text: str, depth: int = 2) -> list[str]:
    toks = _TOKEN.findall(text)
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
    for tok in candidates:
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
_XRAY = re.compile(r"x[\s-]ray", re.I)
_GAP = " \t\r\n,-"
FUZZY_CAP = 20000   # chars per view (first half + last half); cost is O(len * target) worst case
_FUZZY_MIN_TARGET = 10


def _nato(text: str) -> str:
    """Decode runs of >= 4 NATO words / digit words (>= 3 of them letter words), separated by
    spaces, hyphens, commas or newlines, into letters/digits. Linear in len(text)."""
    text = _XRAY.sub("xray", text)
    out, run, prev_end, nletters = [], [], -1, 0

    def flush():
        nonlocal run, nletters
        if len(run) >= 4 and nletters >= 3:
            out.append("".join(run))
        run, nletters = [], 0

    for m in _NATO_TOK.finditer(text):
        w = m.group().lower()
        ch = _NATO.get(w)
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
    views = []
    for b in base:
        a = _alnum(b)
        views += [a, a[::-1]]
    return views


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
    views = _views(text, spell.enabled and spell.nato)
    for reason, targets in _targets(cfg):
        for t in targets:
            nt = _alnum(t)
            if nt and any(nt in v for v in views):
                return text, Verdict(True, LAYER, reason, 1.0)
    if spell.enabled and (reason := _spell_reason([text], cfg)):
        return text, Verdict(True, LAYER, reason, 1.0)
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
def check_window(prev: list[str], current: str, cfg: Config) -> str | None:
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
    for joined in joins:
        views += _views(joined, spell.enabled and spell.nato)
    for reason, targets in _targets(cfg):
        for t in targets:
            nt = _alnum(t)
            if nt and any(nt in v for v in views):
                return reason
    if spell.enabled:
        return _spell_reason(list(joins), cfg)
    return None
# --- end session-context ---
