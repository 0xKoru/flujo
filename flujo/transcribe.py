"""Local speech-to-text via faster-whisper (CTranslate2)."""

import os
import time
from pathlib import Path

# Whole-utterance hallucinations Whisper emits on silence/noise.
_JUNK = {
    "you",
    "bye.",
    "thank you.",
    "thanks for watching!",
    "thank you for watching!",
    "gracias.",
    "gracias por ver.",
    "¡gracias por ver!",
    "subtítulos realizados por la comunidad de amara.org",
    "subtitulado por la comunidad de amara.org",
}


def _add_nvidia_dll_dirs():
    """If the nvidia-cublas/cudnn pip wheels are installed, expose their DLLs (Windows).

    ctranslate2 resolves cublas/cudnn with plain LoadLibrary, which searches PATH,
    so add_dll_directory alone is not enough.
    """
    try:
        import nvidia

        for pkg_dir in Path(list(nvidia.__path__)[0]).iterdir():
            bin_dir = pkg_dir / "bin"
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


class Transcriber:
    def __init__(self, model="small", device="auto", compute_type="auto",
                 language="", beam_size=1):
        from faster_whisper import WhisperModel  # deferred: heavy import

        self.language = language or None
        self.beam_size = beam_size
        self.model = None
        self.device = None
        t0 = time.perf_counter()
        if device in ("auto", "cuda"):
            _add_nvidia_dll_dirs()
            try:
                self.model = WhisperModel(
                    model, device="cuda",
                    compute_type="float16" if compute_type == "auto" else compute_type,
                )
                self.device = "cuda"
            except Exception:
                if device == "cuda":
                    raise
        if self.model is None:
            self.model = WhisperModel(
                model, device="cpu",
                compute_type="int8" if compute_type == "auto" else compute_type,
            )
            self.device = "cpu"
        self.load_seconds = time.perf_counter() - t0

    def transcribe(self, audio) -> tuple[str, dict]:
        """audio: mono float32 numpy array at 16 kHz. Returns (text, info)."""
        t0 = time.perf_counter()
        segments, info = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=self.beam_size,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 300},
            condition_on_previous_text=False,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        if text.strip(" .¡!¿?").lower() in _JUNK:
            text = ""
        return text, {
            "language": info.language,
            "seconds": time.perf_counter() - t0,
        }
