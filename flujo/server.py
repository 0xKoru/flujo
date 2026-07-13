"""Local control panel: a tiny HTTP server bound strictly to 127.0.0.1.

Security model (this ships in an open-source repo, so be explicit):
- Binds 127.0.0.1 only — never reachable from the network.
- Every /api request must carry a per-session random token (X-Flujo-Token),
  which is only embedded in the page served at /. A malicious website cannot
  read it (no CORS headers are ever sent), so it cannot call the API.
- The Host header must be localhost — defeats DNS-rebinding.
- No shell-outs, no filesystem endpoints: config writes go through a strict
  whitelist validator (known sections/keys/types/enums only).
- Dictation history lives in memory only and dies with the process.
"""

import copy
import json
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, config, winkeys
from .polish import Polisher

UI_DIR = Path(__file__).resolve().parent / "ui"

_ENUMS = {
    ("hotkey", "mode"): {"hold", "toggle"},
    ("output", "method"): {"paste", "type"},
    ("stt", "device"): {"auto", "cpu", "cuda"},
}
_RESTART_SECTIONS = ("stt", "audio", "hotkey")


def _validate(incoming: dict, current: dict):
    """Whitelist-merge posted config. Returns (merged, error, restart_required)."""
    if not isinstance(incoming, dict):
        return None, "expected a config object", []
    merged = copy.deepcopy(current)
    changed = []
    for section, kv in incoming.items():
        if section not in config.DEFAULTS or not isinstance(kv, dict):
            return None, f"unknown section {section!r}", []
        for key, value in kv.items():
            if key not in config.DEFAULTS[section]:
                return None, f"unknown key {section}.{key}", []
            default = config.DEFAULTS[section][key]
            if isinstance(default, bool):
                if not isinstance(value, bool):
                    return None, f"{section}.{key} must be true or false", []
            elif isinstance(default, (int, float)):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    return None, f"{section}.{key} must be a number", []
            elif not isinstance(value, str):
                return None, f"{section}.{key} must be text", []
            allowed = _ENUMS.get((section, key))
            if allowed and value not in allowed:
                return None, f"{section}.{key} must be one of {sorted(allowed)}", []
            if merged[section][key] != value:
                changed.append(f"{section}.{key}")
            merged[section][key] = value
    try:
        winkeys.vk_of(merged["hotkey"]["key"])
        winkeys.vk_of(merged["hotkey"]["cancel_key"])
    except ValueError as exc:
        return None, str(exc), []
    if not 1024 <= int(merged["ui"]["port"]) <= 65535:
        return None, "ui.port must be between 1024 and 65535", []
    restart = [c for c in changed
               if c.split(".", 1)[0] in _RESTART_SECTIONS or c == "ui.port"]
    return merged, None, restart


class UIServer:
    def __init__(self, app, cfg: dict):
        self.app = app
        self.cfg = cfg
        self.token = secrets.token_urlsafe(24)
        self.started_at = time.time()
        self._restarting = False
        self._restart_lock = threading.Lock()
        handler = self._make_handler()
        self.httpd = None
        base_port = int(cfg["ui"]["port"])
        for port in list(range(base_port, base_port + 10)) + [0]:
            try:
                self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
                break
            except OSError:
                continue
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/"
        self.httpd.daemon_threads = True

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True,
                         name="flujo-ui").start()

    def stop(self):
        threading.Thread(target=self.httpd.shutdown, daemon=True).start()

    # ---- request handling ----

    def _make_handler(server_self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):  # keep flujo.log free of poll spam
                pass

            # -- helpers --
            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").split(":")[0].lower()
                return host in ("127.0.0.1", "localhost")

            def _origin_ok(self) -> bool:
                origin = self.headers.get("Origin")
                return origin is None or origin.rstrip("/") in (
                    f"http://127.0.0.1:{server_self.port}",
                    f"http://localhost:{server_self.port}",
                )

            def _authed(self) -> bool:
                return secrets.compare_digest(
                    self.headers.get("X-Flujo-Token", ""), server_self.token)

            def _json(self, obj, status=200):
                body = json.dumps(obj).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _deny(self, status, msg):
                self._json({"error": msg}, status)

            def _guard(self) -> bool:
                if not self._host_ok() or not self._origin_ok():
                    self._deny(403, "forbidden")
                    return False
                if not self._authed():
                    self._deny(401, "bad or missing token")
                    return False
                return True

            def _read_body(self):
                try:
                    length = min(int(self.headers.get("Content-Length", 0)), 65536)
                    return json.loads(self.rfile.read(length) or b"{}")
                except (ValueError, json.JSONDecodeError):
                    return None

            # -- routes --
            def do_GET(self):
                if not self._host_ok():
                    return self._deny(403, "forbidden")
                if self.path == "/":
                    return self._page()
                if self.path == "/favicon.ico":
                    self.send_response(204)
                    self.end_headers()
                    return
                if self.path == "/api/status":
                    if not self._guard():
                        return
                    return self._json(server_self._status())
                if self.path == "/api/history":
                    if not self._guard():
                        return
                    return self._json({"items": list(server_self.app.history)})
                if self.path == "/api/config":
                    if not self._guard():
                        return
                    return self._json(server_self.cfg)
                self._deny(404, "not found")

            def do_POST(self):
                if not self._guard():
                    return
                if self.path == "/api/pause":
                    server_self.app.toggle_pause()
                    return self._json({"paused": server_self.app.paused})
                if self.path == "/api/config":
                    body = self._read_body()
                    if body is None:
                        return self._deny(400, "invalid JSON")
                    merged, error, restart = _validate(body, server_self.cfg)
                    if error:
                        return self._deny(400, error)
                    config.save(merged)
                    server_self._apply_live(merged)
                    return self._json({"saved": True, "restart_required": restart})
                if self.path == "/api/test-mic":
                    return self._json(server_self._mic_probe())
                if self.path == "/api/quit":
                    self._json({"ok": True})
                    server_self.app.request_quit()
                    server_self.stop()
                    return
                if self.path == "/api/restart":
                    self._json({"ok": True})
                    # idempotent: an HTTP client retry must not spawn twice
                    with server_self._restart_lock:
                        if server_self._restarting:
                            return
                        server_self._restarting = True
                    server_self._relaunch_later()
                    server_self.app.request_quit()
                    server_self.stop()
                    return
                self._deny(404, "not found")

            def _page(self):
                html = (UI_DIR / "index.html").read_text(encoding="utf-8")
                html = (html.replace("{{TOKEN}}", server_self.token)
                            .replace("{{VERSION}}", __version__))
                body = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy",
                                 "default-src 'none'; style-src 'unsafe-inline'; "
                                 "script-src 'unsafe-inline'; connect-src 'self'; "
                                 "img-src data:")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        return Handler

    # ---- endpoint logic ----

    def _status(self) -> dict:
        app = self.app
        polisher = app.polisher
        mic_name = ""
        try:
            import sounddevice as sd

            device = self.cfg["audio"]["device"]
            mic_name = (sd.query_devices(kind="input")["name"] if device in ("", None)
                        else str(device))
        except Exception:
            pass
        return {
            "version": __version__,
            "state": getattr(app, "state", "idle"),
            "paused": app.paused,
            "hotkey": {"key": self.cfg["hotkey"]["key"], "mode": self.cfg["hotkey"]["mode"]},
            "stt": {"model": self.cfg["stt"]["model"], "device": app.stt.device,
                    "load_seconds": round(app.stt.load_seconds, 1)},
            "polish": {"enabled": self.cfg["polish"]["enabled"],
                       "ready": bool(polisher and polisher.ready),
                       "model": polisher.model if polisher else None,
                       "error": polisher.error if polisher else None},
            "mic": {"name": mic_name},
            "uptime_seconds": int(time.time() - self.started_at),
        }

    def _apply_live(self, merged: dict):
        """Apply what can change without a restart; the rest waits for one."""
        self.cfg.clear()
        self.cfg.update(merged)
        app = self.app
        app.sounds_on = merged["output"]["sounds"]
        if merged["polish"]["enabled"]:
            app.polisher = Polisher(**merged["polish"])
        else:
            app.polisher = None

    def _mic_probe(self, seconds: float = 1.2) -> dict:
        app = self.app
        if app.recorder.recording:
            return {"error": "busy — a dictation is in progress"}
        app.probing = True
        try:
            app.recorder.start()
            time.sleep(seconds)
            audio = app.recorder.stop()
        except Exception as exc:
            return {"error": f"{exc.__class__.__name__}: {exc}"}
        finally:
            app.probing = False
        if not len(audio):
            return {"error": "no audio captured"}
        rms = float((audio ** 2).mean() ** 0.5)
        text, _info = app.stt.transcribe(audio)
        return {"rms": round(rms, 6), "seconds": round(len(audio) / 16000, 2),
                "text": text, "silent": rms < 5e-5}

    def _relaunch_later(self):
        """Hand the single-instance mutex back, then start a fresh instance."""
        from . import _single

        exe = Path(sys.executable).with_name("pythonw.exe")
        if not exe.exists():
            exe = Path(sys.executable)
        _single.release()
        DETACHED, NO_WINDOW = 0x00000008, 0x08000000
        subprocess.Popen([str(exe), "-m", "flujo"], cwd=config.ROOT,
                         close_fds=True, creationflags=DETACHED | NO_WINDOW)
