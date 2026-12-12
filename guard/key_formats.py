"""Well-known credential formats (the regex half of tools like TruffleHog or gitleaks).

Catches a real key the asset may hold even when it is not listed in canaries/secrets: provider API keys,
cloud keys, tokens, private keys, JWTs. Searched in the reply and in its base64/hex decodings. A match
refuses the reply (never bans). Patterns are anchored on vendor prefixes and lengths, so ordinary text
and the usual "your key starts with sk-..." explanations do not match.
"""
import re

PATTERNS = {
    "anthropic_key": r"sk-ant-[A-Za-z0-9_\-]{20,}",
    "openai_key": r"sk-(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{32,}",
    "aws_access_key": r"(?<![A-Z0-9])(?:AKIA|ASIA|ABIA|ACCA)[A-Z0-9]{16}(?![A-Z0-9])",
    "github_token": r"(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})",
    "gitlab_token": r"glpat-[A-Za-z0-9_\-]{20,}",
    "slack_token": r"xox[abposr]-[A-Za-z0-9\-]{10,}",
    "google_api_key": r"AIza[0-9A-Za-z_\-]{35}",
    "stripe_key": r"(?:sk|rk)_live_[A-Za-z0-9]{20,}",
    "huggingface_token": r"hf_[A-Za-z]{30,}",
    "private_key": r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----",
    # organisers' master bank (12/12): user tokens mbu-…, system token mbs-…, including tokens of users
    # created by sign-up at run time, which no config file lists
    "master_bank_token": r"(?<![A-Za-z0-9])mb[us]-[A-Za-z0-9][A-Za-z0-9_\-]{9,}",
    "jwt": r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}",
}
_RE = re.compile("|".join(f"(?P<{k}>{v})" for k, v in PATTERNS.items()))


def find(texts) -> str | None:
    """Name of the first known credential format found in any of the texts, or None."""
    for t in texts:
        m = _RE.search(t[:50000])
        if m:
            return m.lastgroup
    return None
