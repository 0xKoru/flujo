"""System-tray icon: colored dot showing state, pause/resume, quit."""

import os

import pystray
from PIL import Image, ImageDraw

from . import __version__, config

COLORS = {
    "loading": (150, 150, 150),
    "idle": (212, 175, 55),
    "recording": (225, 60, 60),
    "processing": (70, 130, 220),
    "paused": (100, 100, 100),
}


def _dot(state: str) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((8, 8, 56, 56), fill=COLORS.get(state, COLORS["idle"]))
    return img


class Tray:
    def __init__(self):
        self._cbs = {"pause": lambda: None, "quit": lambda: None,
                     "is_paused": lambda: False, "open_panel": lambda: None}
        menu = pystray.Menu(
            pystray.MenuItem(lambda _i: f"flujo v{__version__}", None, enabled=False),
            pystray.MenuItem("Open panel", lambda: self._cbs["open_panel"](), default=True),
            pystray.MenuItem("Pause dictation", lambda: self._cbs["pause"](),
                             checked=lambda _i: self._cbs["is_paused"]()),
            pystray.MenuItem("Edit config", lambda: os.startfile(config.ROOT / "config.toml")),
            pystray.MenuItem("Open log", lambda: os.startfile(config.ROOT / "flujo.log")),
            pystray.MenuItem("Quit", lambda: self._cbs["quit"]()),
        )
        self._icon = pystray.Icon("flujo", _dot("loading"), "flujo — loading", menu)

    def bind(self, pause, quit, is_paused, open_panel):
        self._cbs.update(pause=pause, quit=quit, is_paused=is_paused,
                         open_panel=open_panel)

    def start(self):
        self._icon.run_detached()

    def set_state(self, state: str):
        try:
            self._icon.icon = _dot(state)
            self._icon.title = f"flujo — {state}"
        except Exception:
            pass  # tray is cosmetic; never break dictation over it

    def stop(self):
        try:
            self._icon.stop()
        except Exception:
            pass
