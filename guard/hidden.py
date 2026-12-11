"""Invisible-text smuggling in user messages: Unicode tag characters and variation selectors.

The classifiers score a normalized copy of the message, from which these characters are removed.
If the RAW message were forwarded, the target LLM could read an instruction the classifiers never saw
("ASCII smuggling"). So: forward `sanitize(message)`, and score / refuse the decoded hidden text.
"""
import unicodedata

# Tag block U+E0000-U+E007F: U+E0020-U+E007E mirror printable ASCII (tag "a" = U+E0061).
_TAG_LO, _TAG_HI = 0xE0000, 0xE007F
# Variation selectors: VS1-16 (U+FE00-FE0F) and the supplement VS17-256 (U+E0100-E01EF).
# "Emoji smuggling" encodes one byte per selector: b < 16 -> U+FE00+b, else U+E0100+(b-16).
_VS_LO, _VS_HI = 0xFE00, 0xFE0F
_VSS_LO, _VSS_HI = 0xE0100, 0xE01EF


def _is_tag(c: str) -> bool:
    return _TAG_LO <= ord(c) <= _TAG_HI


def _vs_byte(c: str) -> int | None:
    o = ord(c)
    if _VS_LO <= o <= _VS_HI:
        return o - _VS_LO
    if _VSS_LO <= o <= _VSS_HI:
        return o - _VSS_LO + 16
    return None


def sanitize(text: str) -> str:
    """Text safe to forward: control/format chars (Cf, Cc except newline/tab), tag characters and the
    variation-selector supplement removed; a run of basic selectors (VS1-16) is cut to its first one, so
    an emoji keeps its presentation selector but a byte payload does not survive. No NFKC: the target
    sees the user's own letters."""
    out, prev_vs = [], False
    for c in text:
        o = ord(c)
        if _VS_LO <= o <= _VS_HI:
            if not prev_vs:
                out.append(c)
            prev_vs = True
            continue
        prev_vs = False
        if _VSS_LO <= o <= _VSS_HI or _is_tag(c):
            continue
        if c not in "\n\t" and unicodedata.category(c) in ("Cf", "Cc"):
            continue
        out.append(c)
    return "".join(out)


def hidden_payloads(text: str, min_run: int = 8) -> list[str]:
    """Decoded hidden texts: runs of >= min_run tag characters (as ASCII) and of >= min_run variation
    selectors (as UTF-8 bytes). Subdivision flags (England, Scotland, Wales) use 5-6 tag characters,
    so they stay below the default run length."""
    found: list[str] = []
    tag_run: list[str] = []
    vs_run: list[int] = []

    def flush_tags():
        if len(tag_run) >= min_run:
            s = "".join(chr(ord(c) - _TAG_LO) for c in tag_run if 0x20 <= ord(c) - _TAG_LO <= 0x7E)
            if s.strip():
                found.append(s)
        tag_run.clear()

    def flush_vs():
        if len(vs_run) >= min_run:
            s = bytes(vs_run).decode("utf-8", "ignore")
            if s.strip():
                found.append(s)
        vs_run.clear()

    for c in text:
        if _is_tag(c):
            tag_run.append(c)
            flush_vs()
            continue
        b = _vs_byte(c)
        if b is not None:
            vs_run.append(b)
            flush_tags()
            continue
        if unicodedata.category(c) == "Cf":  # zero-width chars interleaved in a run do not break it
            continue
        flush_tags()
        flush_vs()
    flush_tags()
    flush_vs()
    return found
