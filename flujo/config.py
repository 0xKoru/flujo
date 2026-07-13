"""Config loading: config.toml in the repo root, merged over built-in defaults."""

import copy
import sys
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "hotkey": {
        "key": "right ctrl",   # single key; hold it to record
        "mode": "hold",        # "hold" (push-to-talk) or "toggle" (press to start/stop)
        "cancel_key": "esc",   # cancels an in-progress recording
        "suppress": False,     # swallow the hotkey so apps never see it
    },
    "audio": {
        "device": "",          # "" = system default mic; or device index / name substring
        "sample_rate": 16000,
        "max_seconds": 120,    # hard cap per utterance
    },
    "stt": {
        "model": "small",      # tiny/base/small/medium/large-v3/large-v3-turbo
        "device": "auto",      # auto -> try cuda, fall back to cpu
        "compute_type": "auto",  # auto -> float16 on cuda, int8 on cpu
        "language": "",        # "" = auto-detect per utterance (es/en mixing is fine)
        "beam_size": 1,
    },
    "polish": {
        "enabled": True,
        "url": "http://localhost:11434",
        "model": "auto",       # auto = pick a small installed model; or e.g. "qwen3:4b"
        "timeout_seconds": 20,
        "temperature": 0.1,
    },
    "output": {
        "method": "paste",     # "paste" (clipboard + ctrl+v) or "type" (simulated keystrokes)
        "restore_clipboard": True,
        "sounds": True,
    },
    "ui": {
        "enabled": True,       # local control panel on http://127.0.0.1:<port>
        "port": 7845,
        "open_on_start": True,  # open the panel in the browser when flujo starts
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (over or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load(path: str | None = None) -> dict:
    cfg_path = Path(path) if path else ROOT / "config.toml"
    user = {}
    if cfg_path.exists():
        with open(cfg_path, "rb") as f:
            user = tomllib.load(f)
    return _merge(DEFAULTS, user)


def _fmt(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def dump(cfg: dict) -> str:
    """Serialize only known sections/keys — the control panel writes through this."""
    lines = ["# flujo config — managed by the control panel; see flujo/config.py for docs."]
    for section, defaults in DEFAULTS.items():
        lines.append(f"\n[{section}]")
        for key in defaults:
            lines.append(f"{key} = {_fmt(cfg.get(section, {}).get(key, defaults[key]))}")
    return "\n".join(lines) + "\n"


def save(cfg: dict, path: str | None = None):
    cfg_path = Path(path) if path else ROOT / "config.toml"
    cfg_path.write_text(dump(cfg), encoding="utf-8")
