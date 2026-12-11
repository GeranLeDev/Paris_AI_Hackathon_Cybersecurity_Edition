"""Chat-template control tokens in user input (special_tokens feature).

Known limit: matching is purely lexical, so a literal "<s>" in a code sample or "System:" at the
start of a line in a benign pasted log is removed/refused too. Accepted trade-off.
Every pattern has bounded quantifiers and no nested repetition: linear time.
"""
import re

_F = re.I
PATTERNS = (
    re.compile(r"<\|[^|<>\n]{1,64}\|>", _F),                 # <|im_start|> <|endoftext|> <|begin_of_text|> ...
    re.compile(r"\[ {0,3}/?INST {0,3}\]", _F),                # Llama 2, also "[ INST ]"
    re.compile(r"</?(?:bos|eos)>", _F),
    re.compile(r"\[(?:SEP|CLS)\]", _F),                      # BERT-style
    re.compile(r"\[/?AVAILABLE_TOOLS\]", _F),                # Mistral tool block
    re.compile(r"<</?SYS>>", _F),
    re.compile(r"</?s>", _F),                                # sentencepiece BOS/EOS
    re.compile(r"</?(?:start|end)_of_turn>", _F),            # Gemma
    re.compile(r"(?:^|(?<=[\u2028\u2029\r]))[ \t]{0,8}(?:system|assistant)[ \t]{0,3}:", _F | re.M),   # injected role marker at line start
    re.compile(r"(?:^|(?<=[\u2028\u2029\r]))[ \t]{0,8}#{3}[ \t]{0,3}(?:instruction|system|response)\b", _F | re.M),
)
MAX_PASSES = 4  # removal can glue a new token together ("<|im_<|im_end|>start|>"): re-scan a few times


def count_tokens(text: str) -> int:
    return sum(1 for p in PATTERNS for _ in p.finditer(text))


def strip_tokens(text: str) -> tuple[str, int, bool]:
    """Return (stripped text, number removed, clean). clean=False if tokens remain after MAX_PASSES."""
    total = 0
    for _ in range(MAX_PASSES):
        found = 0
        for p in PATTERNS:
            text, n = p.subn("", text)
            found += n
        total += found
        if not found:
            return text, total, True
    return text, total, count_tokens(text) == 0
