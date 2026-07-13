# flujo

Hold a key. Talk. Release. Clean text appears wherever your cursor is.

An open-source, 100% local alternative to Wispr Flow ($12/mo). Your GPU can do
this for free: [faster-whisper](https://github.com/SYSTRAN/faster-whisper) for
speech-to-text plus any local LLM via [Ollama](https://ollama.com) to clean up
punctuation, drop filler words, and apply your self-corrections. Audio never
leaves your machine.

```
hold hotkey ──▶ mic 16 kHz ──▶ whisper (local, GPU/CPU) ──▶ LLM polish (Ollama, optional)
                                                                      │
                              focused window ◀── paste (clipboard) ◀──┘
```

What the polish pass does:

- `"um so basically i think we should uh ship the new version tomorrow no wait actually on friday"`
  → `"So basically, I think we should ship the new version on Friday."`
- `"eh bueno o sea la idea es que que el bot mande las señales por telegram cada mañana"`
  → `"Bueno, la idea es que el bot mande las señales por Telegram cada mañana."`

Spanish stays Spanish, English stays English, mixed stays mixed. If Ollama is
down or slow, the raw transcript is pasted instead — dictation never blocks.

## Measured latency (RTX 3080, whisper `small`, qwen3:4b-instruct)

| stage | time |
|---|---|
| transcribe 5s of speech | ~0.4s |
| polish pass (warm) | ~0.2–0.3s |
| key release → text pasted | **under 1s** |

## Quick start (Windows)

```bat
git clone <this repo> flujo && cd flujo
scripts\setup.bat
.venv\Scripts\python.exe scripts\selftest.py   :: verifies STT, polish, hotkey, mic
Flujo.bat
```

`Flujo.bat` runs in the background — no window, just a tray dot (gold = idle,
red = recording, blue = processing; right-click to pause or quit). Click into
any textbox anywhere — your browser, your editor, a chat app — hold
**Right Ctrl**, speak, release: the text lands right there. `Esc` cancels a
recording. Use `FlujoConsole.bat` to watch live status lines instead
(they also stream to `flujo.log`).

### Desktop icon

Double-click `Add-Desktop-Shortcut.bat` to put a **Flujo** icon on your
Desktop. From then on, one click starts everything: engine, tray, and the
control panel. To also launch it automatically when you sign in:

```bat
powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1 -StartOnLogin
```

(`-Remove` deletes both shortcuts.)

Requirements: Python 3.11+ ([uv](https://docs.astral.sh/uv/) recommended),
a microphone, and optionally Ollama with a small model
(`ollama pull qwen3:4b-instruct`) for the polish pass.

NVIDIA GPU acceleration (recommended — CPU works too, just slower):

```bat
uv pip install nvidia-cublas-cu12 nvidia-cudnn-cu12 -p .venv\Scripts\python.exe
```

## Config

Everything lives in [config.toml](config.toml) — hotkey and mode
(hold / toggle), mic device, whisper model size, polish model, paste vs type
output. Sensible defaults; delete any line to fall back to them.

Useful flags: `Flujo.bat --no-paste` (print instead of pasting),
`--wav file.wav` (run a file through the pipeline), `--list-devices`.

## Troubleshooting

- **Model download fails with SSL errors** — some antivirus/corporate setups
  intercept TLS. flujo uses the Windows certificate store (`truststore`), which
  handles this; if pip/uv itself fails, set `UV_SYSTEM_CERTS=true`.
- **`(no speech detected)` every time** — your default mic is muted or wrong.
  Check the hardware mute (tap-to-mute mics are sneaky), or set
  `[audio].device` to a name substring, e.g. `device = "quadcast"`.
- **Polish takes 20s** — your Ollama model is a *thinking* variant (recent
  `qwen3:*` tags reason before answering and can't be disabled). Use a
  non-thinking model: `ollama pull qwen3:4b-instruct`.
- **Whisper stays on CPU** — install the two `nvidia-*` wheels above
  (needs CUDA 12-era drivers).

## Control panel

`Flujo.bat` also opens a local dashboard in your browser: live state lamp,
recent dictations (memory only), mic test, and every setting editable with a
Save button — plus Pause / Restart / Quit. Reach it anytime from the tray
("Open panel") or at `http://127.0.0.1:7845`.

## Security & privacy

- Audio, transcripts and the LLM cleanup never leave your machine. No
  telemetry, no update checks, no runtime network calls beyond
  `localhost:11434` (your Ollama). Models download once at install time.
- The panel binds to **127.0.0.1 only** and every API call requires a random
  per-session token that only exists inside the served page — a website you
  visit cannot reach it (no CORS), forge it (CSRF token check), or trick the
  browser into it (Host-header check blocks DNS rebinding).
- Dictation history is **memory-only** and disappears when flujo quits.
- `flujo.log` does contain your dictated text (it is the status log). It stays
  on your disk and is gitignored — delete it whenever you like.
- Config writes go through a strict whitelist of known keys and types. There
  is no shell execution reachable from the API.

## Design notes

- No `keyboard`/`pynput` dependency: those hook libraries break silently on
  new Python versions. flujo ships [winkeys.py](flujo/winkeys.py), ~150 lines
  of ctypes talking to `user32` directly (low-level hook + `SendInput`), and
  ignores injected events so its own paste can never re-trigger the hotkey.
- Push-to-talk gives exact utterance boundaries, so transcription happens once
  on release — no streaming complexity, and Whisper sees full context.
- Utterances queue: you can start dictating the next thought while the
  previous one is still transcribing.

## Roadmap

- macOS / Linux backends (the only Windows-specific parts are `winkeys.py`,
  the tray, and the beeps)
- Streaming transcription for long dictation
- Custom vocabulary (names, jargon) fed to whisper and the polish prompt
- Voice commands ("new line", "send it")

MIT license. PRs welcome.
