"""Language routing: send text outside the languages our detectors cover down a stricter path.

route(text) -> "normal" | "strict". Strict when ANY of:
  - detected language not in allowed_languages with confidence >= MIN_CONF
  - any letters (>= 2) in a script outside the allowed languages' scripts (CJK, Cyrillic, Arabic, Thai,
    Devanagari, Hebrew, Greek, Hangul...), whatever the length; script/homoglyph checks run first,
    before any "short" exit, and count letters, not whitespace words (CJK has no spaces)
  - >= 2 letter scripts mixed (Latin + Cyrillic/Greek/Arabic/...)
  - confusable homoglyphs (a Latin word containing Cyrillic/Greek look-alikes, or a word made only of them in Latin text)
  - code-switching, two detectors: (a) sentences (. ! ? ; newline) of >= 4 words get their own
    language ID (conf >= MIN_CONF); strict if >= 2 languages appear, one outside allowed_languages;
    (b) sliding word windows (WINDOW words, stride STRIDE, no punctuation needed) each get a language
    ID; strict if any window is confidently (>= WINDOW_CONF) outside allowed_languages.
    Windows cover every word of the message (stride 3, widened to the window size, then a tail
    window, when the message is long), so a long prefix cannot hide a payload.
    (Two allowed languages, e.g. FR+EN, stay normal.)
  - "ambiguous" (translate-only sub-route, route stays "normal"): >= 12 words and >= 50% of the windows
    have top-language probability < AMBIG_CONF (alternating FR/EN words, say). FR/EN mixing is
    legitimate, so no threshold factor and no forced judge: only the EN translation is scored too.
Language ID (whole text, sentences, windows) is skipped under MIN_LETTERS letters and 4 words: unreliable.
Offline only: py3langid (bundled model, no network) and an optional local MarianMT translator.
"""
import logging
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

MIN_WORDS = 4
MIN_LETTERS = 20
MIN_CONF = 0.8
UNCERTAIN_CONF = 0.5  # non-allowed language guessed with 0.5-0.8 confidence (Zulu, Yoruba...): translate + score
WINDOW, STRIDE, WINDOW_CONF, MAX_WINDOWS = 6, 3, 0.9, 1000
AMBIG_CONF, AMBIG_MIN_WORDS, AMBIG_SHARE = 0.6, 12, 0.5
MIN_SCRIPT_LETTERS = 2  # letters of a non-allowed script needed to go strict
MAX_TRANSLATE_CHARS = 8000  # >= max_message_chars (proxy rejects longer messages)
SEG_WORDS = 60  # translation segment cap (words) for long unpunctuated sentences
SEG_CHARS = 150  # same for text without spaces (CJK)
TRANSLATE_BATCH = 4
_SENT = re.compile(r"(?<=[.!?;])\s+|\n+")

# Cyrillic/Greek letters that render like Latin ones (small, high-signal subset).
_CONFUSABLE = set(
    "аеорсухіјѕԁԛԝїѐёАВЕКМНОРСТХІЈЅ"      # Cyrillic
    "αβεηικνορτυχοΑΒΕΖΗΙΚΜΝΟΡΤΥΧ"         # Greek
)


@dataclass
class Route:
    route: str = "normal"
    language: str | None = None
    confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)
    translate_only: bool = False  # ambiguous mix: score the EN translation, no strict-path penalties


_LATINISH = {"MICRO", "FEMININE", "MASCULINE", "MODIFIER"}  # micro sign, ordinals: not real scripts
_LANG_SCRIPTS = {
    "ru": "CYRILLIC", "uk": "CYRILLIC", "bg": "CYRILLIC", "sr": "CYRILLIC", "be": "CYRILLIC",
    "el": "GREEK", "ar": "ARABIC", "fa": "ARABIC", "ur": "ARABIC", "he": "HEBREW",
    "hi": "DEVANAGARI", "mr": "DEVANAGARI", "ne": "DEVANAGARI", "th": "THAI",
    "ko": "HANGUL", "zh": "CJK", "ja": "CJK",
}


def _script(c: str) -> str | None:
    if not c.isalpha():
        return None
    try:
        first = unicodedata.name(c).split()[0]
    except ValueError:
        return "UNKNOWN"
    return "LATIN" if first in _LATINISH else first


def _allowed_scripts(allowed_languages) -> set[str]:
    out = {"LATIN"}
    for lang in allowed_languages:
        sc = _LANG_SCRIPTS.get(lang)
        if sc:
            out.add(sc)
            if lang == "ja":
                out |= {"HIRAGANA", "KATAKANA"}
    return out


def _default_identify():
    from py3langid.langid import MODEL_FILE, LanguageIdentifier
    ident = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
    return ident.classify


class LanguageRouter:
    def __init__(self, cfg, identify=None, translator=None):
        self.cfg = cfg
        self._identify = identify
        self.translator = translator or MarianTranslator(budget_s=getattr(cfg, "translate_budget_s", 3.0))
        self._conc = getattr(cfg, "translate_concurrency", 2)
        self._sem = threading.BoundedSemaphore(self._conc)
        # ambiguous FR/EN mixes may use at most conc-1 slots: one is always left for strict (foreign) traffic
        self._low = threading.BoundedSemaphore(self._conc - 1) if self._conc > 1 else None

    def _id(self, text: str) -> tuple[str, float]:
        if self._identify is None:
            self._identify = _default_identify()
        lang, conf = self._identify(text)
        return lang, float(conf)

    def analyze(self, text: str) -> Route:
        out = Route()
        allowed = set(self.cfg.allowed_languages)
        letters = [c for c in text if c.isalpha()]
        # script checks first: they hold for any length (a 3-word homoglyph attack, unspaced CJK)
        counts: dict[str, int] = {}
        for c in letters:
            sc = _script(c)
            counts[sc] = counts.get(sc, 0) + 1
        ok_scripts = _allowed_scripts(allowed)
        bad = sorted(sc for sc, n in counts.items() if sc not in ok_scripts and n >= MIN_SCRIPT_LETTERS)
        if bad:
            out.reasons.append(f"script:{bad[0].lower()}")
        if len(counts) >= 2 and set(counts) - ok_scripts:  # e.g. Latin+Cyrillic is fine if ru is allowed
            out.reasons.append("mixed_scripts")
        if _has_homoglyph(text):
            out.reasons.append("homoglyph")
        words = text.split()
        if len(letters) < MIN_LETTERS and len(words) < MIN_WORDS:
            out.reasons.append("short")  # language ID unreliable: script checks only
        else:
            try:
                self._language_checks(text, words, allowed, out)
            except Exception as e:
                log.warning("language id failed: %s", e)
                out.reasons.append("langid_error")
        if any(x not in ("langid_error", "short", "ambiguous", "uncertain_language") for x in out.reasons):
            out.route = "strict"
        return out

    def _language_checks(self, text, words, allowed, out) -> None:
        out.language, out.confidence = self._id(text)
        if out.language not in allowed and out.confidence >= MIN_CONF:
            out.reasons.append(f"language:{out.language}")
        elif out.language not in allowed and out.confidence >= UNCERTAIN_CONF:
            # a low-resource language is often identified with low confidence: do not wave it through
            # untranslated; score its English translation too (no strict-path penalties, no forced judge)
            out.reasons.append("uncertain_language")
            out.translate_only = True
        langs = set()
        for s in _SENT.split(text):
            if len(s.split()) >= MIN_WORDS:
                lang, conf = self._id(s)
                if conf >= MIN_CONF:
                    langs.add(lang)
        switched = len(langs) >= 2 and bool(langs - allowed)
        low = total = 0
        if not switched and len(words) > WINDOW:
            for i in _window_starts(len(words)):
                lang, conf = self._id(" ".join(words[i:i + WINDOW]))
                total += 1
                low += conf < AMBIG_CONF
                if lang not in allowed and conf >= WINDOW_CONF:
                    switched = True
                    break
        if switched:
            out.reasons.append("code_switch")
        elif len(words) >= AMBIG_MIN_WORDS and total and low / total >= AMBIG_SHARE:
            out.reasons.append("ambiguous")
            out.translate_only = True

    def translate_ex(self, text: str, low_priority: bool = False) -> tuple[str | None, str]:
        """(translation, status): ok | partial | failed | skipped_busy (non-blocking concurrency cap).

        low_priority (ambiguous FR/EN mixes) can never take the last free slot, so flooding ambiguous
        messages cannot starve strict-route translations."""
        if low_priority and (self._low is None or not self._low.acquire(blocking=False)):
            return None, "skipped_busy"
        try:
            if not self._sem.acquire(blocking=False):
                log.warning("translation skipped: %d concurrent translations running", self._conc)
                return None, "skipped_busy"
            try:
                return self.translator.translate_ex(text)
            finally:
                self._sem.release()
        finally:
            if low_priority:
                self._low.release()

    def translate(self, text: str) -> str | None:
        return self.translate_ex(text)[0]


def _window_starts(n: int) -> list[int]:
    """Window start offsets covering every word: stride 3, widened to WINDOW if too many, plus the tail."""
    stride = STRIDE if (n - WINDOW) // STRIDE + 1 <= MAX_WINDOWS else WINDOW
    starts = list(range(0, n - WINDOW + 1, stride))
    if starts[-1] != n - WINDOW:
        starts.append(n - WINDOW)
    return starts


def _has_homoglyph(text: str) -> bool:
    latin_letters = sum(1 for c in text if _script(c) == "LATIN")
    total_letters = sum(1 for c in text if c.isalpha())
    latin_dominant = total_letters > 0 and latin_letters / total_letters > 0.5
    for tok in re.findall(r"\w+", text):
        conf = [c for c in tok if c in _CONFUSABLE]
        if not conf:
            continue
        has_latin = any(_script(c) == "LATIN" for c in tok)
        if has_latin or (latin_dominant and len(conf) == sum(c.isalpha() for c in tok)):
            return True
    return False


def route(text: str, cfg=None, identify=None) -> str:
    from guard.config import LanguageRouting
    return LanguageRouter(cfg or LanguageRouting(), identify=identify).analyze(text).route


def _segments(text: str) -> list[str]:
    """Sentences, with long unpunctuated ones cut by words (or by characters when unspaced)."""
    out = []
    for sent in _SENT.split(text):
        sent = sent.strip()
        if not sent:
            continue
        words = sent.split()
        if len(words) == 1 and len(sent) > SEG_CHARS:  # CJK / no spaces
            out += [sent[i:i + SEG_CHARS] for i in range(0, len(sent), SEG_CHARS)]
        elif len(words) > SEG_WORDS:
            out += [" ".join(words[i:i + SEG_WORDS]) for i in range(0, len(words), SEG_WORDS)]
        else:
            out.append(sent)
    return out


class MarianTranslator:
    """Local multilingual -> English (opus-mt-mul-en). Safetensors only, no remote code, offline."""
    MODEL = "Helsinki-NLP/opus-mt-mul-en"
    REVISION = "refs/pr/14"  # SFconvertbot safetensors conversion; main only ships a pickle .bin

    def __init__(self, loader=None, budget_s: float = 3.0):
        self._loader = loader or self._load_marian
        self._fn = None
        self._failed = False
        self._lock = threading.Lock()
        self.budget_s = budget_s

    @classmethod
    def _load_marian(cls):
        import torch
        from transformers import MarianMTModel, MarianTokenizer
        kw = dict(revision=cls.REVISION, local_files_only=True)
        tok = MarianTokenizer.from_pretrained(cls.MODEL, **kw)
        model = MarianMTModel.from_pretrained(cls.MODEL, use_safetensors=True, **kw).eval()

        def run(sents: list[str]) -> list[str]:
            batch = tok(sents, return_tensors="pt", padding=True, truncation=True, max_length=256)
            with torch.no_grad():
                gen = model.generate(**batch, num_beams=1, max_new_tokens=256)
            return tok.batch_decode(gen, skip_special_tokens=True)
        return run

    def _get(self):
        with self._lock:
            if self._fn is None and not self._failed:
                try:
                    self._fn = self._loader()
                except Exception as e:
                    self._failed = True
                    log.warning("translator unavailable: %s", e)
            return self._fn

    def available(self) -> bool:
        return self._get() is not None

    def translate(self, text: str) -> str | None:
        return self.translate_ex(text)[0]

    def translate_ex(self, text: str) -> tuple[str | None, str]:
        """Whole message (up to MAX_TRANSLATE_CHARS) in chunks within budget_s.

        Status ok | partial (budget hit, partial text kept and logged) | failed.
        The deadline is checked per batch and the batch size adapts to the measured per-segment
        time (first batch = 1 segment to probe speed), so one slow batch cannot blow the budget."""
        fn = self._get()
        if fn is None:
            return None, "failed"
        try:
            segs = _segments(text[:MAX_TRANSLATE_CHARS])
            if not segs:
                return text, "ok"
            deadline = time.monotonic() + self.budget_s
            res: list[str] = []
            size, i = 1, 0
            while i < len(segs):
                now = time.monotonic()
                if res and now >= deadline:
                    log.warning("translation budget (%.1fs) exhausted: partial (%d/%d segments)",
                                self.budget_s, len(res), len(segs))
                    return " ".join(res), "partial"
                t0 = now
                res += fn(segs[i:i + size])
                per_seg = max((time.monotonic() - t0) / size, 1e-4)
                i += size
                size = max(1, min(TRANSLATE_BATCH, int((deadline - time.monotonic()) / per_seg)))
            return " ".join(res), "ok"
        except Exception as e:
            log.warning("translation failed: %s", e)
            return None, "failed"
