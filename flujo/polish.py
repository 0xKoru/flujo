"""Optional transcript cleanup through a local Ollama model."""

import re

import requests

SYSTEM_PROMPT = (
    "You clean up raw speech-to-text dictation.\n"
    "- Fix punctuation, capitalization and obvious transcription errors.\n"
    "- Remove filler words (um, uh, you know, este, eh, o sea, bueno, pues) when they add no meaning.\n"
    '- If the speaker corrects themselves ("no wait", "actually", "mejor dicho"), keep only the corrected version.\n'
    "- Keep the speaker's language: Spanish stays Spanish, English stays English, mixed stays mixed. Never translate.\n"
    "- Never answer questions or add content. You are not an assistant, you are a transcript cleaner.\n"
    "- Output ONLY the cleaned text. No quotes, no preamble, no explanations."
)

# Families that emit reasoning tokens unless thinking is disabled (Ollama >= 0.9).
_THINK_FAMILIES = ("qwen3", "deepseek-r1", "qwq", "magistral")

# Small and non-thinking first: polish latency matters more than polish IQ.
# Bare qwen3 tags land last — recent ones resolve to Thinking-2507 variants
# that can't disable reasoning and take ~20s per call.
_PREFERRED = ("qwen3:4b-instruct", "llama3.2:3b", "gemma3:4b", "qwen2.5:7b",
              "llama3.1:8b", "phi4:14b", "qwen3:14b", "qwen3:4b")


class Polisher:
    def __init__(self, url="http://localhost:11434", model="auto",
                 timeout_seconds=20, temperature=0.1, **_ignored):
        self.url = url.rstrip("/")
        self.timeout = timeout_seconds
        self.temperature = temperature
        self.model = None
        self.error = None
        try:
            tags = requests.get(f"{self.url}/api/tags", timeout=3).json()
            models = tags.get("models", [])
            names = [m["name"] for m in models]
        except Exception as exc:
            self.error = f"Ollama unreachable at {self.url} ({exc.__class__.__name__})"
            return
        if not names:
            self.error = "Ollama has no models (try: ollama pull qwen3:4b)"
            return
        if model != "auto":
            self.model = next(
                (n for n in names if n == model or n.startswith(model + ":")), None)
            if self.model is None:
                self.error = f"model {model!r} not found in Ollama"
            return
        for preferred in _PREFERRED:
            if preferred in names:
                self.model = preferred
                return
        self.model = min(models, key=lambda m: m.get("size", 1 << 62))["name"]

    @property
    def ready(self) -> bool:
        return self.model is not None

    def polish(self, text: str) -> tuple[str, bool]:
        """Returns (cleaned_text, polished). Falls back to the raw text on any failure."""
        if not self.ready or not text:
            return text, False
        thinking_family = any(f in self.model.lower() for f in _THINK_FAMILIES)
        system_prompt = SYSTEM_PROMPT
        if thinking_family:
            # Qwen-style soft switch: works even on Ollama versions that
            # silently ignore the "think" parameter below.
            system_prompt += " /no_think"
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
            "stream": False,
            "options": {"temperature": self.temperature},
            "keep_alive": "30m",
        }
        if thinking_family:
            payload["think"] = False
        try:
            resp = requests.post(f"{self.url}/api/chat", json=payload, timeout=self.timeout)
            if resp.status_code == 400 and "think" in payload:
                payload.pop("think")
                resp = requests.post(f"{self.url}/api/chat", json=payload, timeout=self.timeout)
            resp.raise_for_status()
            out = resp.json()["message"]["content"]
        except Exception:
            return text, False
        out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip()
        if "</think>" in out:  # thinking leaked without an opening tag
            out = out.rsplit("</think>", 1)[1].strip()
        out = out.strip('"').strip()
        # A cleaner should neither invent lots of content nor eat the whole message.
        if not out or len(out) > 2 * len(text) + 80:
            return text, False
        return out, True
