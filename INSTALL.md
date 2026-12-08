# Install

Two paths. Pick the one matching how much trust you have in the scripts.

## Scripted (fastest)

### Quick install (one-liner per environment)

The fastest path: a single command per environment, runnable from a fresh box. Installs prereqs, clones the repo, runs the bootstrap, and ends with `tstack apply` (`chezmoi apply`, with any conflict explained and your version backed up first). Idempotent.

```powershell
# Windows 11 — PowerShell 7+
irm https://raw.githubusercontent.com/martybytes/terminal-stack/main/install.ps1 | iex
```

```sh
# WSL Ubuntu — run after the Windows one-liner
curl -fsSL https://raw.githubusercontent.com/martybytes/terminal-stack/main/install-wsl.sh | bash

# Native Linux (Debian/Ubuntu or Arch/Omarchy)
curl -fsSL https://raw.githubusercontent.com/martybytes/terminal-stack/main/install-linux.sh | bash

# macOS
curl -fsSL https://raw.githubusercontent.com/martybytes/terminal-stack/main/install-mac.sh | bash
```

**Clone location.** Each installer **prompts** for where to put the repo, pre-filled with the per-platform canonical default (Windows `%LOCALAPPDATA%\terminal-stack\stack`; **WSL, Linux and macOS** all use `~/.local/share/terminal-stack`. WSL keeps its clone on the Linux filesystem, not the `/mnt/c` mount -- drvfs made `git status` 1634 ms there against 3 ms on ext4). Press Enter to accept, or set `$env:TERMINAL_STACK_DIR` (PowerShell) / `TERMINAL_STACK_DIR=…` (bash) to skip the prompt. If an existing clone sits at an old location, the installer offers to move it to the canonical path (git state intact). The WSL installer auto-detects your Windows username via `cmd.exe` interop, so it runs without prompts under `curl | bash`.

Two guards on that choice, both there because the alternative bit us:

- **Not inside a workspace root.** If the target sits under a detected workspace (`C:\DATA\Workspace`, `~/workspace`, …), the installer warns and offers the canonical path instead — `wso migrate` derives destinations from a repo's `origin` and will otherwise relocate the runtime clone to a tier path, orphaning the install. Answer `n` to override; a dev clone already at a tier path is exempt.
- **A stale pin is ignored, not obeyed.** `profile.local.ps1` is dot-sourced by `$PROFILE`, so a `TERMINAL_STACK_DIR` written by an earlier install is set in *every* pwsh session — `irm … | iex` never starts clean. If that persisted pin points at a path with no clone, the installer says so, falls back to the canonical default, and removes the dead line (backed up first). A pin you export for one run is not in that file and is always honoured.

**Cleaning up old installs.** After cloning, the installer scans for **old terminal-stack clones at other paths** and **retired leftover files** (`command-reference.{md,txt,html}`, `~/.local/bin/wzr`, `~/.wezterm-ref`) and offers a checklist — safe items pre-ticked, one confirmation before anything is removed, your per-machine files (`~/.zshrc.local`/`profile.local.ps1`, `~/.doc.local`, `*.local.md`) never touched. Preview without deleting via `TS_DRY_RUN=1`. This is also what prevents the "I re-installed but `doc` still isn't found" trap: a stale `chezmoi sourceDir` pointing at an old clone is repointed automatically.

**Install wizard.** The bootstraps run a short wizard, each prompt skippable via an env var (so scripted installs stay non-interactive — the questionnaire reads `/dev/tty` directly -- never stdin, which on a piped installer IS the script -- and degrades to its defaults when no terminal is attached). Your answers are **saved** (chezmoi `[data]` on WSL/Linux/macOS; `%LOCALAPPDATA%\terminal-stack\config.json` on Windows) so `tstack update` keeps honoring them and `tstack config` can change them later.

Every question works the same way: the default is **marked with `>` and captioned "press Enter"**, an option's **name works wherever its number does** (`dark`, `stable`, `none`), and anything it doesn't recognise **asks again** rather than quietly taking the default — after three tries it gives up and takes the default, so an automated caller can't hang.

- **How much of this you want** — the FIRST question, because everything below is
  downstream of it and asking fourteen questions of someone who wanted a prompt
  is how people close the tab. It opens by rendering the prompt you would get.

  | | what it installs | what it leaves alone |
  |---|---|---|
  | `prompt` | Starship and a Nerd Font | your shell config, aliases, terminal, keys — everything |
  | `shell` | + the managed zsh/tmux/WezTerm configs and the CLI tools | the agents, the services, voice, memory |
  | `full` (default) | + agent wiring, Docker services, voice notifications, memory | — |

  On `prompt` every remaining answer is pinned to its off/default value rather
  than asked, and the review screen lists them so that is visible rather than
  implied. Skip with `TS_PROFILE=prompt|shell|full`.

  **Not a saved setting**, deliberately: it decides what the rest of the wizard
  asks and what those answers default to, and every one of those is saved on its
  own. A stored `profile` would be a second copy of state that can disagree with
  the settings it produced, and re-running the wizard should ask again — the
  answer is about what you want now, not about what this machine is.
- **Will you write code on this machine?** — decides which half of the app
  catalog is pre-ticked, and whether the agent and memory questions are asked at
  all. A server wants monitors, disk and network tools; a laptop wants the
  runtimes, git tooling and the agent CLIs. git tooling (delta, gh, lazygit) is
  in **both** — it earns its place on a box you deploy from. Everything stays
  individually tickable either way; the answer sets defaults, never the menu.
  Skip with `TS_DEVELOPMENT=yes|no`.
- **Which prompt** — `terminal-stack` (default) is this repo's own two-line
  Starship config; any other value is one of Starship's twelve built-in presets.
  Asked on every scope -- it is the one thing all three have in common, and on
  `prompt` it is very nearly the whole install. Available any time afterwards
  with **`tstack config prompt list`**, which renders every option live — a preset
  name tells you nothing, and this is a decision about what you look at all day.
  Skip with `TS_STARSHIP_PRESET=tokyo-night`.

  The presets are not vendored: `starship preset <name>` runs at apply time, so
  they stay Starship's rather than freezing at whatever upstream shipped the day
  they were copied. Both sync paths render it on the Windows side too.
- **Leader key** (WezTerm) — `Ctrl+\` (default: no OS, shell or app the stack installs claims it), `Ctrl+Space` (the old default; macOS and PSReadLine both want it), `Ctrl+A`, `Ctrl+B`, `Alt+Space`, or a custom `mod-key` chord (e.g. `ctrl-x`). Keys with no printable spelling are stored by name, so `Ctrl+\` is `ctrl-backslash` — type it either way and the wizard spells it for you, because as a literal `\` it cannot survive the settings store or the generated `.wezterm.lua`. Skip with `TS_LEADER=ctrl-a`.
- **Theme** — `dark` (Catppuccin Mocha, default), `light` (VS Code Light Modern), or `follow` (track the OS light/dark setting; WezTerm switches live, the Starship/tmux palette is baked at apply and refreshed by `tstack update`/`tstack config`). Skip with `TS_THEME=dark|light|follow`.
- **Terminal emulator** (Windows, macOS and desktop Linux — WSL and headless hosts never install one) — a tick-list, so each is individually opt-in and `[n]one` is one keystroke away. **WezTerm nightly**, **WezTerm stable** and (macOS/Linux) **Ghostty** are separate ticks. Whatever is installed starts ticked on its detected channel; on a fresh machine **nightly is pre-selected**, because upstream's newest stable is `20240203` — February 2024, with no cut since — and this stack's Lua config targets current builds.

  The prompt shows the facts rather than just a default: your installed build and its date, the newest build on each channel, and a count of what changed in between.

  ```
  Terminal emulator:
    Installed: WezTerm 20240203-110809-5046fc22 (stable, 2024-02-03)
    Latest:    nightly built 2026-08-23  | stable 20240203-110809-5046fc22 (2024-02-03)
    Since your build: Changed 20  New 32  Fixed 74  Updated 9
    [ ]  1) WezTerm nightly  (current builds; what this stack configures)
    [x]  2) WezTerm stable  (20240203 — upstream has not cut one since)
    [x]  3) Ghostty  (GPU-accelerated, platform-native UI)
  Toggle a number, [a]ll, [n]one, Enter to continue, [s]kip:
  ```

  **Nothing is automatic.** Nothing installs unless you tick it, and neither channel ever upgrades on its own — `tstack update` reports and offers, `tstack config wezterm` changes it on demand. Ticking both WezTerm rows installs nightly and says so: the two packages install to the same place, so they cannot coexist, and switching channel removes the other first. If the new channel then fails to install, the removed one is put back, so a failed switch never leaves you without a terminal. On Windows, winget's nightly manifest usually fails its hash check (it pins a hash its rolling URL has outgrown), so nightly falls back to upstream's own `WezTerm-nightly-setup.exe` from the GitHub nightly release, checked against the `.sha256` upstream publishes beside it.

  Skip the prompt with `TS_TERMINALS=wezterm-nightly,ghostty` / `TS_TERMINALS=wezterm-stable` / `TS_TERMINALS=none`; `TS_WEZTERM=nightly|stable|skip` still maps across. Change it later with **`tstack config wezterm install <stable|nightly>`**, which removes the other channel for you; `tstack config wezterm` (or `tstack wezterm`) shows your build, both channels' newest, and what changed in between. Rationale in `docs/decisions.md` § "Why the WezTerm channel is a question, and why it is not a saved setting".
- **WezTerm multiplexer** — whether panes are hosted by `wezterm-mux-server` instead of the GUI, so a GUI crash leaves every pane alive and relaunching WezTerm reattaches. Defaults to **off**: the mux server loads its own copy of `.wezterm.lua`, so config changes then need `tstack mux restart` (which kills every pane), and mux panes can't render the per-pane Claude tint. Skipped on headless servers (no GUI to host). Change it any time with `tstack mux on|off`. Skip with `TS_WEZ_MUX=on|off`.
- **Restore last session** — whether launching WezTerm reopens the workspace you last had (panes, layout and scrollback) or starts clean. Defaults to **off**; the autosave runs either way, so `Ctrl+\` `L` still restores by hand and `tstack config restore on` flips it later. Skipped on headless servers. Skip with `TS_WEZ_RESTORE=on|off`.
- **Apps** — five ways to answer: the **recommended set**, **everything**, **whole groups**, **individual tools**, or **none**. The Nerd Font, Starship, chezmoi, git and zsh are always installed regardless. Skip the question with `TS_APPS=recommended|all|none|id,id,…`.

  The catalog is grouped so you can take a category without reading 30 lines:

  | Group | Tools |
  |---|---|
  | `shell` | tmux, eza, bat, tree, zoxide, fzf, atuin, herdr |
  | `search` | ripgrep, fd |
  | `disk` | duf, ncdu, dust, gdu |
  | `system` | btop, bottom, glances, nvtop, lazydocker |
  | `network` | bandwhich, gping, rclone |
  | `git` | delta, gh, ghq, lazygit |
  | `editors` | micro, neovim, glow, zed, tldr, yazi (+ prettymark on Windows) |
  | `runtimes` | fnm (Node version manager), node |
  | `python` | python, uv, pipx, ruff, ipython, httpie, poetry, pre-commit |
  | `ai` | claude, codex, cursor-agent, grok, gemini, pi |

  **choose whole groups** ticks groups — *all* of them start ticked, `ai` included; **choose individual tools** walks the groups one tick-list at a time, or takes a comma-separated list if you already know what you want. Anything in the recommended set starts ticked, so pressing Enter through the walk lands exactly on the recommended set.

  **`herdr` is offered and never pre-ticked.** It is a terminal multiplexer that
  hosts coding agents, and it sits beside tmux rather than replacing it, so it is
  the one `shell` entry no default set selects for you. It does not come from a
  package manager either: herdr.dev's own installer runs on every platform, since
  there is no stable winget manifest and a brew-managed copy could not switch
  release channel. Tick it and the wizard then asks one more question, whether the
  stack should manage herdr's `config.toml` (default no). See `doc herdr`.

  **The `ai` group defaults to all six and is still a question** — every agent CLI starts ticked, and every one stays individually untickable. None of them come from a package manager:

  | CLI | How it installs | Needs Node? |
  |---|---|---|
  | `claude` | official installer (`claude.ai/install.sh`) | no |
  | `grok` | official installer (`x.ai/cli/install.sh`) — a standalone binary | no |
  | `cursor-agent` | official installer (`cursor.com/install`) | no |
  | `codex` | npm `@openai/codex` | **16+** |
  | `gemini` | npm `@google/gemini-cli` | **20+** |

  The two npm ones are gated on the Node version and say what to do rather than failing — install `fnm` from the `runtimes` group and they work. There is deliberately no brew fallback for `gemini`: the `gemini-cli` formula is deprecated upstream and scheduled for removal, so it would hand you a dead end.

  **`python` and `runtimes`** are ordinary groups asked the same way. `fnm` is chosen over nvm because nvm costs 200-500ms of shell startup and fnm about 10ms, and it reads `.nvmrc`/`.node-version` so per-project pins keep working; picking it also installs the current Node LTS, since the manager alone gives you no runtime.

  Groups are a picker concern only; the saved selection stays a flat list, so no new config key is involved.

  After installing, the wizard prints what each tool actually resolved to and its version — an installer that failed quietly shows up as `NOT FOUND on PATH` rather than being assumed to have worked.

- **Want to start over?** **`tstack reinstall`** pulls the latest stack and runs this platform's installer again from the local clone - the same thing as the one-liner, with no download and no clone-location questions.
- **Changed your mind later?** `tstack config apps` re-asks just the apps question; **`tstack config wizard`** replays the *entire* questionnaire — leader, theme, terminal emulator, apps, mux, restore, TTS, agent tools — and persists all of it. `TS_ASSUME_YES=1 tstack config wizard` takes the defaults without prompting.
- **Claude Code voice notifications** — off unless a local Kokoro TTS server answers on `http://127.0.0.1:8880`, in which case enabling is the default. Skip with `TS_CC_TTS=on|off`.
- **TTS tray daemon** (asked only when voice notifications were enabled, on Windows/WSL, never headless) — route announcements through a small native daemon that names the session ("terminal-stack finished — added the retry logic"), queues and coalesces simultaneous completions, and ducks (or pauses) your music while speaking. Defaults to **direct EXE playback**; enabling voice builds one console-free `terminal-stack-tts.exe` using a temporary Python venv, while choosing the daemon also adds autostart and the tray/session features. Python 3.10+ is a build dependency only — no persistent venv or Python runtime remains under `%LOCALAPPDATA%\terminal-stack\tts-daemon`. Change later with `tstack config tts daemon on|off`; hooks launch a detached direct worker in the same EXE whenever the daemon is unreachable. Skip with `TS_CC_TTS_DAEMON=on|off`. The daemon also hosts the dashboard (tray: Open dashboard, or `http://127.0.0.1:8890/ui`) for live activity, the log, and settings. Details: `doc windows/tts-daemon`.
- **Workspace directory** — pre-filled with the autodetected candidate (`C:\DATA\Workspace` / `~/Documents/Workspace` / `~/workspace` / `~/Workspace`). Press Enter to accept. Persisted to `~/.zshrc.local` (zsh) or `Documents\PowerShell\profile.local.ps1` (pwsh) *only* when it differs from the autodetect. The answer must be an absolute path to a directory that already exists — anything else is asked again, never saved; on a rerun the default is the root `ws` uses today. Skip with `WORKSPACE_DIR=/path` / `$env:WORKSPACE_DIR` (ignored with a warning when it is not such a directory).

Then a **review** — every answer listed, with `[P]roceed / [e]dit / [q]uit`. Nothing has been installed or written at that point, so `e` re-asks the questions and `q` leaves the machine untouched. The review is skipped when there is nothing to review (every answer came from an env var) or with `TS_ASSUME_YES=1`, which works on every platform now.

**Headless servers.** On a host with no graphical session (a server reached over ssh/PuTTY), the bootstrap auto-detects "headless", tells you so, and lets you confirm or flip it; force it with `TS_HEADLESS=1` (or `=0` for a desktop). Headless mode **skips the Nerd Font download and the WezTerm leader-key prompt** — there's no GUI terminal to use them — while still installing tmux, Starship, zsh, and the CLI tools. (WSL is treated as a desktop: it renders in a Windows GUI terminal.)

Change any of these later with **`tstack config`** (interactive menu) or one-shot — `tstack config theme follow`, `tstack config leader ctrl-a`, `tstack config apps`, `tstack config restore on`, `tstack config show`. In a combined Windows+WSL setup, run `tstack config` from WSL (its `chezmoi apply` is authoritative for the Windows-side files).

**If something looks wrong** — `doc: command not found` after an update, a clone you moved, leftover old clones — run **`tstack doctor`** (read-only health check) and **`tstack doctor --repair`** to repoint chezmoi's `sourceDir`, move a legacy-path clone to the canonical location, re-apply, and clean up. If the canonical location is *already* occupied, `--repair` switches to the clone that lives there and offers the other one for removal — a case that used to have no way forward. The installers run the same check automatically at the end.

If you want to walk through each step instead (recommended for first-time inspection, or when chezmoi would clobber an existing hand-edited dotfile), keep reading.

### Step-by-step (same end result, with intermediate stops)

For a fresh Windows 11 + WSL2 machine, follow sections 1 → 4 below. For a native Linux box (Debian/Ubuntu), skip sections 1–2 and follow section 2L (Linux) → 3 → 4. For a macOS host, skip sections 1–2 and follow section 2M (macOS) → 3 → 4. The WSL bootstrap will prompt for your Windows username (it pre-fills the value reported by `cmd.exe` via interop, so usually you can just press Enter); the Linux and macOS bootstraps have no Windows-side prompts.

### 1. Windows side

Open PowerShell 7 (`pwsh`) and run (adjust the path if you cloned elsewhere — the default for the one-liner installer is `$env:LOCALAPPDATA\terminal-stack\stack`):

```powershell
cd $env:LOCALAPPDATA\terminal-stack\stack
.\bootstrap\windows-bootstrap.ps1
```

It runs the wizard (leader key / theme / terminal emulator / mux / apps / TTS + optional tray daemon / workspace — see **Install wizard** above; set `$env:TS_PROFILE`/`TS_DEVELOPMENT`/`TS_STARSHIP_PRESET`/`TS_LEADER`/`TS_THEME`/`TS_TERMINALS`/`TS_WEZ_MUX`/`TS_WEZ_RESTORE`/`TS_APPS`/`TS_CC_TTS`/`TS_CC_TTS_DAEMON`/`TS_SERVICES` to skip prompts), shows the review, and only then installs:
- **Always:** JetBrainsMono Nerd Font (upstream's latest release, installed per user, no admin), Starship (`Starship.Starship`), chezmoi (`twpayne.chezmoi`)
- **WezTerm, if you ticked it:** `wez.wezterm.nightly` or `wez.wezterm`, whichever channel you picked. Switching channel uninstalls the other package first — they install to the same place — and reinstalls it if the new channel fails. A failed winget nightly (usually a stale manifest hash) falls back to upstream's GitHub installer. Ghostty is not offered on Windows — this stack configures it on macOS only
- **Selected apps** (recommended set by default): eza, fzf, bat, delta, ripgrep, zoxide, glow, micro, neovim, gh, ghq, lazygit, prettymark; optionally `zed` (one winget install)

It saves your choices to `%LOCALAPPDATA%\terminal-stack\config.json`. Any package that failed is **listed again at the end with the command to retry it**, so a failure can't scroll past unnoticed. Pass `-WhatIf` to preview without installing. UAC prompts on machine-scope installs; approve each.

### 2. WSL side

Open WSL Ubuntu (substitute your Windows username for `<you>`):

```sh
wsl -d Ubuntu
cd ~/.local/share/terminal-stack
bash ./bootstrap/wsl-bootstrap.sh
```

This installs:
- zsh + git + curl + unzip
- oh-my-zsh (unattended)
- Sets login shell to zsh for current user
- chezmoi (curl installer to `~/.local/bin/`)
- Starship (curl installer to `/usr/local/bin/`)
- `fonts-jetbrains-mono` (regular variant) + Nerd Font variant zip
- eza, zoxide, fzf, bat (with `batcat` → `bat` symlink), git-delta, ripgrep
- tmux

Re-run as needed; the script is idempotent.

### 2L. Linux side (native Debian/Ubuntu or Arch/Omarchy, instead of WSL)

For any native Debian/Ubuntu or Arch-family host. The bootstrap reads
`/etc/os-release` and routes to `bootstrap/_common-debian.sh` (apt) or
`bootstrap/_common-arch.sh` (pacman) on its own; nothing extra to pass.

**On Omarchy the login shell stays bash.** That is deliberate - Omarchy's
aliases, functions and shell init all hang off `~/.bashrc`, and `chsh` would
silently take them away. Run `zsh -l` for the stack's zsh, or point your
terminal at it. See `docs/omarchy.md` for the full division of labour:

```sh
git clone <repo-url> ~/.local/share/terminal-stack    # or your chosen path
cd ~/.local/share/terminal-stack
bash ./bootstrap/linux-bootstrap.sh
```

Installs the same toolchain as the WSL bootstrap (zsh, oh-my-zsh, chezmoi, Starship, Nerd Font, modern CLI tools), writes `~/.config/chezmoi/chezmoi.toml` with `sourceDir` pointing at the clone, and skips all Windows-side handling. The post-apply sync hook self-no-ops when `/mnt/c/Users/` is absent, so `chezmoi apply` Just Works.

Override the source path via env var if you cloned elsewhere:

```sh
SOURCE_DIR=/srv/dotfiles/terminal-stack bash ./bootstrap/linux-bootstrap.sh
```

Re-run as needed; the script is idempotent.

### 2M. macOS side (instead of WSL/Linux)

For a MacBook or any macOS host:

```sh
git clone <repo-url> ~/.local/share/terminal-stack    # or your chosen path
cd ~/.local/share/terminal-stack
bash ./bootstrap/mac-bootstrap.sh
```

Installs via Homebrew (installing Homebrew itself first if absent):
- zsh, git, tmux
- oh-my-zsh (unattended)
- chezmoi, Starship
- eza, zoxide, fzf, bat, git-delta, ripgrep
- JetBrainsMono Nerd Font (`--cask font-jetbrains-mono-nerd-font`)
- Terminal emulators, if you ticked them: `--cask wezterm@nightly` or `--cask wezterm` (your pick) and/or `--cask ghostty`

Both WezTerm casks are offered and **nightly is pre-selected** — upstream's newest stable is `20240203-110809`, February 2024. Switching channel uninstalls the other cask first, since both ship `/Applications/WezTerm.app`. Each emulator is a separate tick (`TS_TERMINALS=wezterm-nightly,ghostty|none`); an already-installed one is upgraded rather than reinstalled, and never without being asked. `tstack config wezterm` shows your build, both channels' newest, and what changed. Headless Macs skip the emulator and font casks entirely — there is no window server to render them.

It also writes `~/.config/chezmoi/chezmoi.toml` with `sourceDir` pointing at the
clone (auto-detected from the script's own location). macOS keeps the system
`/bin/zsh` as the login shell; the Windows-side `windows/**` subtree is skipped
automatically because `/mnt/c/Users/` doesn't exist.

Override the source path via env var if you cloned elsewhere:

```sh
SOURCE_DIR=~/dotfiles/terminal-stack bash ./bootstrap/mac-bootstrap.sh
```

Re-run as needed; the script is idempotent.

### 3. Apply chezmoi

The WSL bootstrap already wrote `~/.config/chezmoi/chezmoi.toml` with `sourceDir` and `[data].windowsUsername`. Just apply:

```sh
# Inside WSL
~/.local/bin/chezmoi apply -v
```

> On a machine where a managed file has been hand-edited, run `tstack apply`
> instead. It lists what differs, says what each answer costs, and copies your
> version to `<file>.bak.YYYYMMDD` before overwriting it; a bare `chezmoi apply`
> asks a one-line question and keeps no backup. `tstack apply --overwrite` takes
> the stack's version everywhere, backing yours up. See `doc tstack`.

The Linux and macOS bootstraps likewise write `~/.config/chezmoi/chezmoi.toml`
(no `windowsUsername` — there's no Windows side). If you skipped the bootstrap,
write it by hand — chezmoi expands a leading `~` but **not** `$HOME`, so use a
tilde or an absolute path:

```sh
mkdir -p ~/.config/chezmoi
echo 'sourceDir = "~/.local/share/terminal-stack"' > ~/.config/chezmoi/chezmoi.toml  # adjust path
chezmoi apply -v
```

(macOS and native Linux skip the Windows side automatically: the `run_after` hook's `/mnt/c/Users/<user>/` existence check noops when the path doesn't exist.)

For per-machine overrides (peer-sync helpers, server-role aliases, anything that shouldn't propagate via the shared repo), copy `~/.zshrc.local.example` to `~/.zshrc.local` and edit. `dot_zshrc` sources it at the end if present.

### 4. Reopen WezTerm

Open a new WezTerm tab — auto-reload picks up the new `.wezterm.lua`. Open a pwsh tab and a `Alt-L → WSL zsh` tab to confirm starship renders correctly with the Nerd Font.

On macOS, quit and relaunch WezTerm so it sets JetBrainsMono Nerd Font from the freshly-applied `~/.wezterm.lua`, then open a new tab and confirm the Starship two-line prompt renders with glyphs. WezTerm itself must be set to a Nerd Font for the launch-window prompt; the config does that automatically.

**macOS — free the keybinding keys.** macOS intercepts the directional pane F-keys before they reach the terminal, and `Ctrl+Space` too if you chose it as the leader, so out of the box `F1`–`F6` look dead. One System Settings toggle fixes it, two with a `Ctrl+Space` leader:

- **F-keys** → System Settings → Keyboard → enable **"Use F1, F2, etc. keys as standard function keys"** (or hold **Fn** + F1…F6). The bare F-row is otherwise hardware media keys (brightness, Mission Control, …).
- **`Ctrl+Space` (only if that is your leader)** → System Settings → Keyboard → Keyboard Shortcuts → **Input Sources** → uncheck **"Select the previous input source"**. That system shortcut swallows `Ctrl+Space` system-wide, which also disables the leader `1`–`6` F-key fallback. The default `Ctrl+\` leader needs nothing.

Then `Ctrl+\ r` in WezTerm to reload, and the bindings in the command reference work.

### Developing WezTerm config

WezTerm reads `%USERPROFILE%\.wezterm.lua` and `%USERPROFILE%\.wezterm\pane_nav.lua`, **not** the git clone. After editing `windows/.wezterm.lua.tmpl` or `windows/.wezterm/pane_nav.lua` in your dev checkout, deploy and reload:

```powershell
& C:\path\to\terminal-stack\scripts\sync-windows.ps1 -SourceDir C:\path\to\terminal-stack
```

The canonical install (`%LOCALAPPDATA%\terminal-stack\stack`) resolves without any pin — set `$env:TERMINAL_STACK_DIR` in `profile.local.ps1` only when working against a **non-canonical** location, e.g. a dev clone at a workspace tier path (which is otherwise invisible to `tstack update` and the resolvers). Changes to `.wezterm.lua` usually auto-reload; press **`Ctrl+\` `r`** after `pane_nav.lua` edits. Full loop, optional file-watcher, macOS path, and symlink trick: `docs/developing-wezterm.md`.

## Manual

For when you want to understand each step. Every command is annotated; numbered headings just keep the steps ordered.

### Phase 0 — Detect environment

Confirm versions and existing state:

```powershell
$PSVersionTable.PSVersion                # expect 7.6+
wsl -l -v                                # confirm Ubuntu present
winget --version                         # confirm winget available
```

```sh
# Inside WSL
cat /etc/os-release | grep PRETTY_NAME   # confirm Ubuntu 26.04 or similar
```

### Phase 0.5 — WSL prereqs

```sh
sudo apt-get update
sudo apt-get install -y zsh git curl unzip
sh -c "$(curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh)" "" --unattended
chsh -s /usr/bin/zsh
sh -c "$(curl -fsLS get.chezmoi.io)" -- -b "$HOME/.local/bin"
```

Log out and back in (or close/reopen the WSL terminal) so the new login shell takes effect.

### Phase 1 — WezTerm (Windows)

```powershell
winget install --id wez.wezterm.nightly --exact --silent   # or wez.wezterm for stable
wezterm.exe --version
```

Optional — the rest of the stack works without it, under Windows Terminal or an
existing WezTerm. Either channel is fine; the stack asks rather than choosing for
you, and `tstack config wezterm` compares what you have against both channels.

### Phase 2 — `.wezterm.lua`

Will land via `chezmoi apply` in step "Apply chezmoi" at the bottom of this manual path.

### Phase 3 — JetBrainsMono Nerd Font

```powershell
# Windows: upstream's latest release, per user. Not winget: DEVCOM.JetBrainsMonoNerdFont
# was stuck at 3.3.0, and newer icons render as boxes. If you have it, remove it
# first from an elevated prompt: winget uninstall --id DEVCOM.JetBrainsMonoNerdFont --exact
. .\bootstrap\_config.ps1; Install-TsNerdFont
```

```sh
# WSL — both apt regular and the Nerd Font zip from upstream
sudo apt-get install -y fonts-jetbrains-mono
mkdir -p ~/.local/share/fonts/JetBrainsMonoNerdFont
curl -fL -o /tmp/jbm-nf.zip https://github.com/ryanoasis/nerd-fonts/releases/latest/download/JetBrainsMono.zip
unzip -q /tmp/jbm-nf.zip -d ~/.local/share/fonts/JetBrainsMonoNerdFont/
rm /tmp/jbm-nf.zip
fc-cache -f
```

### Phase 4 — tmux

Will land via `chezmoi apply`. Install the binary first:

```sh
sudo apt-get install -y tmux
```

### Phase 5 — Starship + shell hookups

```powershell
winget install --id Starship.Starship --exact --silent
```

```sh
sudo curl -sS https://starship.rs/install.sh | sh -s -- -y -b /usr/local/bin
```

`.zshrc` (full file) and `$PROFILE` (marker-block injection) will be handled by `chezmoi apply`.

### Phase 6 — Shell helpers

Lands via `chezmoi apply`: zsh `ccs` / `ssht`, enhanced interactive `codex`,
`resume`, and `fork` launches, plus `cy` (`codex --yolo`) and `cyr`
(`codex --yolo resume`) in both shells. Utility commands stay stock and
`codex-stock` bypasses the enhancement. In WezTerm interactive Codex adds a
three-line dashboard and Stop TTS. See `doc codex` for the dashboard, one-time
hook trust, and the security trade-off of `--yolo`.

### Phase 6a — Docker and the local services

The memory, prompt-compression and voice features are a client talking to a
server on `127.0.0.1`. Those servers ship in this repo under `services/`.

> **The scripted install already does step 2**, on every platform and without
> asking: it needs no engine and no network, and it is what writes the `.env`
> files and generates `HEADROOM_PROXY_TOKEN`. It does **step 5** only if you
> answered yes to *"Start the local services now?"*, which defaults to no
> because it pulls 1-2 GB. So this section is now the manual route, the repair
> route, and what to run after installing an engine later. `docker` is also an
> offered-but-unticked row in the app catalog (`tstack config apps`), which
> installs the engine the same way it installs anything else.

**1. A container engine.** Windows: `winget install --id Docker.DockerDesktop
--exact`, then enable WSL Integration for your distro (Settings → Resources) —
without it `docker` still exists inside WSL as Docker Desktop's stub, which exits
1 for every command and says so on *stdout*. macOS: `brew install --cask docker`,
or `brew install colima && colima start`. Linux: `curl -fsSL https://get.docker.com
| sh` then `sudo usermod -aG docker "$USER"` **and log out and back in** — the
group change does not affect the shell that ran it. Full notes:
`doc docker-desktop` (Windows/macOS), `doc docker` (Linux).

**2. First-run setup.**

```sh
tstack services bootstrap
```

If you picked Headroom in the wizard, you may not need to type this: when Headroom
is not answering, the installer says so and offers each step in turn. It starts
Docker if it is installed but not running (and waits up to two minutes), runs this
bootstrap if the stack has no `.env` yet, then brings Headroom up and wires the
agents. Declining any step, or running without a terminal, skips it and prints the
command for later. It never installs Docker itself.

Seeds every `services/stacks/*/.env` from its tracked `.env.example`, **generates**
Headroom's `HEADROOM_PROXY_TOKEN` and `NEO4J_PASSWORD` (both are `:?`-required, so
a missing one fails at `docker compose config` rather than starting an open data
plane), and creates the two `external: true` volumes that compose will not create
for you. Idempotent: a re-run never rotates a value you set.

**3. Pick a memory backend** if you did not answer the wizard's question yet.

```sh
tstack config memory status                    # which one, and whether it agrees with itself
tstack config memory agentmemory|headroom|none
```

AgentMemory and Headroom both do semantic memory and **only one runs**: two
stores means two half-filled ones. The default is AgentMemory for memory and
Headroom for compression. `headroom` merges `docker-compose.memory.yml`, which
starts Qdrant and Neo4j (about 940 MB) and passes `--memory` to the proxy; the
other answers never pull those images. Changing it restarts headroom for you.

**4. Pick the kokoro profile** if you have a GPU — `services/stacks/kokoro/.env`.
On an RTX 50-series card it must be the `cu128` image; `:latest` is `cu126`, which
starts happily and then crash-loops. On a Mac there is no GPU step at all.

**5. Bring them up and prove it.**

```sh
tstack services up
tstack services test
```

`test` takes everything down, brings it back up, and checks the things "Up
(healthy)" does not: that Headroom's token is enforced, that a memory can be
written and read back, that Kokoro synthesises audio, and that every published
port still binds `127.0.0.1`.

### Phase 6b — Per-computer coding-agent tools

The wizard asks **one** memory-and-compression question, not two independent
toggles — Headroom and AgentMemory overlap, and asking separately made "both
memory systems on" a single keystroke away. Its four answers derive
`memoryBackend`, `agentmemoryEnabled` and `headroomEnabled` together:

| answer | memory | compression |
|---|---|---|
| AgentMemory remembers, Headroom compresses | AgentMemory | Headroom |
| Headroom does both | Headroom | Headroom |
| Headroom compresses only | none | Headroom |
| Neither | none | none |

Caveman is still its own question. Scripted answers:

```text
TS_MEMORY_BACKEND=agentmemory|headroom|none
TS_HEADROOM_CURSOR=mcp|byok|off
TS_CAVEMAN=on|off
TS_SERVICES=on|off
```

`TS_SERVICES` answers the follow-up question — *"Start the local services
now?"* — asked whenever any stack is enabled. It gates **only** the image pull:
`tstack services bootstrap` runs either way, because it needs no engine and no
network and is what makes the `.env` files and the generated tokens exist. It
defaults to **off**, and `TS_ASSUME_YES` is deliberately not read as consent to
it: that variable means "take every default", and it is passed to every parity
container.

`TS_HEADROOM` and `TS_AGENTMEMORY` still work and are reconciled through the same
table, so an older unattended install cannot land on a combination the menu does
not offer.

Phase 6a set the containers up; this phase points the agents at them.
**`tstack config agents` never manages Docker lifecycle — `tstack services` is the only
thing that starts, stops, or recreates containers**, and a test enforces that.
Headroom expects the model proxy on `127.0.0.1:8787` and dashboard on `8788`.
AgentMemory expects its REST service on `3111` and viewer on `3113`.
Port `8788` is nginx, not an MCP HTTP server: clients launch `headroom mcp serve`
inside `ts-headroom-proxy` over stdio, and repair/status prove its JSON-RPC
initialize handshake before accepting the registration. Headroom memory still
does not depend on MCP; the proxy's `--memory` flag injects those tools directly.
subscription-model traffic direct. `byok` requires a provider API key, separate
provider billing, and a one-time global Cursor provider base URL. Change anything
later with `tstack config agents`; `off` removes active client wiring while preserving
service data, and `uninstall` also removes terminal-stack-owned client packages.

Headroom enable/repair validates the authenticated data plane at `/stats` before
saving `on`; `/readyz` and `/health` alone do not prove agent requests will work.
If the proxy or token breaks, restore direct launches immediately with
`tstack config agents headroom off`. Re-enable with `tstack config agents headroom on`
only after its preflight succeeds. `claude-stock` and `codex-stock` are always
direct one-launch escape hatches.

Verify the client seam after the Docker services are running:

```powershell
tstack config agents headroom status
tstack config agents caveman status
tstack config agents agentmemory status
tstack config agents headroom dashboard
```

Headroom's dashboard labels traffic by the client/provider that made it. A
`claude -p ...` smoke test therefore appears as Claude/Anthropic; a routed Codex
session appears as OpenAI and records Codex WebSocket frames. Start a new agent
session after changing these settings because an already-running process keeps
the environment and instructions it started with.

### Phase 7 — Modern CLI tools

```powershell
winget install --id eza-community.eza --exact --silent
winget install --id junegunn.fzf --exact --silent
winget install --id sharkdp.bat --exact --silent
winget install --id dandavison.delta --exact --silent
winget install --id BurntSushi.ripgrep.MSVC --exact --silent
# zoxide if not already from Chocolatey:
# winget install --id ajeetdsouza.zoxide --exact --silent
# workspace-organizer toolchain (wso):
winget install --id GitHub.cli --exact --silent
winget install --id x-motemen.ghq --exact --silent
winget install --id JesseDuffield.lazygit --exact --silent
# PrettyMark (GUI markdown viewer, `pm` alias — see Windows PowerShell extras):
winget install --id Eagle1.PrettyMark --exact --silent
```

```sh
sudo apt-get install -y eza zoxide fzf bat git-delta ripgrep
mkdir -p ~/.local/bin
ln -sf /usr/bin/batcat ~/.local/bin/bat
```

`gh`, `ghq` and `lazygit` back the `wso` workspace organizer. Only `gh` is packaged
on Debian/Ubuntu, and only from 24.04, so the bootstrap installs all three from their
upstream GitHub releases into `~/.local/bin` when apt cannot supply them (arch-aware —
amd64 and arm64 both work). On macOS all three are Homebrew formulae:

```sh
brew install gh ghq lazygit
```

Authenticate `gh` once per machine — `wso synceverything` and `wso orphans --push`
need it, and `wso doctor` checks for it:

```sh
gh auth login
```

### Phase 8 — Apply chezmoi

```sh
# Detect your Windows username (or hard-code it below)
WIN_USER=$(/mnt/c/Windows/System32/cmd.exe /c 'echo %USERNAME%' | tr -d '\r\n')
mkdir -p ~/.config/chezmoi
cat > ~/.config/chezmoi/chezmoi.toml <<EOF
sourceDir = "/mnt/c/Users/${WIN_USER}/terminal-stack"

[data]
windowsUsername = "$WIN_USER"
EOF
~/.local/bin/chezmoi diff      # preview what will change (WSL targets only)
~/.local/bin/chezmoi apply -v
```

You'll see one creation summary plus a `sync-windows: user=<you>, …` line confirming the run_after hook ran.

If you skip the `[data].windowsUsername` line, the sync hook will fall back to `cmd.exe /c echo %USERNAME%` via interop and use that — explicitly setting it just makes the value stable across machine renames.

### Phase 9 — Verify

Start with the one command that now fronts everything:

```sh
tstack --help          # every subcommand, with the platform gaps marked honestly
tstack --version       # clone path, branch, commit, and whether it is dirty
tstack doctor          # the install's own health check
```

`tstack --help` failing means the shell shim did not load; re-open the shell.
A subcommand reported as "not available on <platform>" is correct and deliberate
(`smb` is the POSIX-only one), not a broken install. There are no `ts-*`
commands any more; `ts-config`, `ts-update` and friends are gone, without aliases.

```powershell
wezterm.exe --version
starship --version
pwsh -c '$PSVersionTable.PSVersion'
```

```sh
zsh --version
tmux -V
eza --version | head -1
zoxide --version
fzf --version
bat --version
delta --version
rg --version | head -1
chezmoi doctor | head -5
```

Open WezTerm, confirm the active tab renders as a solid accent block and the clock shows on the right of the bar (`Ctrl+\` `s` adds `user@host │ path`). Open a zsh pane, confirm Starship prompt with the branch glyph renders. Open a pwsh pane, run `cc` from a project dir, confirm the tab shows the Claude icon and the bare project name (a coloured state dot appears once Claude starts working).

If you enabled the TTS daemon: `tstack config tts daemon status` should report healthy with the clone's git SHA, and `~/.claude/hooks/cc-tts-test.sh --daemon` (pwsh: `cc-tts-test.ps1 -Daemon`) should speak "Daemon test…". Then prove the never-silence fallback once: `cc-tts-test.sh --daemon-fallback` must still speak through the classic direct path.

Two more, both quick. `ccmute` should report `MUTED`, silence the next announcement, and cut off anything speaking at that moment; `ccmute off` restores it. And the tray's **Open dashboard** should load, with the Status tab reporting the daemon up and the Log tab streaming lines as they happen.

If you use SMB shares: `tstack smb doctor` should report rclone present and name the mount engine it picked, and `tstack smb hosts` should list any SMB server advertising on your network. On macOS, note that a Homebrew-installed rclone **cannot mount** — doctor says so and points at the official binary; browsing and copying work either way.

### Phase 10 — Done

`git log --oneline` shows the prior history. Any subsequent changes you make should land as new commits with marker blocks where they belong.
