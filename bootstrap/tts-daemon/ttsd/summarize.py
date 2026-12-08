"""Build the spoken line for a batch of events.

Four modes for "done" announcements — self | haiku | ollama | template —
each degrading rightward to template, which always produces something.
Interactive (P0) events skip the LLM modes so questions stay snappy.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.request

from . import keystore
from .events import P0_INTERACTIVE, P2_DONE, Event
from .registry import Registry

log = logging.getLogger(__name__)

SPEAK_MARKER = re.compile(r"<!--\s*speak:\s*(.{1,600}?)\s*-->", re.DOTALL)

_HAIKU_SYSTEM = (
    "You turn an AI coding assistant's final message into ONE spoken sentence "
    "under 15 words for a voice completion announcement. Plain words only — no "
    "markdown, no code, no paths. If there is nothing worth saying aloud, "
    "return an empty string."
)

# Friendlier template lines for typed StopFailure reasons.
_ERROR_TYPE_LINES = {
    "rate_limit": "Rate limited in {project}.",
    "overloaded": "The API is overloaded in {project}.",
    "billing_error": "Billing issue in {project}.",
    "authentication_failed": "Authentication failed in {project}.",
    "max_output_tokens": "Hit the output limit in {project}.",
}


class Summarizer:
    def __init__(self, cfg, degraded_counter=None) -> None:
        self.cfg = cfg
        self.degraded = 0
        # Why the last degrade happened, surfaced on /v1/status and by the mode test.
        # Before this, a haiku mode with no API key returned "" and fell through to the
        # template with no exception, no log line and no counter, so the feature was
        # byte-for-byte indistinguishable from being switched off while every status
        # endpoint still reported "haiku". That was the most misleading state in the
        # daemon.
        self.last_degrade = ""
        self._warned: set[str] = set()

    def _degrade(self, reason: str, detail: str = "") -> str:
        """Record a fall-back-to-template and return "" for the caller to propagate."""
        self.degraded += 1
        self.last_degrade = f"{reason}: {detail}" if detail else reason
        # Warn once per reason per process: a broken key would otherwise write a line on
        # every single announcement.
        if reason not in self._warned:
            self._warned.add(reason)
            log.warning("summarizer degraded to template (%s)", self.last_degrade)
        return ""

    # ── public ────────────────────────────────────────────────────────────

    def line_for_batch(self, batch: list[Event], registry: Registry) -> str | None:
        """None means "deliberately silent" (emptyMeansSilent honored)."""
        if len(batch) > 1:
            names = [registry.spoken_name(registry.touch(
                e.session_key, e.source, e.project_name, e.project_dir, e.pane))
                for e in batch]
            return f"{_count_word(len(names))} sessions finished: {_join(names)}."
        return self._line_for_one(batch[0], registry)

    # ── single event ──────────────────────────────────────────────────────

    def _line_for_one(self, ev: Event, registry: Registry) -> str | None:
        sess = registry.touch(ev.session_key, ev.source, ev.project_name,
                              ev.project_dir, ev.pane, ev.state)
        spoken = registry.spoken_name(sess)
        prefix = self._prefix(ev.source)

        if ev.priority != P2_DONE:
            body = self._template_line(ev, spoken)
            line = _assemble(prefix, body)
            # A question is read as its first whole sentence (see _first_sentence), not
            # clamped: maxChars cut "Where should the tracker live? It's a SOC 2..." off
            # mid-thought, after the lead-in had used a third of the budget.
            if ev.priority == P0_INTERACTIVE and ev.override:
                return " ".join(line.split())
            return _clamp(line, self._max_chars())

        mode = str(self.cfg.get("summarize.mode", "template"))
        summary = ""
        # A <!-- speak: --> sentence is spoken whole. maxChars cut it mid-word: the
        # "Claude. <project> finished." lead-in alone takes about a third of the default
        # 120, so a 15-word marker was clipped more often than not. The marker regex
        # caps it at 600 characters (one deliberate long line, a voice test), and the
        # instructions at 15 words. Past 600 the marker is not matched at all and the
        # first prose sentence is read instead.
        whole = False
        if mode == "self":
            summary = self._extract_marker(ev.text)
            whole = bool(summary)
            if not whole:
                summary = self._self_summary(ev.text)
        elif mode == "haiku":
            summary = self._llm_haiku(ev.text)
            if summary == "" and self.cfg.get("summarize.emptyMeansSilent", False):
                return None
        elif mode == "ollama":
            summary = self._llm_ollama(ev.text)
            if summary == "" and self.cfg.get("summarize.emptyMeansSilent", False):
                return None

        if summary:
            body = f"{spoken} finished. {summary}"
        else:
            body = self._template_line(ev, spoken)
        line = _assemble(prefix, body)
        return " ".join(line.split()) if whole else _clamp(line, self._max_chars())

    # ── template mode (the floor everything lands on) ─────────────────────

    def _template_line(self, ev: Event, spoken: str) -> str:
        templates = {
            "waiting": str(self.cfg.get("announce.templates.waiting",
                                        "Done in {project}. I'm waiting for you.")),
            "error": str(self.cfg.get("announce.templates.error",
                                      "Error in {project}. You may want to look.")),
            "question": str(self.cfg.get("announce.templates.question",
                                         "I have a question for you.")),
            "permission": str(self.cfg.get("announce.templates.permission",
                                           "Permission needed in {project}.")),
        }
        state = ev.state or "waiting"
        line = templates.get(state, templates["waiting"])
        if state == "error" and ev.error_type in _ERROR_TYPE_LINES:
            line = _ERROR_TYPE_LINES[ev.error_type]
        elif state == "permission" and ev.tool_name:
            line = "{project} wants to run " + _speakable(ev.tool_name) + "."
        elif state == "waiting" and ev.notification_type == "idle_prompt":
            line = "Still waiting in {project}."
        elif state == "question" and "{project}" not in line:
            line = "{project}: " + line
        if ev.priority == P0_INTERACTIVE and ev.override:
            line = line.rstrip(".") + ". " + _first_sentence(_speakable(ev.override))
        return line.replace("{project}", spoken)

    # ── self mode ─────────────────────────────────────────────────────────

    @staticmethod
    def _extract_marker(text: str) -> str:
        matches = SPEAK_MARKER.findall(text or "")
        return _speakable(matches[-1]) if matches else ""

    @classmethod
    def _self_summary(cls, text: str) -> str:
        """Prefer the model marker; otherwise derive one local prose sentence.

        Cursor user rules are GUI-managed, and already-running Codex sessions do
        not reload AGENTS.md. Their hook payloads still contain the final answer,
        so self mode can remain useful without another model call or a fixed
        template. Empty/non-prose payloads continue to degrade to the template.
        """
        marked = cls._extract_marker(text)
        if marked:
            return marked

        clean = re.sub(r"```.*?```", " ", text or "", flags=re.DOTALL)
        clean = SPEAK_MARKER.sub(" ", clean)
        for raw_line in clean.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            line = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", line)
            spoken = _speakable(line)
            if not spoken:
                continue
            sentence = re.split(r"(?<=[.!?])\s+", spoken, maxsplit=1)[0]
            words = sentence.split()
            if len(words) > 15:
                sentence = " ".join(words[:15]).rstrip(",;:-") + "."
            return sentence
        return ""

    # ── LLM modes (best-effort; empty string on any failure) ─────────────

    last_key_source = ""

    def _llm_haiku(self, text: str) -> str:
        if not text:
            return self._degrade("no text to summarize")
        # The keystore wins over the environment because an autostarted daemon inherits
        # only the logon environment: a key exported in a shell never reaches it. The env
        # var stays supported so anything that worked before still works.
        env_var = str(self.cfg.get("summarize.haiku.keyEnv", "ANTHROPIC_API_KEY"))
        key, source = keystore.resolve(keystore.ANTHROPIC_API_KEY, env_var)
        if not key:
            return self._degrade("no API key", f"not in the secret store or ${env_var}")
        self.last_key_source = source
        payload = {
            "model": str(self.cfg.get("summarize.haiku.model", "claude-haiku-4-5")),
            "max_tokens": 60,
            "system": _HAIKU_SYSTEM,
            "messages": [{"role": "user", "content": text[:4000]}],
        }
        try:
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=json.dumps(payload).encode(),
                headers={
                    "content-type": "application/json",
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                },
            )
            timeout = float(self.cfg.get("summarize.haiku.timeoutSec", 3))
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            parts = [b.get("text", "") for b in data.get("content", [])
                     if b.get("type") == "text"]
            return _speakable(" ".join(parts))
        except Exception as exc:  # noqa: BLE001 — any failure degrades to template
            # A timeout, a 401 and a rate limit are indistinguishable here, so the class
            # name is the most useful thing available to a reader.
            return self._degrade("haiku request failed", f"{type(exc).__name__}: {exc}")

    def _llm_ollama(self, text: str) -> str:
        if not text:
            return self._degrade("no text to summarize")
        url = str(self.cfg.get("summarize.ollama.url", "http://127.0.0.1:11434"))
        payload = {
            "model": str(self.cfg.get("summarize.ollama.model", "llama3.2:3b")),
            "stream": False,
            "messages": [
                {"role": "system", "content": _HAIKU_SYSTEM},
                {"role": "user", "content": text[:4000]},
            ],
        }
        try:
            req = urllib.request.Request(
                url.rstrip("/") + "/api/chat",
                data=json.dumps(payload).encode(),
                headers={"content-type": "application/json"},
            )
            timeout = float(self.cfg.get("summarize.ollama.timeoutSec", 4))
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read())
            return _speakable(data.get("message", {}).get("content", ""))
        except Exception as exc:  # noqa: BLE001
            # A stopped Ollama costs the full timeout on every "done" before falling back,
            # so this is worth naming rather than swallowing.
            return self._degrade("ollama request failed", f"{type(exc).__name__}: {exc}")

    # ── helpers ───────────────────────────────────────────────────────────

    def _prefix(self, source: str) -> str:
        if source == "test":
            source = "claude"
        if not self.cfg.get(f"sources.{source}.prefixEnabled", True):
            return ""
        return str(self.cfg.get(f"sources.{source}.prefix", source.title()))

    def _max_chars(self) -> int:
        try:
            return max(40, int(self.cfg.get("maxChars", 120)))
        except (TypeError, ValueError):
            return 120


def _assemble(prefix: str, body: str) -> str:
    return f"{prefix}. {body}" if prefix else body


def _clamp(text: str, limit: int) -> str:
    """Fit text in limit characters, ending on a whole word, never inside one."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if text[limit - 1] != " " and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-") + "…"


def _speakable(text: str) -> str:
    """Strip the things that read badly aloud: code, markdown, URLs."""
    text = re.sub(r"```.*?```", " ", text or "", flags=re.DOTALL)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_#>|]", " ", text)
    return " ".join(text.split())


QUESTION_MAX_WORDS = 30


def _first_sentence(text: str, max_words: int = QUESTION_MAX_WORDS) -> str:
    """The first sentence, whole; past max_words, cut at a word and marked with "…".

    The word cap only stops a sentence-less wall of text from reading for a minute.
    """
    text = " ".join(text.split())
    sentence = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)[0]
    words = sentence.split()
    if len(words) > max_words:
        return " ".join(words[:max_words]).rstrip(",;:-") + "…"
    return sentence


def _count_word(n: int) -> str:
    words = {2: "Two", 3: "Three", 4: "Four", 5: "Five",
             6: "Six", 7: "Seven", 8: "Eight", 9: "Nine"}
    return words.get(n, str(n))


def _join(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + f", and {names[-1]}"
