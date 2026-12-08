# Agent voice notifications

Claude Code, Cursor and Codex speak when they finish, hit an error, or need you.
Turn it on with `tstack config tts on`, off with `cctts off`.

## What works where

The feature is split: a **direct path** that every platform has, and a **tray
daemon** that only Windows has. Most of the "smart" options live in the daemon.

| | macOS / native Linux | Windows (+ WSL) |
|---|---|---|
| speak on finish / error / question / permission | ✅ | ✅ |
| Kokoro, Chatterbox, edge-tts engines | ✅ | ✅ |
| offline floor when none are reachable | ✅ `say` (macOS) | ✅ SAPI |
| `template` and `self` summaries | ✅ | ✅ |
| `haiku` / `ollama` summaries | ❌ daemon-only — refused, not silently stored | ✅ |
| music ducking (`music`, `duck-level`) | ❌ daemon-only, pycaw/WinRT — refused | ✅ |
| `ccmute`, global hotkey, tray icon | ❌ | ✅ |
| `tstack config tts history`, `/ui` dashboard | ❌ | ✅ |
| per-session voices (`voices`) | ❌ | ✅ |

Anything marked ❌ now **refuses with a reason** rather than accepting a value
nothing will read. That was not always true: `tstack config tts music duck` used to
save happily on a Mac and do nothing.

## Commands

`tstack config tts` on its own prints the effective config.

| Command | What it does |
|---|---|
| `tstack config tts` / `show` | effective config (config.json + local.json) |
| `cctts` / `cctts on` / `cctts off` | quick status and toggle |
| `tstack config tts test [--source claude\|cursor\|codex]` | speak a fixed line. **Ignores any text you pass** |
| `tstack config tts engine kokoro\|chatterbox\|say\|auto` | which synthesiser to try first (`say` is macOS-only) |
| `tstack config tts voices` | list what the active engine can produce |
| `tstack config tts voices <name>` | play a sample in that voice |
| `tstack config tts voices english` | play every English Kokoro voice in turn, each saying its name |
| `tstack config tts voice-say <name\|system>` | the macOS system voice |
| `tstack config tts voice-pool english` | pool every English Kokoro voice (29 today) |
| `tstack config tts voice-pool <v1,v2,…>` | the daemon's per-session rotation (Windows) |
| `tstack config tts voice-by-project on\|off` | each project gets its own pool voice, the same one every time (Kokoro) |
| `tstack config tts voice-for [<project> <voice\|auto>]` | pin a Kokoro voice to a project, or list the pins |
| `tstack config tts voice <name>` / `voice-chatter <name>` | per-engine voice |
| `tstack config tts excitement <0-1>` | speaking rate |
| `tstack config tts events waiting,error,question,permission` | when it speaks |
| `tstack config tts message template\|hook` | fixed line, or read the last message raw |
| `tstack config tts summarizer template\|self` | what a "finished" announcement says |
| `tstack config tts template waiting\|error\|… "…"` | reword one announcement |
| `tstack config tts prefix claude\|cursor\|codex on\|off\|<label>` | who is speaking |
| `tstack config tts project on\|off` | include the project name |
| `tstack config tts reset` | back to defaults |

## What it says when the agent finishes

- **`template`** — the same sentence every time: *"Done in myproject. I'm
  waiting for you."* Needs nothing.
- **`self`** — the agent writes its own one-liner, so you hear *"Migrated the
  parser and all tests pass."* **No extra model call and no added latency**: the
  agent appends a hidden `<!-- speak: … -->` marker to its final message and the
  hook reads it. The marker is spoken whole, never cut to `maxChars`. If there is
  no marker, the first prose sentence is used instead, capped at 15 words and at
  `maxChars`, ending on a whole word.
- **`hook`** — reads the agent's last message out raw, truncated to `maxChars`.
  Blunt, but needs no instruction block.

A **question** (AskUserQuestion, or a notification with its own text) is read as its
first whole sentence, in every mode, never cut to `maxChars`. Only a question with no
sentence end is capped, at 30 words.

`self` **edits your instruction files.** `tstack config tts summarizer self` appends
a marker-delimited block to `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` so the
agent knows to write that line; `tstack config tts summarizer template` removes it
again. The block is bounded by `<!-- terminal-stack-tts-start -->` markers and
the file is backed up first.

The direct POSIX hook prefers `jq` when reading the final agent message and falls
back to Python when `jq` is absent. Codex's top-level `last_assistant_message` and
Claude-style transcript payloads produce the same self summary, including on a
minimal host without `jq`.

Applied to the **finish** event only. A question or a permission prompt keeps its
template, because a line written for "I'm done" is the wrong thing to say when
the agent is waiting on you.

`haiku` and `ollama` send the final message to a model for a one-sentence
summary. Both need the daemon; `haiku` also needs an API key, `ollama` a local
server. On a host without a daemon they are refused.

## Choosing a voice

```sh
tstack config tts voices              # what the active engine can produce
tstack config tts voices af_heart     # hear it
tstack config tts voice af_heart      # kokoro
tstack config tts voice-say Samantha  # macOS system voice
```

Nothing is hardcoded: kokoro is asked over `GET /v1/audio/voices` (68 in the
v0.8.0 image, and the set moves with the image) and macOS is asked with
`say -v '?'` (184 installed here, more from System Settings → Accessibility →
Spoken Content → Manage Voices). If the saved engine is kokoro but the container
is down, the macOS list is shown instead — offering a list you cannot hear is
worse than offering the one you can.

`voices` used to set the daemon's rotation pool. That is `voice-pool` now; the
old comma-separated form redirects rather than silently doing the wrong thing.

## A voice per project

The daemon can announce each project in its own Kokoro voice, so you know who is talking
before the name is read. The dashboard's Voices and Projects tabs
(`http://127.0.0.1:8890/ui`, `doc windows/tts-daemon`) do all of this with play buttons;
from the command line:

```sh
tstack config tts voices english                   # hear every English voice, in turn
tstack config tts voice-pool english               # let projects draw from all of them
tstack config tts voice-by-project on              # every project gets a pool voice
tstack config tts voice-for doc_soc2 af_heart      # pin one; it wins over the pool
tstack config tts voice-for doc_soc2 auto          # drop the pin
tstack config tts voice-for                        # list the pins
```

With `voice-by-project` on, an unpinned project's voice is chosen from `voice-pool` by a
hash of its name, so it is the same voice every day and on every machine. The pool's
default has four voices, so projects often share one; `voice-pool english` takes all 29
English ones (American and British, without the older `v0` takes), read from the engine.
The project name is the one spoken in the announcement, matched case-insensitively. Only
Kokoro takes a per-call voice: with Chatterbox, edge-tts or SAPI everything keeps the
engine's one voice. If per-session rotation is also on, the first session of a project
uses the project's voice and a second session the next free one.

Samples play through `terminal-stack-tts.exe voices`, one after another, on Windows and
from WSL alike; the daemon's own speak endpoint returns before the audio ends, so a run
of samples through it would talk over itself.

## Three engines on a Mac, and which one fits

```sh
tstack config tts engines     # macOS only; derives a recommendation for this Mac
```

It reports the architecture, core count, memory, installed system voices, and
whether Docker, kokoro and mlx-audio are actually present — then recommends,
because the right answer depends on the machine rather than on taste.

| | `say` | kokoro in Docker | kokoro via mlx-audio |
|---|---|---|---|
| Setup | none | `tstack services up kokoro` | `pip install mlx-audio` |
| Runs on | the OS | container CPU | the GPU, via Metal |
| Same voice on Linux/Windows? | no | **yes** | no |
| Apple Silicon | fine | **no GPU passthrough** | native |
| Voices | 184 installed here | 68 in the image | the Kokoro set |

The trap in the middle column is worth stating plainly: **Docker Desktop gives
the container no GPU on Apple Silicon**, so the shipped kokoro image runs on the
CPU a model the machine could run on its GPU. That does not make it wrong — one
voice across a Mac, a Linux box and a Windows machine is a real reason to keep it
— but it is not the fast option, and mlx-audio is the same model without the
penalty.

mlx-audio needs no new code path, because it speaks the same OpenAI protocol:

```sh
pip install mlx-audio
mlx_audio.server --host 127.0.0.1 --port 8880
tstack config tts model kokoro mlx-community/Kokoro-82M-bf16
tstack config tts engine kokoro
```

The `model` line is the whole difference. The Docker image answers to the literal
string `kokoro`; mlx-audio wants the HuggingFace repo id and rejects anything
else. Everything downstream — voice lists, samples, speed, the voice pool —
works unchanged.

## Which engine actually speaks

Tried in order, first one that works wins:

1. **Kokoro** — `http://127.0.0.1:8880`. Either the Docker container **you** run
   or mlx-audio; nothing here installs either. `tstack config tts engines` on a
   Mac compares them.
2. **Chatterbox** — `http://127.0.0.1:8881`, same deal.
3. **edge-tts** — `pip install edge-tts`. A cloud voice; needs network.
4. **the offline floor** — `say` on macOS, SAPI on Windows. Neither needs a
   running service; SAPI also needs no player, which matters because the
   Windows playback path requires `ffplay`. Linux has no floor: if every
   engine is down there, it is silent.

The wizard probes all of these and tells you which are reachable before you
choose. If you hear the system voice instead of your usual one, the floor caught
a fallback — Kokoro is probably down. A once-a-day notice says so.

## What it deliberately does not announce

- **Claude sessions an SDK client drives.** An editor plugin such as Obsidian's
  Claudian runs `claude` through the Agent SDK with your user settings, so it
  gets the same hooks as a terminal session. It also opens a new session per chat,
  so each one spoke with its own ordinal and voice ("forge42 two", "forge42
  three"). Claude Code tells the hooks which one is running through
  `CLAUDE_CODE_ENTRYPOINT` (`cli`, `sdk-ts`, `sdk-py`), and an `sdk*` session is
  silent unless `sources.claude.speakSdk` is `true` in `~/.claude/tts/local.json`.
- **The idle reminder.** About a minute after a turn ends, Claude sends an
  `idle_prompt` Notification. Stop has already said the turn finished, and every
  notification used to become a question, so one turn was announced twice:
  *"finished"*, then *"I have a question for you"*. It is dropped now. Other
  notifications, such as a permission prompt, still speak.
- **Turns a background task started.** When a background task or agent finishes,
  Claude opens a new turn to tell the session, and that turn's Stop used to be
  announced like an answer to you: "waiting on the suite", then "the suite
  passed", for one prompt. It was 43% of everything spoken. Only the turns you
  start announce themselves now; an error from a background turn still speaks.
  Set `sources.claude.speakBackground` to `true` in `~/.claude/tts/local.json` to
  hear them again.

## It went quiet

- **`~/.claude/tts/local.json` with `"enabled": false`** overrides everything and
  is the most common silent killer. `tstack config tts` shows the effective value.
- **A Windows-standalone install reporting a setting you never chose.** The two
  stores spell the TTS block differently: chezmoi `[data]` is flat
  (`ccTtsKokoroVoice`), the mirror nests (`ccTts.kokoro.voice`) because the daemon
  reads that file too. Until 08/28/2026 the reader derived the nested name wrongly
  for every key below the top level, missed, and served the default instead — so a
  voice, URL, template or timeout set on Windows read back as the shipped default
  with nothing reporting a problem. `tstack config show` now names the layer each
  value came from, which is what makes this visible rather than merely fixed.

- **A `chezmoi apply` from the wrong side.** On combined WSL+Windows, run
  `tstack config tts …` from **WSL** — a pwsh save writes only the `config.json`
  mirror, so the next WSL apply renders the setting back off. This removed all
  five Claude TTS hooks once, with no error.
- **`ccTtsEnabled` off** removes the hooks entirely on the next apply, which is
  different from `ccmute` (instant, no apply, Windows only).

Windows extras — the tray, the dashboard, mute, duplicate suppression, the WSL
firewall path — are in `doc windows/tts-daemon`.

See also `doc common/claude-code`, `doc tstack config`.

## WSL and Windows disagree on whether voice is on

On a combined machine the WSL hooks hand each event to the Windows
`terminal-stack-tts.exe`, which applies the Windows config. If Windows has voice
off (or the event filtered) the exe says so with exit 75 - only when a WSL hook
asks - and the hook falls through to the WSL-side engines, so WSL's own setting
wins for WSL sessions. A mute is honoured by both. This needs an exe built after
09/30/2026: `tstack config tts daemon restart` rebuilds it.

