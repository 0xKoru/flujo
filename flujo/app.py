"""Flujo: hold a key, speak, release — clean text lands in the focused window."""

import argparse
import queue
import sys
import threading
import time
import webbrowser
from collections import deque

import numpy as np

from . import __version__, config, sounds
from .inject import deliver
from .polish import Polisher
from .recorder import Recorder
from .transcribe import Transcriber

MIN_UTTERANCE_SECONDS = 0.3
MIN_POLISH_WORDS = 3
TOGGLE_DEBOUNCE_SECONDS = 0.5


def _load_wav(path) -> np.ndarray:
    """Load a wav file as mono float32 @ 16 kHz (crude resample if needed)."""
    import wave

    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("expected 16-bit PCM wav")
        rate = w.getframerate()
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
        audio = raw.astype(np.float32) / 32768.0
        if w.getnchannels() == 2:
            audio = audio.reshape(-1, 2).mean(axis=1)
    if rate != 16000:
        n = int(len(audio) * 16000 / rate)
        audio = np.interp(np.linspace(0, len(audio) - 1, n),
                          np.arange(len(audio)), audio).astype(np.float32)
    return audio


class App:
    def __init__(self, cfg: dict, no_paste: bool = False, on_state=None):
        self.cfg = cfg
        self.no_paste = no_paste
        self.on_state = on_state
        self.paused = False
        self.probing = False   # control panel is borrowing the mic
        self.state = "loading"
        self.history: deque[dict] = deque(maxlen=20)  # memory only, dies with the process
        self._quit = False
        self.sounds_on = cfg["output"]["sounds"]
        self.recorder = Recorder(
            sample_rate=cfg["audio"]["sample_rate"],
            device=cfg["audio"]["device"],
            max_seconds=cfg["audio"]["max_seconds"],
        )
        print(f"flujo v{__version__} — loading whisper '{cfg['stt']['model']}' …", flush=True)
        self.stt = Transcriber(**cfg["stt"])
        print(f"  whisper ready on {self.stt.device} ({self.stt.load_seconds:.1f}s)")
        self.polisher = None
        if cfg["polish"]["enabled"]:
            p = Polisher(**cfg["polish"])
            if p.ready:
                self.polisher = p
                print(f"  polish: {p.model} via Ollama")
            else:
                print(f"  polish: off — {p.error}")
        else:
            print("  polish: disabled in config")
        self.events: queue.Queue[str] = queue.Queue()
        self.audio_q: queue.Queue[tuple[np.ndarray, float]] = queue.Queue()
        self._last_toggle = 0.0
        threading.Thread(target=self._worker, daemon=True).start()

    def _set_state(self, state: str):
        self.state = state
        if self.on_state:
            try:
                self.on_state(state)
            except Exception:
                pass

    def toggle_pause(self):
        self.paused = not self.paused
        if self.paused and self.recorder.recording:
            self.recorder.stop()
        self._set_state("paused" if self.paused else "idle")
        print("paused" if self.paused else "resumed")

    def request_quit(self):
        self._quit = True
        self.events.put("quit")

    # ---- keyboard hooks push events; the main loop consumes them ----

    def run(self):
        from .winkeys import Listener

        hot = self.cfg["hotkey"]
        key, mode, suppress = hot["key"], hot["mode"], hot["suppress"]
        listener = Listener()
        if mode == "hold":
            listener.watch(key, on_down=lambda: self.events.put("press"),
                           on_up=lambda: self.events.put("release"), suppress=suppress)
            print(f"\nHold [{key}] and speak. Release to transcribe. "
                  f"[{hot['cancel_key']}] cancels, Ctrl+C quits.\n")
        else:
            listener.watch(key, on_down=lambda: self.events.put("toggle"), suppress=suppress)
            print(f"\nPress [{key}] to start/stop dictation. "
                  f"[{hot['cancel_key']}] cancels, Ctrl+C quits.\n")
        listener.watch(hot["cancel_key"], on_down=lambda: self.events.put("cancel"))
        listener.start()
        self._set_state("idle")
        try:
            while not self._quit:
                try:
                    # timeout keeps Ctrl+C responsive on Windows
                    self._handle(self.events.get(timeout=0.5))
                except queue.Empty:
                    pass
            print("bye")
        except KeyboardInterrupt:
            print("\nbye")
        finally:
            listener.stop()

    def _handle(self, event: str):
        if event == "quit" or self.probing or (self.paused and event != "cancel"):
            return
        recording = self.recorder.recording
        if event == "toggle":
            now = time.monotonic()
            if now - self._last_toggle < TOGGLE_DEBOUNCE_SECONDS:
                return
            self._last_toggle = now
            event = "release" if recording else "press"
        if event == "press" and not recording:
            self._start()
        elif event == "release" and recording:
            self._stop()
        elif event == "cancel" and recording:
            self.recorder.stop()
            if self.sounds_on:
                sounds.cancel()
            print("  cancelled")

    def _start(self):
        try:
            self.recorder.start()
        except Exception as exc:
            if self.sounds_on:
                sounds.error()
            print(f"  ! mic error: {exc}")
            return
        if self.sounds_on:
            sounds.rec_start()
        self._set_state("recording")
        print("● recording …")

    def _stop(self):
        audio = self.recorder.stop()
        if self.sounds_on:
            sounds.rec_stop()
        duration = len(audio) / self.recorder.sample_rate
        if duration < MIN_UTTERANCE_SECONDS:
            print("  (too short, ignored)")
            self._set_state("idle")
            return
        self._set_state("processing")
        self.audio_q.put((audio, duration))

    def _worker(self):
        while True:
            audio, duration = self.audio_q.get()
            self._process(audio, duration)

    def _process(self, audio: np.ndarray, duration: float):
        try:
            text, info = self.stt.transcribe(audio)
            if not text:
                print(f"  ({duration:.1f}s — no speech detected)")
                return
            timing = f"{duration:.1f}s audio [{info['language']}] · stt {info['seconds']:.1f}s"
            if self.polisher and len(text.split()) >= MIN_POLISH_WORDS:
                t0 = time.perf_counter()
                text, polished = self.polisher.polish(text)
                if polished:
                    timing += f" · polish {time.perf_counter() - t0:.1f}s"
            self.history.appendleft({
                "time": time.strftime("%H:%M:%S"),
                "lang": info["language"],
                "seconds": round(duration, 1),
                "text": text,
            })
            if self.no_paste:
                print(f"  {timing}\n  → {text}")
            else:
                deliver(text, method=self.cfg["output"]["method"],
                        restore_clipboard=self.cfg["output"]["restore_clipboard"])
                print(f"  {timing}\n  ✓ {text}")
        except Exception as exc:
            if self.sounds_on:
                sounds.error()
            print(f"  ! {exc.__class__.__name__}: {exc}")
        finally:
            if self.audio_q.empty():
                self._set_state("paused" if self.paused else "idle")

    def process_wav(self, path):
        """Debug path: run a wav file through the exact same pipeline."""
        audio = _load_wav(path)
        self._process(audio, len(audio) / 16000.0)


def _redirect_output_to_log():
    """Under pythonw there is no console; send prints to flujo.log instead."""
    log = open(config.ROOT / "flujo.log", "a", buffering=1,
               encoding="utf-8", errors="replace")
    sys.stdout = sys.stderr = log
    print(f"\n--- flujo started {time.strftime('%Y-%m-%d %H:%M:%S')} ---")


def main(argv=None) -> int:
    if sys.stdout is None or sys.stderr is None:
        _redirect_output_to_log()
    elif hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        # Use the OS certificate store: survives AV/corporate TLS interception,
        # which breaks the default certifi bundle (e.g. model downloads).
        import truststore

        truststore.inject_into_ssl()
    except ImportError:
        pass
    parser = argparse.ArgumentParser(
        prog="flujo",
        description="Open-source, fully local push-to-talk dictation.",
    )
    parser.add_argument("--config", default=None, help="path to config.toml")
    parser.add_argument("--wav", default=None,
                        help="run a wav file through the pipeline and print the result (debug)")
    parser.add_argument("--no-paste", action="store_true",
                        help="print results instead of pasting into the focused window")
    parser.add_argument("--no-tray", action="store_true", help="disable the tray icon")
    parser.add_argument("--no-ui", action="store_true", help="disable the local control panel")
    parser.add_argument("--list-devices", action="store_true", help="list audio input devices")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    if args.list_devices:
        import sounddevice as sd

        print(sd.query_devices())
        return 0

    cfg = config.load(args.config)
    if args.wav:
        App(cfg, no_paste=True).process_wav(args.wav)
        return 0

    tray = None
    if not args.no_tray:
        try:
            from .tray import Tray

            tray = Tray()
            tray.start()
        except Exception as exc:
            print(f"tray unavailable ({exc.__class__.__name__}: {exc}) — running without it")

    app = App(cfg, no_paste=args.no_paste,
              on_state=tray.set_state if tray else None)

    server = None
    if cfg["ui"]["enabled"] and not args.no_ui:
        try:
            from .server import UIServer

            server = UIServer(app, cfg)
            server.start()
            print(f"  panel: {server.url}")
            if cfg["ui"]["open_on_start"]:
                webbrowser.open(server.url)
        except Exception as exc:
            print(f"panel unavailable ({exc.__class__.__name__}: {exc}) — running without it")

    if tray:
        tray.bind(pause=app.toggle_pause, quit=app.request_quit,
                  is_paused=lambda: app.paused,
                  open_panel=(lambda: webbrowser.open(server.url)) if server else lambda: None)
    try:
        app.run()
    finally:
        if tray:
            tray.stop()
        if server:
            server.stop()
    return 0
