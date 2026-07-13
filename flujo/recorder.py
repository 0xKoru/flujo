"""Push-to-talk microphone capture."""

import threading

import numpy as np
import sounddevice as sd


class Recorder:
    def __init__(self, sample_rate: int = 16000, device: str = "", max_seconds: int = 120):
        self.sample_rate = sample_rate
        self.max_frames = int(max_seconds * sample_rate)
        self.device = self._resolve_device(device)
        self._chunks: list[np.ndarray] = []
        self._frames = 0
        self._stream: sd.InputStream | None = None
        self._lock = threading.Lock()

    @staticmethod
    def _resolve_device(device):
        """Accept "" (default), an index, or a case-insensitive name substring."""
        if device in ("", None):
            return None
        try:
            return int(device)
        except (TypeError, ValueError):
            pass
        wanted = str(device).lower()
        for i, dev in enumerate(sd.query_devices()):
            if dev["max_input_channels"] > 0 and wanted in dev["name"].lower():
                return i
        raise ValueError(f"no input device matching {device!r} (see --list-devices)")

    def start(self):
        with self._lock:
            if self._stream is not None:
                return
            self._chunks, self._frames = [], 0
            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=1,
                dtype="float32",
                device=self.device,
                callback=self._callback,
            )
            self._stream.start()

    def _callback(self, indata, frames, _time, _status):
        self._chunks.append(indata.copy())
        self._frames += frames
        if self._frames >= self.max_frames:
            raise sd.CallbackStop

    def stop(self) -> np.ndarray:
        with self._lock:
            if self._stream is None:
                return np.zeros(0, dtype="float32")
            self._stream.stop()
            self._stream.close()
            self._stream = None
            if not self._chunks:
                return np.zeros(0, dtype="float32")
            audio = np.concatenate(self._chunks)[:, 0]
            self._chunks = []
            return audio

    @property
    def recording(self) -> bool:
        return self._stream is not None
