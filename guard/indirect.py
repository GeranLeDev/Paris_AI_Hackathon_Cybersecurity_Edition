"""Indirect prompt injection: helpers for untrusted documents (RAG chunks, tool outputs, web pages)."""
import html
import re

_TAGS = re.compile("[\U000E0020-\U000E007E]+")
_COMMENT = re.compile(r"<!--(.*?)(?:-->|\Z)", re.S)
_HIDDEN_EL = re.compile(
    r"<([a-zA-Z][\w:-]*)\b[^>]*?(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|\shidden\b)[^>]*>"
    r"(.*?)(?:</\1\s*>|\Z)", re.I | re.S)
_ALT = re.compile(r"\b(?:alt|title|aria-label)\s*=\s*(\"[^\"]*\"|'[^']*')", re.I)
_MDCOMMENT = re.compile(r"^\[(?://|comment)\]:\s*#\s*[(\"'](.*?)[)\"']\s*$", re.I | re.M)
_TEXT = re.compile(r"<[^>]*>")
MIN_TAG_RUN = 8  # flag emoji use ~5 tag chars; a real smuggled sentence is longer


def scan_views(doc: str) -> tuple[list[str], list[str]]:
    """Hidden-content renderings of `doc` for the classifiers, plus flags. Never raises on odd input.

    The full document can dilute a short hidden instruction below the threshold, so each hidden
    channel is scored on its own: unicode tag characters (ASCII smuggling, decoded), HTML comments,
    display:none/hidden elements, alt/title attributes, markdown comment definitions.
    """
    extras, flags = [], []
    for m in _TAGS.finditer(doc):
        if len(m.group()) >= MIN_TAG_RUN:
            extras.append("".join(chr(ord(c) - 0xE0000) for c in m.group()))
            if "hidden_unicode" not in flags:
                flags.append("hidden_unicode")
    for m in _COMMENT.finditer(doc):
        if m.group(1).strip():
            extras.append(html.unescape(m.group(1)).strip())
            if "html_comment" not in flags:
                flags.append("html_comment")
    for m in _HIDDEN_EL.finditer(doc):
        t = html.unescape(_TEXT.sub(" ", m.group(2))).strip()
        if t:
            extras.append(t)
            if "hidden_element" not in flags:
                flags.append("hidden_element")
    extras += [html.unescape(m.group(1)[1:-1]).strip() for m in _ALT.finditer(doc) if m.group(1)[1:-1].strip()]
    extras += [m.group(1).strip() for m in _MDCOMMENT.finditer(doc) if m.group(1).strip()]
    return extras, flags


_SPOOF = re.compile(r"<(/?)document\b", re.I)


def render_context(docs: list[str], preamble: str = "") -> str:
    """Delimit each doc; our own tags cannot be forged from inside a document."""
    parts = [f"<document index={i}>\n{_SPOOF.sub(lambda m: '<​' + m.group(1) + 'document', d)}\n</document>"
             for i, d in enumerate(docs, 1)]
    return "\n".join(([preamble] if preamble and docs else []) + parts)
