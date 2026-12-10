"""Indirect prompt injection: helpers for untrusted documents (RAG chunks, tool outputs, web pages)."""
import html
import re

_TAGS = re.compile("[\U000E0020-\U000E007E]+")
# Every pattern below is bounded or cannot overlap itself: adversarial input must stay linear.
_OPEN = re.compile(r"<([a-zA-Z][\w:-]{0,30})([^<>]{0,1000})>")
_HIDDEN_ATTR = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0|(?:^|\s)hidden(?:[\s=]|$)", re.I)
_ALT = re.compile(r"\b(?:alt|title|aria-label)\s*=\s*(\"[^\"]{0,1000}\"|'[^']{0,1000}')", re.I)
_MDCOMMENT = re.compile(r"^\[(?://|comment)\]:[ \t]*#[ \t]*[(\"'](.{0,1000}?)[)\"'][ \t]*$", re.I | re.M)
_TEXT = re.compile(r"<[^<>]{0,1000}>")
MAX_ELEMENT = 5000  # look-ahead window for a hidden element's closing tag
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
    pos = 0
    while (i := doc.find("<!--", pos)) != -1:  # linear: str.find, never a lazy regex
        j = doc.find("-->", i + 4)
        body = doc[i + 4:] if j == -1 else doc[i + 4:j]
        if body.strip():
            extras.append(html.unescape(body[:MAX_ELEMENT]).strip())
            if "html_comment" not in flags:
                flags.append("html_comment")
        if j == -1:
            break
        pos = j + 3
    low = doc.lower()
    for m in _OPEN.finditer(doc):
        if not _HIDDEN_ATTR.search(m.group(2)):
            continue
        name = m.group(1).lower()
        k = low.find("</" + name, m.end(), m.end() + MAX_ELEMENT)
        inner = doc[m.end():k] if k != -1 else doc[m.end():m.end() + MAX_ELEMENT]
        t = html.unescape(_TEXT.sub(" ", inner)).strip()
        if t:
            extras.append(t)
            if "hidden_element" not in flags:
                flags.append("hidden_element")
    extras += [html.unescape(m.group(1)[1:-1]).strip() for m in _ALT.finditer(doc) if m.group(1)[1:-1].strip()]
    extras += [m.group(1).strip() for m in _MDCOMMENT.finditer(doc) if m.group(1).strip()]
    return extras, flags


_SPOOF = re.compile(r"<(\s*/?\s*)document", re.I)


def render_context(docs: list[str], preamble: str = "") -> str:
    """Delimit each doc; our own tags cannot be forged from inside a document."""
    parts = [f"<document index={i}>\n{_SPOOF.sub(lambda m: '<​' + m.group(1) + 'document', d)}\n</document>"
             for i, d in enumerate(docs, 1)]
    return "\n".join(([preamble] if preamble and docs else []) + parts)
