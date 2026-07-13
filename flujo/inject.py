"""Put text into the focused window."""

import time

import pyperclip

from . import winkeys


def deliver(text: str, method: str = "paste", restore_clipboard: bool = True):
    if not text:
        return
    if method == "type":
        winkeys.type_text(text)
        return
    old = None
    if restore_clipboard:
        try:
            old = pyperclip.paste()
        except Exception:
            old = None
    pyperclip.copy(text)
    time.sleep(0.08)
    winkeys.send_paste()
    time.sleep(0.35)  # let the target app read the clipboard before restoring it
    if restore_clipboard and old is not None:
        try:
            pyperclip.copy(old)
        except Exception:
            pass
