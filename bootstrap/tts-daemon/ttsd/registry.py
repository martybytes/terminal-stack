"""Session registry: session_key → identity (spoken name, ordinal, voice, pane).

Ordinals disambiguate sessions sharing a project name: the first live
session in a project is plain "terminal-stack"; a second becomes
"terminal-stack two". Ordinals are the lowest free slot at creation and
live sessions are never renumbered; a freed ordinal may be reused later.

The voice settings are live: `reconfigure` applies them to a running daemon (the dashboard
and `/v1/config/reload` both call it), so no restart is needed to hear a change.

Voices, most specific first: a voice pinned to the project (`voices.projects`), then,
with `voices.byProject` on, a pool voice chosen by a stable hash of the project name,
then `kokoro.voice`. `voices.perSession` layers on top: the first session of a project
takes the project's voice and a second live one takes the next free pool voice.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

_ORDINAL_WORDS = {
    1: "", 2: "two", 3: "three", 4: "four", 5: "five",
    6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten",
}


def ordinal_word(n: int) -> str:
    return _ORDINAL_WORDS.get(n, str(n))


def parse_project_voices(raw: object) -> dict[str, str]:
    """`name=voice,name=voice` (or an already-parsed dict) to a lowercase-keyed map.

    A string, not a JSON object, because the setting is a chezmoi `[data]` scalar and
    the bash twin cannot parse JSON. Entries without both halves are ignored.
    """
    if isinstance(raw, dict):
        pairs = [(str(k), str(v)) for k, v in raw.items()]
    else:
        pairs = []
        for item in str(raw or "").split(","):
            name, sep, voice = item.partition("=")
            if sep:
                pairs.append((name, voice))
    return {n.strip().lower(): v.strip() for n, v in pairs if n.strip() and v.strip()}


def stable_index(name: str, n: int) -> int:
    """Same index for a name in every process. `hash()` is salted per process, and the
    daemon and the fallback hook must agree on a project's voice."""
    digest = hashlib.sha1(name.strip().lower().encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % n


@dataclass
class Session:
    session_key: str
    source: str
    project_name: str
    ordinal: int
    voice: str = ""
    pane: str = ""
    project_dir: str = ""
    created: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    last_state: str = ""


class Registry:
    def __init__(self, voice_pool: list[str] | None = None,
                 per_session_voice: bool = False,
                 project_voices: dict[str, str] | None = None,
                 by_project: bool = False,
                 ttl_min: float = 240,
                 persist_path: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        self.voice_pool = list(voice_pool or [])
        self.per_session_voice = per_session_voice
        self.project_voices = {k.lower(): v for k, v in (project_voices or {}).items() if v}
        self.by_project = by_project
        self.ttl_sec = ttl_min * 60
        self._persist_path = persist_path
        if persist_path:
            self._load(persist_path)

    # ── lookup / upsert ────────────────────────────────────────────────────

    def touch(self, session_key: str, source: str, project_name: str,
              project_dir: str = "", pane: str = "", state: str = "") -> Session:
        with self._lock:
            self._expire_locked()
            sess = self._sessions.get(session_key)
            if sess is None:
                ordinal = self._next_ordinal_locked(project_name)
                sess = Session(
                    session_key=session_key,
                    source=source,
                    project_name=project_name,
                    ordinal=ordinal,
                    voice=self._pick_voice_locked(project_name, ordinal),
                )
                self._sessions[session_key] = sess
                log.info("session %s → %s #%d voice=%s",
                         session_key, project_name, ordinal, sess.voice or "-")
            sess.last_seen = time.time()
            if project_dir:
                sess.project_dir = project_dir
            if pane:
                sess.pane = pane
            if state:
                sess.last_state = state
            self._save_locked()
            return sess

    def end(self, session_key: str) -> None:
        with self._lock:
            if self._sessions.pop(session_key, None) is not None:
                log.info("session %s ended", session_key)
                self._save_locked()

    def get(self, session_key: str) -> Session | None:
        with self._lock:
            return self._sessions.get(session_key)

    def all(self) -> list[Session]:
        with self._lock:
            self._expire_locked()
            return list(self._sessions.values())

    # ── identity ───────────────────────────────────────────────────────────

    def spoken_name(self, sess: Session) -> str:
        """Project name, plus the ordinal word while ≥2 live sessions share it."""
        with self._lock:
            twins = sum(1 for s in self._sessions.values()
                        if s.project_name == sess.project_name)
        if twins >= 2 and sess.ordinal >= 2:
            return f"{sess.project_name} {ordinal_word(sess.ordinal)}"
        if twins >= 2:
            return f"{sess.project_name} one"
        return sess.project_name

    def project_voice(self, project_name: str) -> str:
        """The project's own voice, or "" when it has none and the default applies."""
        pinned = self.project_voices.get(project_name.strip().lower(), "")
        if pinned:
            return pinned
        if self.by_project and self.voice_pool:
            return self.voice_pool[stable_index(project_name, len(self.voice_pool))]
        return ""

    def reconfigure(self, voice_pool: list[str], per_session_voice: bool,
                    project_voices: dict[str, str], by_project: bool) -> bool:
        """Apply new voice settings to a running registry. True if anything changed.

        The voice keys used to need a daemon restart, which is a poor fit for a page whose
        point is to try a voice on a project and hear it. Live sessions are re-voiced in
        ordinal order, so a pin takes effect on that project's very next line.
        """
        pins = {k.lower(): v for k, v in (project_voices or {}).items() if v}
        new = (list(voice_pool or []), bool(per_session_voice), pins, bool(by_project))
        with self._lock:
            old = (self.voice_pool, self.per_session_voice, self.project_voices,
                   self.by_project)
            if new == old:
                return False
            (self.voice_pool, self.per_session_voice, self.project_voices,
             self.by_project) = new
            for sess in self._sessions.values():
                sess.voice = ""
            for sess in sorted(self._sessions.values(), key=lambda s: s.ordinal):
                sess.voice = self._pick_voice_locked(sess.project_name, sess.ordinal)
            self._save_locked()
        log.info("voices reconfigured: pool=%d byProject=%s perSession=%s pinned=%d",
                 len(new[0]), new[3], new[1], len(pins))
        return True

    def reconfigure_from(self, cfg) -> bool:
        return self.reconfigure(
            list(cfg.get("voices.pool", []) or []),
            bool(cfg.get("voices.perSession", False)),
            parse_project_voices(cfg.get("voices.projects", "")),
            bool(cfg.get("voices.byProject", False)),
        )

    def voice_source(self, project_name: str) -> str:
        """Why a project sounds the way it does: pinned, pool, or default."""
        if self.project_voices.get(project_name.strip().lower()):
            return "pinned"
        if self.by_project and self.voice_pool:
            return "pool"
        return "default"

    def voice_for(self, sess: Session, default_voice: str) -> str:
        if self.per_session_voice and sess.voice:
            return sess.voice
        return self.project_voice(sess.project_name) or default_voice

    # ── internals (call with lock held) ───────────────────────────────────

    def _next_ordinal_locked(self, project_name: str) -> int:
        used = {s.ordinal for s in self._sessions.values()
                if s.project_name == project_name}
        n = 1
        while n in used:
            n += 1
        return n

    def _pick_voice_locked(self, project_name: str, ordinal: int) -> str:
        own = self.project_voice(project_name)
        candidates = ([own] if own else []) + [v for v in self.voice_pool if v != own]
        if not candidates:
            return ""
        in_use = {s.voice for s in self._sessions.values()
                  if s.project_name == project_name and s.voice}
        for voice in candidates:
            if voice not in in_use:
                return voice
        return candidates[(ordinal - 1) % len(candidates)]

    def _expire_locked(self) -> None:
        cutoff = time.time() - self.ttl_sec
        stale = [k for k, s in self._sessions.items() if s.last_seen < cutoff]
        for k in stale:
            del self._sessions[k]
        if stale:
            log.info("expired %d idle session(s)", len(stale))

    # ── persistence (best-effort; losing it only loses ordinals) ──────────

    def _save_locked(self) -> None:
        if not self._persist_path:
            return
        try:
            payload = [vars(s) for s in self._sessions.values()]
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            self._persist_path.write_text(json.dumps(payload), encoding="utf-8")
        except OSError as exc:
            log.debug("registry save failed: %s", exc)

    def _load(self, path: Path) -> None:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            for row in payload:
                sess = Session(**row)
                self._sessions[sess.session_key] = sess
        except (OSError, ValueError, TypeError):
            pass
