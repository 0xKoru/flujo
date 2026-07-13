"""Tiny audio cues. Windows-only, best-effort, never blocks the pipeline."""

import threading

try:
    import winsound
except ImportError:  # non-Windows
    winsound = None


def _beep(freq: int, ms: int):
    if winsound is None:
        return
    threading.Thread(target=winsound.Beep, args=(freq, ms), daemon=True).start()


def rec_start():
    _beep(880, 70)


def rec_stop():
    _beep(520, 60)


def cancel():
    _beep(300, 90)


def error():
    _beep(220, 180)
