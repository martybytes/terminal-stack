"""List Kokoro's voices and play samples of them, one after another.

`terminal-stack-tts.exe voices` is the one sample player both shells use. The daemon's
`/v1/speak` answers before the audio ends, so a run of samples through it would talk
over itself, and WSL usually has no audio player of its own. Playing in-process here,
blocking per voice, is what lets `voices english` walk the whole set in order.

The list comes from the engine (`/v1/audio/voices`), never a table in this repo: the
image adds and renames voices between releases.
"""

from __future__ import annotations

import json
import re
import urllib.request

from .config import Config

# American (a) and British (b) English, female (f) or male (m). The `_v0` entries are the
# previous model's takes on voices the current set already has, so they are left out of
# "english" (they can still be played or pinned by name).
ENGLISH = re.compile(r"^[ab][fm]_(?!v0)[a-z0-9]+$")


def kokoro_voices(cfg: Config, timeout: float = 5) -> list[str]:
    url = str(cfg.get("kokoro.url", "http://127.0.0.1:8880")).rstrip("/")
    with urllib.request.urlopen(f"{url}/v1/audio/voices", timeout=timeout) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    rows = body.get("voices", body) if isinstance(body, dict) else body
    names = []
    for row in rows or []:
        name = row.get("id") or row.get("name") if isinstance(row, dict) else row
        if isinstance(name, str) and name:
            names.append(name)
    return sorted(set(names))


def english(names: list[str]) -> list[str]:
    return [n for n in names if ENGLISH.match(n)]


def describe(name: str) -> str:
    accent = {"a": "American", "b": "British"}.get(name[:1], "other")
    sex = {"f": "female", "m": "male"}.get(name[1:2], "")
    return f"{accent} {sex}".strip()


def resolve(cfg: Config, wanted: str) -> list[str]:
    """`english`, `all`, a comma list, or one name; refuses a name Kokoro lacks."""
    names = kokoro_voices(cfg)
    if wanted == "english":
        return english(names)
    if wanted == "all":
        return names
    picked = [w.strip() for w in wanted.split(",") if w.strip()]
    missing = [w for w in picked if w not in names]
    if missing:
        raise ValueError("no Kokoro voice named " + ", ".join(missing))
    return picked


def play_samples(cfg: Config, voices: list[str], out=print) -> int:
    """Speak a short line in each voice, waiting for each to finish. Kokoro only: a
    fallback engine would play a different voice under this one's name."""
    from .playback import Playback, preload
    from .synth import Synth

    preload()
    synth = Synth(cfg)
    player = Playback()
    failed = 0
    for i, voice in enumerate(voices, 1):
        out(f"[{i}/{len(voices)}] {voice}  ({describe(voice)})")
        spoken = voice.split("_", 1)[-1]
        media = synth._synth_kokoro(f"Hello, I am {spoken}. This is how I sound.", voice)
        if media is None or not player.play(media):
            out("    could not play this one")
            failed += 1
    return 1 if failed == len(voices) else 0
