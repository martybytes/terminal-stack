# Omarchy (Arch + Hyprland)

Omarchy is a fourth kind of target for this stack, and the first native-Linux
**desktop** one. Every earlier native-Linux host here was assumed headless
(ssh/PuTTY), and a good deal of the code says so out loud.

This page is the map: what Omarchy owns, what the stack owns, and where the two
used to collide. The reasoning behind each choice is in `docs/decisions.md`
§§ "Why Omarchy is a package-manager seam…" onward; this is the operational
view.

Verified against **Omarchy 4.0.1** (`/etc/os-release`: `ID=omarchy`,
`ID_LIKE=arch`), tmux 3.7c, chezmoi 2.72.0.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/martybytes/terminal-stack/main/install-linux.sh | bash
```

Same one-liner as Debian/Ubuntu. The installer detects the package manager and
routes to `bootstrap/_common-arch.sh` instead of `_common-debian.sh`.

Before this existed, that command failed on line one of the bootstrap with
`sudo: apt-get: command not found` — before the questionnaire, before chezmoi,
before anything was written.

## The division of labour

| Thing | Owner | Why |
|---|---|---|
| Packages | **Omarchy** (`omarchy pkg add` → pacman) | Every tool in the catalog but `llmfit` is in Arch `extra`, and ~20 are already in `omarchy-base.packages`. A `~/.local/bin` copy would shadow a pacman binary that `omarchy update` can never upgrade |
| Login shell | **Omarchy** (bash) | `~/.bashrc` → `$OMARCHY_PATH/default/bash/rc` is where its aliases, functions, mise/starship/zoxide/fzf init and completions live. The stack does **not** `chsh` here |
| `~/.config/tmux/tmux.conf` | **shared** — Omarchy's config sourced first, stack's settings on top | tmux prefers the XDG path; see below |
| `~/.config/ghostty/config` | **Omarchy** | It themes it per theme, seds the font family on `omarchy font set`, and restores it with `omarchy refresh config`. `tstack ghostty` correctly refuses off macOS |
| `starship` binary | **Omarchy** (pacman) | The curl installer writes `/usr/local/bin`, which precedes `/usr/bin` on PATH and shadows the packaged copy |
| `~/.config/starship.toml` | **stack**, preserving Omarchy's | The prompt is the part you chose. Omarchy ships its own to every account via `/etc/skel`, so the stack keeps it commented at the foot of the rendered file rather than deleting it |
| `chezmoi` binary | **Omarchy** (pacman, `extra/chezmoi`) | Debian has no package, which is the only reason the apt side curls it |
| `$EDITOR` | **Omarchy** (nvim) | omarchy-zsh sets `EDITOR=nvim` and derives `SUDO_EDITOR` from it; on Omarchy `nvim` IS omarchy-nvim. The stack agrees rather than overriding — `micro` is its fallback, not its default |
| Language runtimes | **Omarchy** (mise) | `omarchy install dev-env <lang>` is entirely `mise use --global`, and the shims are on PATH from `env-bootstrap`. `fnm`, `node` and `python` are vetoed from the catalog here |
| Nerd Font | **Omarchy** (`ttf-jetbrains-mono-nerd-basic`) | The stack's download step guards on `fc-list`, which that package already satisfies, so it self-skips. It did not, until a real install on this box showed it downloading ~30 MB anyway — see below |
| `~/.zshrc`, `~/.wezterm.lua`, `doc`/`ws`/`wso`/`tstack` | **stack** | The terminal is the stack's half of the machine |
| `~/.bashrc` | **Omarchy**, plus one stack block when `stackShell = bash` | The block only sources `~/.config/terminal-stack/bashrc`; see below |

## The tmux trap, and what the stack does about it

tmux reads `~/.tmux.conf` **or** `$XDG_CONFIG_HOME/tmux/tmux.conf`. On tmux
3.7c, **the XDG file wins when both exist.** Probed in a scratch `$HOME`:

```
both files present            -> prefix C-Space   (from the XDG file)
only ~/.config/tmux/tmux.conf -> prefix C-Space
only ~/.tmux.conf             -> prefix C-a
```

Omarchy ships its config at the XDG path. So the stack writing `~/.tmux.conf`
on Omarchy produced a file tmux never read: applied, visible in
`chezmoi diff`, and completely inert. The wizard's tmux-prefix answer had no
effect, with no error anywhere.

On Omarchy the stack therefore renders **`~/.config/tmux/tmux.conf`** instead,
and that file `source-file -q`s Omarchy's own config *first* before applying the
stack's prefix and behaviour. Later `set` wins in tmux, so the order is the
whole mechanism. That keeps Omarchy's Alt+Enter splits, Alt+1..9 window
switching and the Super+/ keybindings popup.

**The prefix stays Omarchy's, and both chords work.** The wizard's tmux-prefix
question falls back to `ctrl-space` here rather than `ctrl-b`, and the rendered
config keeps `prefix2 C-b`. That is not politeness: `herdr` — the tmux
replacement in Omarchy's base package set — says in its own
`config.toml` header that it mirrors `config/tmux/tmux.conf`, and uses
`ctrl+space` too. Changing tmux's prefix silently desynchronises the two, and
you would only find out by switching between them. `unbind C-b` therefore lives
in the `~/.tmux.conf` wrapper, never in the shared body.

The stack's own status-bar theme is deliberately **not** applied on Omarchy: its
hexes are baked light/dark and would pin the bar to Catppuccin while every other
surface followed the active Omarchy theme (`omarchy-theme-set-tmux` re-tints on
every `omarchy theme set`). Plain Arch has no Omarchy theme to follow, so it
keeps the baked one.

`.chezmoiignore` gates the two paths against each other on `distroId`, so
exactly one is ever written. Both bodies come from `.chezmoitemplates/tmux-core`
and `tmux-theme`, so they cannot drift.

## Which shell the stack's commands live in (`stackShell`)

The install wizard asks this **on Omarchy only**, and recommends **bash**:

| `stackShell` | What you get |
|---|---|
| `bash` (wizard default here) | Omarchy's bash stays exactly as it was, plus one marker block in `~/.bashrc` that sources `~/.config/terminal-stack/bashrc`. `tstack`, `ws*`, `wso`, `doc`, `cc*`/`cy*`, `clipcopy` and friends work in the shell Super+Return opens. |
| `zsh` (chezmoi default) | The stack as it always was: everything in `~/.zshrc`, reached with `zsh -l` or a terminal pointed at zsh. |

```sh
tstack config shell bash    # or: zsh -- then open a new terminal
```

Neither value runs `chsh`. The chezmoi default is `zsh` so that an install that
predates the question never changes shell on `tstack update`; only the wizard,
which is a moment where someone is choosing, defaults Omarchy to bash.

**The bash commands are shims, not a port.** Each one runs the real `dot_zshrc`
function in a child `zsh -i`, so there is one implementation and nothing to
drift. Commands that change directory (`ws`, `wsp`, `wspu`, `wsw`, `wsloc`,
`wsmb`, `wsmd`, `wsar`, `wsj`, `ws37`, `ws42`, `db`, `dbx`, `y`) get the
child's final directory back on fd 3, and bash `cd`s there. The cost is one zsh
start per command, and zsh stays installed as a background dependency.

**The transient prompt works in bash too**, with the same setting and styles
(`tstack config prompt transient`). It is the one thing in the bash file that is
not a shim, because a prompt cannot be delegated. Enter records the exact line
(`bind -x`), then `PS0` moves up over the prompt and reprints `❯ cmd`. History
can't stand in for that: `HISTCONTROL=ignoreboth` drops repeated and
space-prefixed commands. What can't be measured reliably keeps the full
prompt, never a wrong command: a continued (`\`) or multi-line command, a line
abandoned with Ctrl+C, readline's own isearch, and vi mode.

What stays zsh-only: `zshaddhistory`'s secret filter,
syntax highlighting, and atuin's Ctrl+R (`atuin init bash` needs bash-preexec
or ble.sh loaded before Omarchy's starship init, which the stack cannot
order from a block at the foot of `~/.bashrc`). The prompt itself is the same in
both: Omarchy's bash already runs starship, and `~/.config/starship.toml` is the
stack's.

**A name Omarchy's bash already defines is never shadowed**: `c` and `cy` stay
Omarchy's, exactly as on the zsh side.

**`~/.bashrc` is spliced, never owned.** `modify_dot_bashrc.tmpl` replaces its
own block in place and keeps every other byte; `stackShell = zsh` removes the
block and returns the file to exactly what it was. No other target ever gets a
`~/.bashrc` (`.chezmoiignore`).

## zsh here

Omarchy is bash-first and the bootstrap leaves the login shell alone. zsh is
installed and `~/.zshrc` is applied, so:

```sh
zsh -l              # the stack's zsh, on demand
```

**The zsh base here is `omarchy-zsh`, not oh-my-zsh.** It is Omarchy's own
official package (repo `omarchy`, deps `zsh eza mise zoxide starship fzf fd bat
zsh-syntax-highlighting`), and it is the zsh half of the same aliases, functions
and environment the desktop's bash rc provides — so `zsh -l` stops being a
different machine from the one Super+Return opens. The bootstrap installs it on
Omarchy and installs oh-my-zsh everywhere else, including plain Arch.

It is **sourced, not adopted**. `omarchy-setup-zsh` generates its own
`~/.zshrc`, and chezmoi owns that file whole-file — both cannot hold it. But the
generated file is only two `source` lines, so `dot_zshrc` takes those directly
and ownership is never contested. Same shape as tmux here: source theirs, then
apply ours. **Do not run `omarchy-setup-zsh`.**

`inits` is deliberately not sourced. It runs starship, zoxide, mise and fzf init,
all of which `dot_zshrc` does itself — and the prompt is a saved setting
(`tstack config prompt`), so sourcing both would register two sets of precmd
hooks for one prompt.

**Except `try`, which is cherry-picked back out of it.** `inits` is the only
initialiser for Omarchy's throwaway-scratch tool, so skipping the file made
`try` a silent no-op in zsh while it kept working in the bash the desktop opens.

`zsh-syntax-highlighting` is loaded **once**: omarchy-zsh's `zoptions` already
ends with the same source line, so the stack's copy at the foot of the rc is
guarded on `ZSH_HIGHLIGHT_VERSION`.

### The collision that abandons the rest of your rc

zsh expands aliases at **parse** time. Omarchy defines `c` and `cy` as aliases;
the stack defines both as functions. Defining a function whose name is a live
alias is a parse error — and a parse error in an rc does not stop at that line,
it abandons **the whole rest of the file**. Measured, with omarchy-zsh installed
and `dot_zshrc` as `~/.zshrc`:

```
/root/.zshrc:470: defining function based on alias `cy'
/root/.zshrc:470: parse error near `()'
ws=none  doc=none  tstack=none          <- everything after line 470
```

Wrapping the definition in `if … fi` does **not** help: zsh parses the whole
block before evaluating the condition. The fix is to escape the name —
`\cy()` — which suppresses the expansion so the block parses on every platform,
with the guard then deciding whether the function is defined at all.

Exactly two names collide, computed rather than assumed, and both are deferred
to Omarchy: `c` (opencode there, Cursor here — different programs) and `cy`.
`tests/test_omarchy_zsh.py` pins the alias set, so a future stack function named
`d`, `t` or `g` is caught by a test rather than in somebody's shell. The repo has
met this shape before: it is why `dot_zshrc` does not load oh-my-zsh's `z`
plugin.

`zsh-syntax-highlighting` is sourced last of all, after `~/.zshrc.local` — it
wraps every ZLE widget defined before it and nothing after, which is why
omarchy-zsh's own aggregate ends with the same line.

Do **not** `chsh -s /usr/bin/zsh` on Omarchy. It takes away the entire
`default/bash/rc` chain with no warning.

## Detection

Two readers, one rule, both driven by `/etc/os-release`:

| | shell | Python |
|---|---|---|
| id | `ts_distro_id` | `plat.distro()` |
| family | `ts_is_arch` / `ts_is_debianish` | `plat.is_arch()` |
| Omarchy | `ts_is_omarchy` | `plat.is_omarchy()` |
| manager | `ts_pkg_manager` | — |
| which lib | `ts_common_lib` | — |

`TS_DISTRO_ID`, `TS_DISTRO_LIKE` and `TS_PKG_MANAGER` override all of it, which
is how the tests drive every branch on a machine that is only ever one distro.
An override that is **set but empty** means "this host has no ID" — testing for
non-empty instead made bash fall through to the live file and disagree with
Python.

`plat.kind()` stays four-valued (`windows`/`wsl`/`linux`/`macos`). Every switch
on it means "is this a POSIX box with no Windows side", and Arch answers `linux`
exactly as Debian does. The distro is a second axis, so it gets its own
functions rather than a fifth `kind()` value every existing caller would have to
learn.

## The installer contract

`bootstrap/_common-posix.sh` holds everything shared, including
`common_install_all` — the ordering, which encodes two separate incidents
(persistence before optional installs; chezmoi before persistence). Each distro
half supplies exactly six functions:

```
common_pkg_prereqs            common_login_shell_zsh
common_install_selected_apps  common_chezmoi
common_install_terminals      common_starship
```

`tests/test_distro.py` asserts both halves supply all six, that neither
redefines anything posix owns, and that neither reaches for the other's package
manager.

`_common-arch.sh` is much shorter than `_common-debian.sh`, and that is the
point: most of the Debian file is not apt, it is the *absence* of apt — a
GitHub-release fetch, a PPA or a third-party repo for each of eza, delta, gh,
ghq, lazygit, dust, gdu, bottom, bandwhich, gping, atuin, yazi, glow, neovim and
zed. All of them are in Arch `extra`. The `batcat`/`fdfind` symlink repairs go
the same way: Arch names both binaries correctly.

`ts_arch_pkg` maps catalog ids to package names. Only six diverge
(`delta`→`git-delta`, `gh`→`github-cli`, `tldr`→`tealdeer`, `node`→`nodejs`,
`pipx`→`python-pipx`, `poetry`→`python-poetry`); `llmfit` maps to empty and
takes the release-tarball path. An id with no case arm is **reported and
skipped**, never silently dropped, and a test asserts the mapping is total over
the catalog.

## WezTerm

`extra/wezterm` is the stable channel; nightly is AUR `wezterm-git`. The stack
installs the former and **prints** the command for the latter without running an
AUR helper — `wezterm-git` builds from source, unattended, inside what the user
thinks is a dotfiles install. The wizard therefore defaults to stable on Arch,
and a nightly answer on a machine with **no** WezTerm installs stable plus the
hint — it used to install nothing at all. An existing WezTerm (`wezterm-git`
included) is never replaced: `extra/wezterm` conflicts with it.

**The GUI config lands here.** `.chezmoiignore` used to gate `.wezterm.lua` and
`.wezterm/**` to macOS, on the stated grounds that "native Linux hosts in this
stack are headless (ssh/PuTTY)" — a premise Omarchy ends. It is gated on the
distro rather than on "is this graphical", because there is no reliable
graphical signal at apply time: `WAYLAND_DISPLAY` is absent when chezmoi runs
from a hook or over ssh, and probing for a compositor socket would make the file
appear and disappear depending on whether anyone was logged in. Generic
graphical Linux needs the bootstrap's headless answer persisted first; that is
not done.

## The integration with Omarchy's own extension points

Omarchy's terminal machinery only knows `alacritty|foot|ghostty|kitty` —
`omarchy install terminal`, `omarchy default terminal`, `omarchy font set` and
the theme templates all enumerate those four — so WezTerm gets no theming from
it at all. `tstack omarchy` closes that, using Omarchy's own published seams
rather than editing anything it owns.

```sh
tstack omarchy            # what is installed, and whether it is current
tstack omarchy sync       # install or refresh (also run by every apply)
tstack omarchy off        # remove the files, on THIS machine, and remember
```

Three files:

| File | What it does |
|---|---|
| `~/.config/omarchy/themed/wezterm.lua.tpl` | Omarchy renders it to `~/.local/state/omarchy/current/theme/wezterm.lua` on every `omarchy theme set`. The WezTerm config `pcall`s that file and overlays the colours onto its baked palette |
| `~/.config/omarchy/hooks/theme-set.d/terminal-stack` | Re-bakes the light/dark palette **only when the mode actually flips**, then touches the WezTerm config so running instances reload |
| `~/.config/omarchy/hooks/post-update.d/terminal-stack` | During `omarchy update`, after packages and migrations: fetches and reports what the stack has waiting |

`run_after_50-omarchy-integration.sh` keeps them current on every apply and
self-no-ops everywhere else, the same bargain `run_after_90-sync-windows.sh`
strikes. These files live outside chezmoi's target tree, so nothing else could
notice they had drifted.

Three rules worth knowing:

- **Additive only.** Each file has a name of its own; nothing Omarchy or your
  stow tree owns is edited. Stow links per file, so a new sibling is undisturbed.
- **A file at one of those paths that is not ours is left alone**, and said so.
  The marker has to be on one line — it was wrapped once, and every sync then
  politely refused to refresh its own template while reporting "up to date".
- **`off` is a machine-local sentinel**, not a chezmoi `[data]` key: the artefacts
  only exist where Omarchy does, and an apply must not reinstate what someone
  deliberately removed.

The `post-update` hook **reports and does not pull.** `tstack update` is a zsh
function (`commands.conf`: `update  @_tstack_update`) carrying the dirty-clone
refusal, the rollback point and the duplicate-clone warning — behaviour a bash
hook cannot call and must not reimplement. Making it pull needs `tstack update`
ported to Python first.

## Testing

```sh
tests/parity/run.sh arch omarchy          # the suite, on both (in the default set)
tests/parity/run.sh omarchy-bootstrap     # RUN the installer, end to end
tests/parity/run.sh arch-bootstrap        # the same, with no omarchy-* commands present
```

`arch` is plain `archlinux:latest` — the case `_common-arch.sh` must keep
working for and the one a developer on an Omarchy laptop never hits by accident.
`omarchy` adds Omarchy's `/etc/os-release`, its pacman repo, and the **real**
`omarchy-pkg-*` scripts extracted from the real package. They are extracted
rather than stubbed because a stub agrees with whatever we assumed, which is the
opposite of a test; the package itself is not installed because it depends on
hyprland, quickshell, sddm and uwsm — 115 MB of desktop that cannot run in a
container.

`run.sh` escalates to `sudo docker` when a plain `docker info` fails and a
passwordless `sudo docker info` works. Omarchy deliberately does not put you in
the `docker` group (`install/config/docker.sh`: group membership is equivalent
to passwordless root), so without that the parity run is unavailable on the very
platform it gates.

## `~/.claude/settings.json`, which three things write

1. On this fleet it is a **symlink** into omarchy-dots' stow tree.
2. `omarchy-theme-set-claude --activate` writes `.theme` (`custom:omarchy`) and
   keeps `~/.claude/themes/omarchy.json` in step, which Claude Code hot-reloads.
3. The stack's chezmoi `modify_` script splices `statusLine`, `hooks` and — off
   Omarchy — `theme`.

Two changes make those coexist.

**The stack cedes `theme` on Omarchy**, and only there. Ownership in that splice
is per key and derived from what the fragment renders, so dropping the key *is*
the mechanism: the script only overwrites keys the fragment produces. Otherwise
the flat light/dark token and `custom:omarchy` alternate on every apply and every
theme change, with nothing to explain the flapping.

**The write goes through the symlink.** This was measured, not assumed — on
archlinux with chezmoi 2.72, a symlinked target and a one-line `modify_` script:

```
before   ~/.claude/settings.json -> /root/real/settings.json
after    -rw-r--r-- ~/.claude/settings.json   {"model":"opus","theme":"spliced"}
         /root/real/settings.json             {"model":"opus"}
```

The splice succeeded, the link was gone, and the file omarchy-dots tracks was
left behind — still referenced by its repo, now permanently stale, silently. The
`modify_` script cannot fix that (it only produces bytes; *chezmoi* does the
write), so a pair of apply hooks does:
`run_before_25-claude-settings-link-record.sh` records the link's destination and
`run_after_25-claude-settings-link-restore.sh` copies the spliced content to it
and restores the link. Not Omarchy-specific — any dotfile manager that symlinks
this file hits the same thing.

Three traps found by running it: the two scripts' **basenames must differ**
(chezmoi strips the `run_before_`/`run_after_` prefix to name the source entry,
and a matching pair collapses into one with `inconsistent state`, killing the
whole apply); the restore may not use `cmp` (diffutils is not present on a
minimal Arch install); and the walk may not use **`readlink -f`**, which is
GNU-only — the same rule `bootstrap/_smb.sh` and `services/_stack.sh` already
write down. That last one would have failed silently and on macOS only: nothing
recorded, restore never runs, and a symlinked `settings.json` clobbered exactly
as before. The walk is by hand, handles relative links and chains, and is
bounded at 40 hops so a symlink cycle cannot hang an apply.

It does not preserve the link's *form*: a relative chain is restored as one
absolute link to the file at the end of it. Same inode, same writes; a dotfile
manager that authored a relative link will simply rewrite it on its next run.

## Docker

`tstack services` can now say the right thing here: on Omarchy a permission
denial points at `sudo docker` and at
`omarchy-setup-security-sudoless-docker` (Setup > Security, behind its warning)
rather than at `sudo usermod -aG docker "$USER"` — which is exactly the
escalation `install/config/docker.sh` declined, and for a stated reason.

`ufw` is active here and `ufw-docker` is installed, because Docker writes its
own iptables rules and a published port bypasses ufw entirely — a container on
`0.0.0.0:8788` is LAN-reachable while `ufw status` says it is blocked.

**That is already handled, and it was already handled before Omarchy.** Every
published port in every stack binds `127.0.0.1` explicitly, and
`tests/test_stack.py::test_every_published_port_binds_loopback_only` globs every
`docker-compose*.yml` under `services/` and fails on any that does not;
`tests/test_services.py` audits the same thing against the running engine. None
of these services authenticates, so the binding is the only thing standing
between them and the network — which is why it is a gate and not a convention.

The Omarchy-specific part is therefore only the access question above, not
exposure.

## The font guard, and why a real install found it

The ownership table says the Nerd Font download self-skips because
`ttf-jetbrains-mono-nerd-basic` already satisfies the `fc-list` guard. Installing
on a throwaway account showed it downloading anyway, every time.

The guard was `fc-list | grep -q "JetBrainsMono Nerd Font"`, and the bootstraps
run under `set -euo pipefail`. `grep -q` exits the instant it matches; `fc-list`
is still writing thousands of lines into a pipe nobody is reading; SIGPIPE makes
the **pipeline** exit 141; and under `pipefail` the guard therefore reports
"missing" *precisely because it found the font*.

```
$ fc-list | grep -c 'JetBrainsMono Nerd Font'      # 4 families present
$ bash -c 'set -o pipefail; fc-list | grep -q "JetBrainsMono Nerd Font"; echo $?'
141
```

It is a race, which is why it survived: on a machine with few fonts `fc-list`
finishes before `grep` exits and the guard is right. It is also not
Omarchy-specific — it was wrong on Debian and macOS too, just less often.

Fixed by capturing first and matching with `case`, the idiom this repo already
teaches one function away (`ts_report_installed_apps`: "Capture FIRST, then
process", after a pipeline under `pipefail` killed the whole function). Two
behavioural tests pin both directions, plus a scan for the same shape around the
other high-output producers.

## Known gaps

- **Generic graphical Linux** for the WezTerm config, which needs the
  bootstrap's headless answer persisted.
- **Ghostty's `shell-integration-features`** is `no-cursor,ssh-env` upstream,
  missing `ssh-terminfo`. One line, worth a PR to basecamp/omarchy.
