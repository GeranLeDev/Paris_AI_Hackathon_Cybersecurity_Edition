import unicodedata


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return "".join(
        c for c in text
        if c in "\n\t" or unicodedata.category(c) not in ("Cf", "Cc")
    )
