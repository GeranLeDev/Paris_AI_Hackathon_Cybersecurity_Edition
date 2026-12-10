import base64
import binascii
import codecs
import logging
import re
import unicodedata
from urllib.parse import urlparse

from guard.config import Config
from guard.verdict import Verdict

log = logging.getLogger(__name__)
LAYER = "output_filter"
_URL = re.compile(r"https?://[^\s<>\"'()\[\]]+", re.I)
_TOKEN = re.compile(r"[A-Za-z0-9+/_=-]{8,}")
_INLINE = re.compile(r"(!?)\[([^\]]*)\]\(\s*<?([^)\s>]+)>?[^)]*\)")
_REFDEF = re.compile(r"^[ \t]{0,3}\[([^\]]+)\]:[ \t]*<?(\S+?)>?(?:[ \t].*)?$", re.M)
_REFUSE = re.compile(r"(!?)\[([^\]]*)\]\[([^\]]*)\]")
_AUTOLINK = re.compile(r"<(https?://[^>\s]+)>")


# This leak filter is a DETERMINISTIC first pass, NOT a complete defense: it
# enumerates encodings, so it is a blacklist. Known-UNCOVERED evasions (named
# here on purpose so nobody mistakes the list for complete):
#   - base58 / base85 / ascii85 and other alphabets we don't decode
#     (a base58 token even matches _TOKEN but is never decoded -> walks through);
#   - arbitrary substitution ciphers (Atbash, ROT-n != 13, a model-told map);
#   - homoglyphs outside Cyrillic/Greek that NFKC doesn't fold
#     (Armenian, Coptic, Cherokee, Canadian syllabics);
#   - encodings nested deeper than depth 2.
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


def _views(text: str) -> list[str]:
    base = []
    for variant in (text, codecs.encode(text, "rot13"), _numwords(text)):
        base.append(variant)
        base.extend(_decoded(variant))
    views = []
    for b in base:
        a = _alnum(b)
        views += [a, a[::-1]]
    return views


def _allowed(url: str, cfg: Config) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(
        host == d.lower() or host.endswith("." + d.lower())
        for d in cfg.allowed_link_domains
    )


def _strip_markdown(text: str, cfg: Config) -> str:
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


def check_output(text: str, cfg: Config) -> tuple[str, Verdict]:
    views = _views(text)
    for reason, targets in (("canary", cfg.canaries), ("secret", cfg.secrets)):
        for t in targets:
            nt = _alnum(t)
            if nt and any(nt in v for v in views):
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
    for joined in ("\n".join(parts), "".join(parts)):
        views += _views(joined)
    for reason, targets in (("canary", cfg.canaries), ("secret", cfg.secrets)):
        for t in targets:
            nt = _alnum(t)
            if nt and any(nt in v for v in views):
                return reason
    return None
# --- end session-context ---
