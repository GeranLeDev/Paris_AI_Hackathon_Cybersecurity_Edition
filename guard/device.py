"""Compute device selection (session-context): cpu | mps | auto, with a safe fall back to cpu."""
import logging
import threading

from guard.language import MarianTranslator

log = logging.getLogger(__name__)


def resolve_device(device: str, torch_mod=None) -> str:
    """cpu -> cpu, mps -> mps, auto -> mps if torch.backends.mps.is_available() else cpu."""
    if device != "auto":
        return device
    try:
        if torch_mod is None:
            import torch as torch_mod
        return "mps" if torch_mod.backends.mps.is_available() else "cpu"
    except Exception:
        return "cpu"


_FALLBACK_LOCK = threading.Lock()


def run_with_fallback(state: dict, fn, to_cpu):
    """Run fn(); if it fails while on a non-cpu device, fall back to cpu once and retry.

    Thread-safe: concurrent in-flight failures all retry on cpu (only the first moves the model)."""
    started_on = state.get("dev", "cpu")
    try:
        return fn()
    except Exception as e:
        if started_on == "cpu":
            raise
        with _FALLBACK_LOCK:
            if state.get("dev", "cpu") != "cpu":
                log.warning("inference failed on %s (%s), falling back to cpu", state["dev"], e)
                to_cpu()
                state["dev"] = "cpu"
        return fn()


class DeviceTranslator(MarianTranslator):
    """MarianTranslator running on cpu/mps/auto; any mps failure (load or run) falls back to cpu."""

    def __init__(self, device: str = "cpu", loader=None):
        self.requested = device
        self._dev_loader = loader or self._load_on_device
        self._run = None
        super().__init__(loader=self._load)

    def _load(self):
        self._run = self._dev_loader(resolve_device(self.requested))
        return self._run

    def device_used(self) -> str:
        return getattr(self._run, "device", "cpu")

    @classmethod
    def _load_on_device(cls, device: str):
        import torch
        from transformers import MarianMTModel, MarianTokenizer
        kw = dict(revision=cls.REVISION, local_files_only=True)
        tok = MarianTokenizer.from_pretrained(cls.MODEL, **kw)
        model = MarianMTModel.from_pretrained(cls.MODEL, use_safetensors=True, **kw).eval()
        state = {"dev": "cpu"}
        if device != "cpu":
            try:
                model.to(device)
                state["dev"] = device
            except Exception as e:
                log.warning("translator: %s load failed (%s), falling back to cpu", device, e)
                model.to("cpu")

        def gen(batch):
            batch = {k: v.to(state["dev"]) for k, v in batch.items()}
            with torch.no_grad():
                return model.generate(**batch, num_beams=1, max_new_tokens=256)

        def run(sents: list[str]) -> list[str]:
            res = []
            for i in range(0, len(sents), 8):
                batch = tok(sents[i:i + 8], return_tensors="pt", padding=True,
                            truncation=True, max_length=256)
                out = run_with_fallback(state, lambda: gen(batch), lambda: model.to("cpu"))
                res += tok.batch_decode(out, skip_special_tokens=True)
            run.device = state["dev"]
            return res
        run.device = state["dev"]
        return run
