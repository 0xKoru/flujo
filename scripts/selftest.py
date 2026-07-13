"""End-to-end self-check, no microphone or human needed.

Windows TTS generates spoken wav files -> whisper transcribes them ->
Ollama polishes messy transcripts -> clipboard round-trip -> keyboard
hook check -> 1s live mic capture.

Usage: python scripts/selftest.py [--skip-hotkey] [--skip-mic]
"""

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
try:
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

PS_TTS = """
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$voices = $s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo }
$pick = $voices | Where-Object { $_.Culture.Name -like "LANG*" } | Select-Object -First 1
if ($pick) { $s.SelectVoice($pick.Name) }
$s.SetOutputToWaveFile("OUT", $fmt)
$s.Speak("TEXT")
$s.Dispose()
if ($pick) { Write-Output ("voice=" + $pick.Name) } else { Write-Output "voice=NONE" }
"""


def tts(text: str, lang: str, out: Path) -> str | None:
    """Speak text to a wav via SAPI. Returns voice name, or None if no voice for lang."""
    script = (PS_TTS.replace("TEXT", text).replace("LANG", lang)
              .replace("OUT", str(out).replace("\\", "\\\\")))
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, timeout=90,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"TTS failed: {proc.stderr.strip()[:300]}")
    voice = next((l.split("=", 1)[1] for l in proc.stdout.splitlines()
                  if l.startswith("voice=")), "NONE")
    return None if voice == "NONE" else voice


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-hotkey", action="store_true")
    parser.add_argument("--skip-mic", action="store_true")
    args = parser.parse_args()

    from flujo import config as config_mod
    from flujo.app import _load_wav
    from flujo.polish import Polisher
    from flujo.transcribe import Transcriber

    cfg = config_mod.load()
    tmp = Path(tempfile.mkdtemp(prefix="flujo-selftest-"))
    results: list[tuple[str, bool, str]] = []

    # --- 1. speech-to-text on TTS-generated audio ---
    print(f"[stt] loading whisper '{cfg['stt']['model']}' …", flush=True)
    stt = Transcriber(**cfg["stt"])
    print(f"[stt] ready on {stt.device} in {stt.load_seconds:.1f}s")
    cases = [
        ("stt-en", "en",
         "This is a local dictation test. The quick brown fox jumps over the lazy dog.",
         ("fox", "dictation")),
        ("stt-es", "es",
         "Hola, esto es una prueba de dictado local con reconocimiento de voz.",
         ("prueba", "dictado")),
    ]
    for name, lang, phrase, keywords in cases:
        wav = tmp / f"{name}.wav"
        voice = tts(phrase, lang, wav)
        if voice is None:
            results.append((name, True, f"skipped — no {lang} TTS voice installed"))
            continue
        text, info = stt.transcribe(_load_wav(wav))
        ok = any(k in text.lower() for k in keywords)
        results.append((name, ok,
                        f'{info["seconds"]:.2f}s [{info["language"]}] "{text}" (voice: {voice})'))

    # --- 2. LLM polish via Ollama ---
    polisher = Polisher(**cfg["polish"])
    if polisher.ready:
        for name, messy, must_keep in [
            ("polish-en",
             "um so basically i think we should uh we should ship the new version "
             "tomorrow no wait actually on friday",
             "friday"),
            ("polish-es",
             "eh bueno o sea la idea es que que el bot mande las señales por telegram "
             "cada mañana",
             "telegram"),
        ]:
            t0 = time.perf_counter()
            out, used = polisher.polish(messy)
            took = time.perf_counter() - t0
            ok = used and must_keep in out.lower()
            results.append((name, ok, f'{took:.1f}s [{polisher.model}] "{out}"'))
    else:
        results.append(("polish", False, polisher.error))

    # --- 3. clipboard round-trip ---
    import pyperclip

    try:
        before = pyperclip.paste()
    except Exception:
        before = None
    pyperclip.copy("flujo-selftest-123")
    ok = pyperclip.paste() == "flujo-selftest-123"
    if before is not None:
        pyperclip.copy(before)
    results.append(("clipboard", ok, "copy/paste/restore round-trip"))

    # --- 4. keyboard hook sees the hotkey (synthesized press) ---
    if not args.skip_hotkey:
        from flujo import winkeys

        key = cfg["hotkey"]["key"]
        seen: list[str] = []
        listener = winkeys.Listener(ignore_injected=False)  # must see our synthetic press
        listener.watch(key, on_down=lambda: seen.append("down"),
                       on_up=lambda: seen.append("up"))
        listener.start()
        time.sleep(0.2)
        winkeys.send_key(key)
        time.sleep(0.25)
        winkeys.send_key(key, up=True)
        time.sleep(0.25)
        listener.stop()
        ok = "down" in seen and "up" in seen
        results.append(("hotkey-hook", ok, f"[{key}] events seen: {seen or 'none'}"))

    # --- 5. live mic capture (1s, silence is fine) ---
    if not args.skip_mic:
        from flujo.recorder import Recorder

        try:
            import sounddevice as sd

            default_name = sd.query_devices(kind="input")["name"]
            rec = Recorder(device=cfg["audio"]["device"])
            rec.start()
            time.sleep(1.0)
            audio = rec.stop()
            rms = float((audio ** 2).mean() ** 0.5) if len(audio) else 0.0
            ok = len(audio) > 8000  # at least ~0.5s captured
            note = f'{len(audio) / 16000:.2f}s from "{default_name}", rms={rms:.5f}'
            if ok and rms < 0.00005:
                note += " — pure silence: mic may be off/muted, or set [audio].device"
            results.append(("mic-capture", ok, note))
        except Exception as exc:
            results.append(("mic-capture", False, f"{exc.__class__.__name__}: {exc}"))

    # --- summary ---
    print("\n== flujo selftest ==")
    failures = 0
    for name, ok, note in results:
        print(f" {'PASS' if ok else 'FAIL'}  {name:<12} {note}")
        failures += 0 if ok else 1
    print(f"\n{len(results) - failures}/{len(results)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
