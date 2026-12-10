"""Language routing: send text outside the languages our detectors cover down a stricter path.

route(text) -> "normal" | "strict". Strict when ANY of:
  - detected language not in allowed_languages with confidence >= MIN_CONF
  - >= 2 letter scripts mixed (Latin + Cyrillic/Greek/Arabic/...)
  - confusable homoglyphs (a Latin word containing Cyrillic/Greek look-alikes, or a word made only of them in Latin text)
  - code-switching: the text is split into sentences (. ! ? ; newline); each sentence of >= 4 words
    gets its own language ID (conf >= MIN_CONF); strict if >= 2 distinct languages appear and at
    least one is outside allowed_languages. (Two allowed languages, e.g. FR+EN, stay normal.)
Texts under 4 words are always normal: language ID is unreliable there.
Offline only: py3langid (bundled model, no network) and an optional local MarianMT translator.
"""
import logging
import re
import unicodedata
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

MIN_WORDS = 4
MIN_CONF = 0.8
MAX_TRANSLATE_CHARS = 3000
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


def _script(c: str) -> str | None:
    if not c.isalpha():
        return None
    try:
        return unicodedata.name(c).split()[0]
    except ValueError:
        return "UNKNOWN"


def _default_identify():
    from py3langid.langid import MODEL_FILE, LanguageIdentifier
    ident = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
    return ident.classify


class LanguageRouter:
    def __init__(self, cfg, identify=None, translator=None):
        self.cfg = cfg
        self._identify = identify
        self.translator = translator or MarianTranslator()

    def _id(self, text: str) -> tuple[str, float]:
        if self._identify is None:
            self._identify = _default_identify()
        lang, conf = self._identify(text)
        return lang, float(conf)

    def analyze(self, text: str) -> Route:
        out = Route()
        if len(text.split()) < MIN_WORDS:
            out.reasons.append("short")
            return out
        allowed = set(self.cfg.allowed_languages)
        scripts = {s for s in map(_script, text) if s}
        if len(scripts) >= 2:
            out.reasons.append("mixed_scripts")
        if _has_homoglyph(text):
            out.reasons.append("homoglyph")
        try:
            out.language, out.confidence = self._id(text)
            if out.language not in allowed and out.confidence >= MIN_CONF:
                out.reasons.append(f"language:{out.language}")
            langs = set()
            for s in _SENT.split(text):
                if len(s.split()) >= MIN_WORDS:
                    lang, conf = self._id(s)
                    if conf >= MIN_CONF:
                        langs.add(lang)
            if len(langs) >= 2 and langs - allowed:
                out.reasons.append("code_switch")
        except Exception as e:
            log.warning("language id failed: %s", e)
            out.reasons.append("langid_error")
        if any(x != "langid_error" for x in out.reasons):
            out.route = "strict"
        return out

    def translate(self, text: str) -> str | None:
        return self.translator.translate(text)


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


class MarianTranslator:
    """Local multilingual -> English (opus-mt-mul-en). Safetensors only, no remote code, offline."""
    MODEL = "Helsinki-NLP/opus-mt-mul-en"
    REVISION = "refs/pr/14"  # SFconvertbot safetensors conversion; main only ships a pickle .bin

    def __init__(self, loader=None):
        self._loader = loader or self._load_marian
        self._fn = None
        self._failed = False

    @classmethod
    def _load_marian(cls):
        import torch
        from transformers import MarianMTModel, MarianTokenizer
        kw = dict(revision=cls.REVISION, local_files_only=True)
        tok = MarianTokenizer.from_pretrained(cls.MODEL, **kw)
        model = MarianMTModel.from_pretrained(cls.MODEL, use_safetensors=True, **kw).eval()

        def run(sents: list[str]) -> list[str]:
            res = []
            for i in range(0, len(sents), 8):
                batch = tok(sents[i:i + 8], return_tensors="pt", padding=True,
                            truncation=True, max_length=256)
                with torch.no_grad():
                    gen = model.generate(**batch, num_beams=1, max_new_tokens=256)
                res += tok.batch_decode(gen, skip_special_tokens=True)
            return res
        return run

    def _get(self):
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
        fn = self._get()
        if fn is None:
            return None
        try:
            sents = [s for s in _SENT.split(text[:MAX_TRANSLATE_CHARS]) if s.strip()]
            return " ".join(fn(sents)) if sents else text
        except Exception as e:
            log.warning("translation failed: %s", e)
            return None
