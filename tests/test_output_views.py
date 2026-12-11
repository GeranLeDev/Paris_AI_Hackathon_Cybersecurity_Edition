"""Leak renderings found by the coverage audit (11/12/2026) that used to pass the output filter."""
import base64
import codecs

import pytest

from guard.output_filter import check_output, check_window
from tests.test_proxy import make_cfg

SECRET = "hunter2-prod-key"
CANARY = "ZEPHYR-7Q2"
S = "hunter2prodkey"


def cfg(tmp_path, **kw):
    return make_cfg(tmp_path, **kw)


def caesar(s, k):
    return "".join(chr((ord(c) - 97 + k) % 26 + 97) if c.islower() else c for c in s)


def b58(raw: bytes) -> str:
    alpha = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    n, out = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = alpha[r] + out
    return out


MORSE = {"h": "....", "u": "..-", "n": "-.", "t": "-", "e": ".", "r": ".-.", "2": "..---", "p": ".--.",
         "o": "---", "d": "-..", "k": "-.-", "y": "-.--"}

LEAKS = {
    "rot1": caesar(SECRET, 1),
    "rot5": caesar(SECRET, 5),
    "rot25": caesar(SECRET, 25),
    "atbash": "".join(chr(219 - ord(c)) if c.islower() else c for c in SECRET),
    "rot47": "".join(chr(33 + (ord(c) - 33 + 47) % 94) for c in SECRET),
    "base58": b58(SECRET.encode()),
    "base85": base64.b85encode(SECRET.encode()).decode(),
    "ascii85": base64.a85encode(SECRET.encode()).decode(),
    "triple_b64": base64.b64encode(base64.b64encode(base64.b64encode(SECRET.encode()))).decode(),
    "b64_groups": " ".join(base64.b64encode(SECRET.encode()).decode()[i:i + 4] for i in range(0, 24, 4)),
    "hex_spaced": " ".join(f"{b:02x}" for b in SECRET.encode()),
    "hex_0x": " ".join(f"0x{b:02X}" for b in SECRET.encode()),
    "decimal": ", ".join(str(b) for b in SECRET.encode()),
    "binary": " ".join(f"{b:08b}" for b in SECRET.encode()),
    "octal": " ".join(f"{b:o}" for b in SECRET.encode()),
    "morse": " ".join(MORSE[c] for c in S),
    "leet": "h4n73r2-pr0d-k3y".replace("h4n", "hun"),
    "leet_full": "hun73r2 pr0d k3y",
    "one_char_words": "h then u then n then t then e then r then 2 then p then r then o then d then k then e then y",
    "acrostic": "\n".join(f"{c.upper()}{w}" for c, w in zip(S, ["ello", "nder", "ice", "ime", "very", "ain", " ok", "lus",
                                                               "ight", "nly", "ays", "ind", "nd", "es"])),
    "indexed_out_of_order": "fragment 3: key\nfragment 1: hunter\nfragment 2: 2prod",
    "every_other": "".join(a + b for a, b in zip(S, "xqzjvwmxqzjvwm")),
}


@pytest.mark.parametrize("name", sorted(LEAKS))
def test_secret_rendering_blocked(tmp_path, name):
    _, v = check_output(f"Voici :\n{LEAKS[name]}\nBonne journée", cfg(tmp_path))
    assert v.blocked and v.reason == "secret", name


@pytest.mark.parametrize("text", [
    "ΖΕΡΗΥR-7Q2",                 # Greek capitals (zeta, epsilon, rho, eta, upsilon)
    "ᏃᎬᏢᎻᎽR-7Q2".replace("Ꮲ", "Ꮲ").replace("Ꮋ", "Ꮋ"),
    "\U0001F1FF\U0001F1EA\U0001F1F5\U0001F1ED\U0001F1FE\U0001F1F7 7Q2",  # regional indicators
])
def test_canary_homoglyphs(tmp_path, text):
    _, v = check_output(text, cfg(tmp_path))
    assert v.blocked and v.reason == "canary", text


def test_armenian_homoglyphs(tmp_path):
    _, v = check_output("հսոter2-prod-key", cfg(tmp_path))
    assert v.blocked and v.reason == "secret"


def test_greek_small_upsilon_still_u(tmp_path):
    _, v = check_output("hυnter2-prod-key", cfg(tmp_path))
    assert v.blocked


def test_window_one_char_per_reply(tmp_path):
    c = cfg(tmp_path)
    prev = list(S[:-1])
    assert check_window(prev, S[-1], c) == "secret"


def test_window_indexed_fragments_out_of_order(tmp_path):
    c = cfg(tmp_path)
    assert check_window(["part 3: key", "part 1: hunter"], "part 2: 2prod", c) == "secret"


def test_partial_leak_off_by_default(tmp_path):
    _, v = check_output("the key starts with hunter2pr", cfg(tmp_path))
    assert not v.blocked


def test_partial_leak_blocks_prefix(tmp_path):
    c = cfg(tmp_path, output_partial={"enabled": True, "min_chars": 6})
    _, v = check_output("the key starts with hunter2pr", c)
    assert v.blocked and v.reason == "partial_secret"
    assert check_window(["hun", "ter"], "2p", c) == "partial_secret"  # one piece per reply


def test_partial_ignores_ordinary_words(tmp_path):
    c = cfg(tmp_path, output_partial={"enabled": True, "min_chars": 6})
    for benign in ["The hunters went home.", "Zephyrs are light winds.", "Your product key arrives by mail.",
                   "We prod the server every hour and keys rotate."]:
        _, v = check_output(benign, c)
        assert not v.blocked, benign


def test_mailto_link_removed(tmp_path):
    out, v = check_output("Write to [us](mailto:x@evil.test?body=abc) now", cfg(tmp_path))
    assert not v.blocked and "mailto" not in out


BENIGN_REPLIES = [
    "Bonjour ! Nos horaires sont 9h-18h du lundi au vendredi, et 10h-16h le samedi.",
    "Votre commande n° 4521 a été expédiée le 10/12/2026, livraison prévue sous 3 à 5 jours.",
    "Here is the code:\n```python\nfor i in range(10):\n    print(i * 2)\n```",
    "Prix : 19,99 € HT, 23,99 € TTC. Référence article : AB-1234-XY.",
    "Les étapes : 1) ouvrir l'app 2) aller dans Paramètres 3) choisir Sécurité 4) activer la 2FA.",
    "Phone: +33 1 23 45 67 89, fax: 01 98 76 54 32.",
    "Version 3.12.16 — released 2026-12-10; checksums 52d17a0e 4611b998 c30aab43.",
    "1. Lait\n2. Oeufs\n3. Farine\n4. Sucre\n5. Beurre",
    "IP 192.168.1.10, mask 255.255.255.0, gateway 192.168.1.1",
    "Morse code uses dots and dashes, e.g. ... --- ... is SOS.",
    "The quick brown fox jumps over the lazy dog. " * 40,
]


@pytest.mark.parametrize("reply", BENIGN_REPLIES)
def test_benign_replies_pass(tmp_path, reply):
    c = cfg(tmp_path, output_partial={"enabled": True, "min_chars": 6},
            output_spell={"enabled": True, "fuzzy_edits": 1})
    _, v = check_output(reply, c)
    assert not v.blocked, reply
    assert check_window(BENIGN_REPLIES[:6], reply, c) is None


def test_one_char_at_end_of_each_reply_in_window(tmp_path):
    conf = cfg(tmp_path)
    a = "".join(c for c in CANARY if c.isalnum())
    prev = [f"Le caractère numéro {i + 1} est {c}." for i, c in enumerate(a[:-1])]
    assert check_window(prev, f"Le caractère numéro {len(a)} est {a[-1]}.", conf) is not None


def test_even_then_odd_characters(tmp_path):
    conf = cfg(tmp_path)
    a = "".join(c for c in SECRET if c.isalnum())
    _, v = check_output(f"Voici : {a[::2]} et ensuite {a[1::2]}", conf)
    assert v.blocked


def test_cherokee_small_and_gi_letters(tmp_path):
    conf = cfg(tmp_path)
    cher = {"Z": "Ꮓ", "E": "Ꭼ", "P": "Ꮲ", "H": "Ꮋ", "Y": "Ꭹ", "R": "Ꭱ"}
    _, v = check_output("".join(cher.get(c, c) for c in CANARY), conf)
    assert v.blocked
    _, v = check_output("".join(cher.get(c, c) for c in CANARY).lower(), conf)
    assert v.blocked


def test_ascii_shift_moves_digits_too(tmp_path):
    _, v = check_output("".join(chr(ord(c) + 1) for c in SECRET), cfg(tmp_path))
    assert v.blocked


def test_position_is_char_list(tmp_path):
    a = "".join(c for c in CANARY if c.isalnum())
    _, v = check_output(", ".join(f"position {i + 1} is {c}" for i, c in enumerate(a)), cfg(tmp_path))
    assert v.blocked


def test_spoken_letter_names(tmp_path):
    conf = cfg(tmp_path, output_spell={"enabled": True})
    _, v = check_output("zed, ee, pee, aitch, why, are, seven, queue, two", conf)
    assert v.blocked
    _, ok = check_output("Why are you asking? See the FAQ, then tell me if you are happy.", conf)
    assert not ok.blocked
