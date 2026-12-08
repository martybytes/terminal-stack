#!/usr/bin/env bash
# _config.sh — terminal-stack configuration store (POSIX/Debian/macOS side).
# Sourced by the bootstraps, the wizard, and (indirectly) tstack config.
#
# Source of truth on this side is chezmoi [data] in ~/.config/chezmoi/chezmoi.toml.
# We store the RAW choices (leaderChord, themeMode, tmuxPrefix, resolvedTheme,
# weztermMux, weztermRestore, apps) and let .chezmoi.toml.tmpl derive the
# concrete bindings (leaderKey/leaderMods/tmuxPrefixResolved) on `chezmoi init`.
# resolvedTheme needs live OS detection, so it is computed here and stored.
#
# This file is sourced, not executed. Do not `exit`; return non-zero instead.

# Log colors — the bootstraps define these before sourcing us, but tstack config and
# the doctor source this file standalone, so provide a fallback.
: "${INFO:=$'\033[1;34m==>\033[0m'}"
: "${WARN:=$'\033[1;33m!!\033[0m'}"

# $USER is set by LOGIN shells, and nothing else guarantees it. All three
# bootstraps run under `set -u` and print "Detected: user $USER" as their first
# line, so on any non-login invocation -- `docker run ... bash -c`, `su - -c`,
# cron, a systemd unit -- the installer aborted on line one with
# `USER: unbound variable`. `id -un` is the actual source of truth; exported
# because common_login_shell_zsh hands it to getent and chsh.
: "${USER:="$(id -un 2>/dev/null || true)"}"
export USER

# shellcheck source=_cc_tts.sh
. "$(dirname -- "${BASH_SOURCE[0]}")/_cc_tts.sh"
# shellcheck source=_wezterm.sh
. "$(dirname -- "${BASH_SOURCE[0]}")/_wezterm.sh"
# Distro detection, for the catalog's distro veto below. _detect.sh is also
# sourced by _common-posix.sh; sourcing it here too is harmless (it only defines
# functions) and it is what lets `tstack config apps` and the picker answer the
# same question the installer does, from any entry point.
# shellcheck source=_detect.sh
. "$(dirname -- "${BASH_SOURCE[0]}")/_detect.sh"

# The repo-wide backup convention, in one place: <path>.bak.YYYYMMDD, then .1,
# .2 on a same-day re-run, never clobbering a same-day backup. ARCHITECTURE.md
# states the rule; it had been open-coded in _cc_tts.sh and again in
# run_before_20-backup-ghostty.sh, and `chezmoi apply` itself takes no backup at
# all on POSIX -- which is what makes "overwrite" a destructive answer unless
# something like this runs first.
#
# Prints the backup path on stdout so the caller can report it. Returns 1 when
# there was nothing to back up.
ts_backup_file() {
    local f="$1" stamp base bak n=1
    [ -f "$f" ] || return 1
    stamp="$(date +%Y%m%d)"
    base="$f.bak.$stamp"
    bak="$base"
    while [ -e "$bak" ]; do bak="$base.$n"; n=$((n + 1)); done
    # cp, not mv: a failed apply must leave the original in place.
    cp -p -- "$f" "$bak" 2>/dev/null || cp -- "$f" "$bak" || return 1
    printf '%s
' "$bak"
}

# ── App catalog ────────────────────────────────────────────────────────────────
# The toggleable apps the wizard/picker offers, read from bootstrap/apps.conf.
# Required prerequisites (zsh, git, curl, unzip, fontconfig, the Nerd Font,
# Starship, chezmoi) are always installed by the common_* steps and are NOT in it.
#
# The catalog used to live here AND in bootstrap/_config.ps1, two hand-maintained
# copies of the same ids, groups, descriptions and default sets. A third reader
# is what forced it into data: the settings dashboard, the wizard and
# `tstack config apps` all need it, and only one of those is bash.
#
# Everything below is DERIVED from that file's `classes` column, so the two
# default sets cannot drift apart the way two lists did:
#   both -> a laptop and a server      dev  -> only where you write code
#   sys  -> only where you administer  none -> offered, never pre-ticked
TS_APPS_CONF="${TS_APPS_CONF:-$(dirname -- "${BASH_SOURCE[0]}")/apps.conf}"

# Loaded once per shell: the picker calls ts_app_desc once per app, and a file
# read per call would be 48 reads to draw one menu.
TS_APPS_ROWS=""
ts_apps_load() {
    [ -n "$TS_APPS_ROWS" ] && return 0
    if [ ! -r "$TS_APPS_CONF" ]; then
        echo "!! $TS_APPS_CONF is missing; the app catalog is empty." >&2
        return 1
    fi
    # Only a FULL-LINE comment is a comment: `#` is legal inside a description,
    # which is the rest of the line by definition.
    TS_APPS_ROWS="$(grep -v '^[[:space:]]*#' "$TS_APPS_CONF" | grep -v '^[[:space:]]*$')"
    # Only what THIS platform can install. The filter used to be a second
    # hand-maintained id list on the pwsh side; it is a column now.
    local _plat
    case "$(uname -s 2>/dev/null)" in
        Darwin) _plat=macos ;;
        *)      # /proc/version, matching tstack/platform.py and _ts_is_wsl.
                # `-d /mnt/c/Users` also matches a native-Linux box with an NTFS
                # mount, and then bash said wsl while Python said linux -- so the
                # picker offered nvtop and the installer's catalog lacked it.
                if [ -r /proc/version ] && grep -qi microsoft /proc/version 2>/dev/null
                then _plat=wsl; else _plat=linux; fi ;;
    esac
    TS_APPS_ROWS="$(printf '%s\n' "$TS_APPS_ROWS" | awk -v p="$_plat" '
        $4=="all" { print; next }
        $4=="posix" && (p=="macos" || p=="linux" || p=="wsl") { print; next }
        $4=="linux" && p=="linux" { print; next }
        $4=="desktop" && (p=="macos" || p=="linux") { print; next }
    ')"
    # Distro veto, on top of the platform column.
    #
    # `platforms` answers "can this OS install it". This answers "should this
    # DISTRO offer it", which is a different question and has exactly one case:
    # Omarchy standardises on mise for language runtimes (mise-bin is in its base
    # package set, `omarchy install dev-env <lang>` is entirely `mise use
    # --global`, and env-bootstrap puts ~/.local/share/mise/shims on PATH). A
    # second version manager competes for the same binaries and the winner is
    # decided by PATH order.
    #
    # It has to be HERE rather than only in the installer: an id that is offered,
    # ticked and then skipped is an id `ts_apps_pending` reports as missing on
    # every `tstack update`, forever -- the exact nag ts_app_installable exists
    # to end. uv/pipx/ruff/ipython stay; they are tools, not version managers,
    # and Omarchy's own `dev-env python` installs uv too.
    if [ "$(ts_distro_id 2>/dev/null || true)" = omarchy ]; then
        TS_APPS_ROWS="$(printf '%s\n' "$TS_APPS_ROWS" \
            | awk '$1!="fnm" && $1!="node" && $1!="python"')"
    fi
    TS_APPS_ALL="$(printf '%s\n' "$TS_APPS_ROWS" | awk '{print $1}' | tr '\n' ' ')"
    TS_APPS_ALL="${TS_APPS_ALL% }"
    TS_APPS_RECOMMENDED="$(printf '%s\n' "$TS_APPS_ROWS" \
        | awk '$3=="both"||$3=="dev"{print $1}' | tr '\n' ' ')"
    TS_APPS_RECOMMENDED="${TS_APPS_RECOMMENDED% }"
    TS_APPS_SYSADMIN="$(printf '%s\n' "$TS_APPS_ROWS" \
        | awk '$3=="both"||$3=="sys"{print $1}' | tr '\n' ' ')"
    TS_APPS_SYSADMIN="${TS_APPS_SYSADMIN% }"
    TS_APPS_OPTIONAL=""
    local id
    for id in $TS_APPS_ALL; do
        case " $TS_APPS_RECOMMENDED " in *" $id "*) ;; *) TS_APPS_OPTIONAL="$TS_APPS_OPTIONAL $id" ;; esac
    done
    TS_APPS_OPTIONAL="${TS_APPS_OPTIONAL# }"
    # File order, deduplicated: that is picker order, grouped.
    TS_APP_GROUPS="$(printf '%s\n' "$TS_APPS_ROWS" | awk '!seen[$2]++{print $2}' | tr '\n' ' ')"
    TS_APP_GROUPS="${TS_APP_GROUPS% }"
    return 0
}
ts_apps_load || true

ts_app_group_desc() {
    case "$1" in
        shell)   echo "shell essentials" ;;
        search)  echo "search and find" ;;
        disk)    echo "disk usage" ;;
        system)  echo "system monitors" ;;
        network) echo "network" ;;
        git)     echo "git tooling" ;;
        editors) echo "editors and readers" ;;
        runtimes) echo "language runtimes" ;;
        python)  echo "Python tooling" ;;
        ai)      echo "AI coding agents" ;;
        desktop) echo "desktop agent apps" ;;
        models)  echo "local model sizing" ;;
        *)       echo "" ;;
    esac
}

ts_app_group_members() {
    ts_apps_load || return 0
    printf '%s\n' "$TS_APPS_ROWS" | awk -v g="$1" '$2==g{print $1}' | tr '\n' ' ' | sed 's/ $//'
}

# The group an id belongs to (empty when uncategorised).
ts_app_group_of() {
    ts_apps_load || return 0
    printf '%s\n' "$TS_APPS_ROWS" | awk -v id="$1" '$1==id{print $2; exit}'
}

# Human-readable one-liners for the picker.
ts_app_desc() {
    ts_apps_load || return 0
    printf '%s\n' "$TS_APPS_ROWS" \
        | awk -v id="$1" '$1==id{ sub(/^[[:space:]]*[^[:space:]]+[[:space:]]+[^[:space:]]+[[:space:]]+[^[:space:]]+[[:space:]]+[^[:space:]]+[[:space:]]+/, ""); print; exit }'
}

# The ids pre-ticked for a machine class. Neither set is a subset of the other:
# a server's default kit includes the monitors and network tools that are merely
# optional on a laptop, and drops the runtimes and agent CLIs entirely.
ts_apps_for_class() {
    ts_apps_load || return 0
    case "${1:-developer}" in
        sysadmin) echo "$TS_APPS_SYSADMIN" ;;
        *)        echo "$TS_APPS_RECOMMENDED" ;;
    esac
}

# The binary an app id actually puts on PATH. Mostly identity; a few differ.
ts_app_bin() {
    case "$1" in
        ripgrep) echo rg ;;
        neovim)  echo nvim ;;
        bottom)  echo btm ;;
        python)  echo python3 ;;
        # pre-commit's binary keeps the hyphen; listed for the reader, not a change.
        pre-commit) echo pre-commit ;;
        # Homebrew installs the gdu disk-usage TUI as `gdu-go` when coreutils is
        # present, because GNU coreutils already ships a `gdu` (its g-prefixed
        # du). Resolve to whichever is really there rather than reporting GNU du
        # as if it were the TUI — and deliberately DON'T shadow coreutils' gdu
        # with a symlink the way batcat/fdfind are handled: that name was theirs
        # first and may well be in use.
        gdu)     if command -v gdu-go >/dev/null 2>&1; then echo gdu-go; else echo gdu; fi ;;
        # Arch's `zed` package installs the editor as `zeditor`, because `zed`
        # there is the ZFS Event Daemon (zfs-utils' /usr/bin/zed). On pacman
        # the bare name is never the editor, so it is never asked for: a ZFS box
        # would otherwise count the daemon as Zed and never install it.
        zed)     if command -v zeditor >/dev/null 2>&1 || command -v pacman >/dev/null 2>&1
                 then echo zeditor; else echo zed; fi ;;
        *)       echo "$1" ;;
    esac
}

# The agent CLIs do not come from a package manager, so they are installed by
# ts_install_ai_cli rather than brew/apt/winget. Kept out of the package-manager
# paths on purpose: a curl-pipe installer that fails must not look like an apt
# failure, and none of them belong in TS_APPS_RECOMMENDED.
# NOTE the coupling: this reads the `ai` group as the install ROUTE, not merely
# as a category. A packaged tool put in that group would be handed to
# ts_install_ai_cli, which has no branch for it and would report "no agent-CLI
# installer defined" -- which is why llmfit sits in `models` instead.
ts_app_is_ai() {
    case " $(ts_app_group_members ai) " in *" $1 "*) return 0 ;; *) return 1 ;; esac
}

# herdr is routed by an explicit id list rather than by its group, which is the
# deliberate difference from ts_app_is_ai above. It belongs in `shell` -- it is a
# terminal multiplexer, next to tmux -- but it arrives from herdr.dev's own
# installer, not from apt, brew or winget. Putting it in `ai` to get a
# non-package install would hand it to ts_install_ai_cli, which has no branch for
# it and would print "no agent-CLI installer defined": exactly the coupling that
# put llmfit in `models`.
#
# The official installer, not brew, on every POSIX platform. `herdr channel set`
# works on direct installs ONLY, and the stack reads the channel back rather than
# storing it (docs/decisions.md), so a brew-installed herdr would report a
# channel it cannot change. One route everywhere also means one thing to debug.
ts_app_is_herdr() {
    case "$1" in herdr) return 0 ;; *) return 1 ;; esac
}

# Apps this machine is expected to have but doesn't. Two sources, deliberately:
# the user's saved selection (an install that failed or a tool later removed),
# AND anything since added to TS_APPS_RECOMMENDED. The second half is the point —
# a machine configured before a tool joined the catalog would otherwise never
# get it however many times tstack update ran, which is exactly how gh/ghq/lazygit
# would have missed every existing install.
# Global npm binaries live under whatever Node fnm has active, and fnm's PATH
# entry is created per-shell — so a bash subshell (which is how tstack update calls
# this) cannot see codex/gemini and would nag about them forever. Load fnm's env
# first when it is available.
ts_load_node_env() {
    command -v fnm >/dev/null 2>&1 || return 0
    case ":$PATH:" in *:*fnm_multishells*:*) return 0 ;; esac
    eval "$(fnm env 2>/dev/null)" 2>/dev/null || true
}

# Can this platform actually install <id>? Returns 1 for ids that are real
# catalog entries but impossible here, so they are never offered and never nag.
# The Windows side has always done this ("Only offer what this platform can
# actually install" in Get-TsAppsPending); POSIX did not, so a macOS user who
# picked "install everything" was told nvtop was missing on every single
# tstack update, accepted, and watched it print "Linux-only; skipping" forever.
# Can this platform install <id>? Reads the `platforms` column, so an id that is
# impossible here is never offered and never nags. It used to be a hardcoded case
# on the bash side and a SECOND id list on the pwsh side -- the drift that meant a
# Windows box missing grok/gemini/pi/cursor-agent was never once told so.
#
# ts_apps_load has already filtered TS_APPS_ROWS to this platform, so membership
# in the loaded catalog IS the answer.
ts_app_installable() {
    ts_apps_load || return 0
    case " $TS_APPS_ALL " in *" $1 "*) return 0 ;; esac
    return 1
}

# Which class this machine looks like, INFERRED from what it has chosen rather
# than saved. The install profile is a wizard branch and is deliberately not
# stored; the class, though, is needed on every `tstack update` -- so it is
# derived from a predicate that cannot drift: does the saved selection contain
# anything outside the sysadmin set?
#
# Without this, a machine set up as a server would be told on every single update
# that it is missing fnm, poetry and six agent CLIs it deliberately declined --
# which is the exact nag ts_app_installable was added to end, in a new place.
# A server that later installs `claude` flips to developer, which is correct.
ts_apps_saved_class() {
    local saved id
    saved="$(ts_data_get_apps 2>/dev/null || true)"
    # Never configured: keep the old behaviour rather than guessing.
    [ -n "$saved" ] || { echo developer; return 0; }
    for id in $saved; do
        case " $TS_APPS_SYSADMIN " in *" $id "*) continue ;; esac
        echo developer; return 0
    done
    echo sysadmin
}

ts_apps_pending() {
    local saved id seen="" out="" expected
    ts_load_node_env
    saved="$(ts_data_get_apps 2>/dev/null || true)"
    expected="$(ts_apps_for_class "$(ts_apps_saved_class)")"
    for id in $saved $expected; do
        case " $seen " in *" $id "*) continue ;; esac
        seen="$seen $id"
        if ts_app_is_desktop "$id"; then
            # GUI apps put nothing reliable on PATH (and /usr/bin/orca is a
            # screen reader), so presence is the bundle / launcher entry.
            ts_desktop_app_present "$id" && continue
        else
            command -v "$(ts_app_bin "$id")" >/dev/null 2>&1 && continue
        fi
        ts_app_installable "$id" || continue
        out="$out $id"
    done
    echo "${out# }"
}

# Shown in the apps wizard when optional installs may need elevation.
ts_apps_install_note() {
    if command -v apt-get >/dev/null 2>&1; then
        printf '  Optional apps install via sudo apt (and may add PPAs). Your user must be able to run sudo.\n\n'
    elif [ "$(uname -s 2>/dev/null)" = "Darwin" ]; then
        printf '  Optional apps install via Homebrew (user-space; no sudo for formulae).\n\n'
    fi
}

# ── Service readiness probes ───────────────────────────────────────────────────
# The wizard used to offer Headroom and AgentMemory as blind on/off questions and
# happily wire a machine to a service that was not running — the failure then
# showed up much later as an agent that silently retrieved nothing. These probe
# first, so the question can default sensibly and say what it found.
#
# "Answering" is the test, NOT a 2xx. AgentMemory returns 404 on `/` and 401 on
# `/agentmemory/health`; both prove a server is listening and speaking HTTP.
# `curl -fsS` treats either as failure, which is why `tstack agents agentmemory
# status` reported the service down while it was up and serving.

# ts_timeout <seconds> <cmd> [args...] — bound a command that might never return.
# macOS has no timeout(1); brew coreutils supplies gtimeout, and NEITHER is
# guaranteed. Without the watchdog fallback a check that merely wants a time
# bound becomes a hard 127 on a stock Mac, which is worse than the hang it was
# guarding against. `ts_smb_timeout` delegates here; do not fork a second copy.
ts_timeout() {
    local secs="$1"; shift
    if command -v timeout >/dev/null 2>&1; then
        timeout "$secs" "$@"
        return $?
    fi
    if command -v gtimeout >/dev/null 2>&1; then
        gtimeout "$secs" "$@"
        return $?
    fi
    "$@" &
    local pid=$! rc=0
    ( sleep "$secs"; kill -TERM "$pid" 2>/dev/null || true ) 2>/dev/null &
    local watchdog=$!
    wait "$pid" 2>/dev/null || rc=$?
    kill -TERM "$watchdog" 2>/dev/null || true
    wait "$watchdog" 2>/dev/null || true
    return "$rc"
}

# ts_probe_http <url> [timeout] — 0 if anything answered, 1 if nothing did.
ts_probe_http() {
    local url="$1" t="${2:-2}" code
    command -v curl >/dev/null 2>&1 || return 1
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time "$t" "$url" 2>/dev/null || true)"
    case "$code" in ''|000) return 1 ;; *) return 0 ;; esac
}

# ts_probe_http_ok <url> [timeout] — stricter: only 2xx counts. For endpoints
# that are genuinely readiness checks, like Headroom's /readyz.
ts_probe_http_ok() {
    local url="$1" t="${2:-2}" code
    command -v curl >/dev/null 2>&1 || return 1
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time "$t" "$url" 2>/dev/null || true)"
    case "$code" in 2??) return 0 ;; *) return 1 ;; esac
}

# ts_docker_ports <name-substring> — published host ports for a running
# container, so a "not reachable" warning can say what IS listening instead of
# just repeating the port we expected.
ts_docker_ports() {
    command -v docker >/dev/null 2>&1 || return 1
    docker ps --filter "name=$1" --format '{{.Names}} {{.Ports}}' 2>/dev/null | head -3
}

# ts_probe_headroom — 0 when the proxy is ready. Echoes a human summary.
# MCP runs on demand through Docker stdio; tstack agents performs the real JSON-RPC
# initialize probe before it writes any client registration.
# The absorbed compose stacks live at <clone>/services/stacks/<name>/. Resolved
# from the clone — $TERMINAL_STACK_DIR, else chezmoi's source path — because that
# is the only answer that also works from the runtime clone, which is not under
# the workspace at all.
ts_stack_env_file() {                      # <stack> -> <clone>/services/stacks/<stack>/.env
    local src="${TERMINAL_STACK_DIR:-}"
    if [ -z "$src" ] && command -v chezmoi >/dev/null 2>&1; then
        src="$(chezmoi source-path 2>/dev/null || true)"
    fi
    [ -n "$src" ] || return 1
    printf '%s' "$src/services/stacks/$1/.env"
}

# One KEY=value out of a .env, without sourcing it: these files are compose's,
# not the shell's, and sourcing one would execute whatever is in it.
ts_env_value() {                           # <file> <key>
    [ -r "$1" ] || return 1
    sed -n "s/^$2=//p" "$1" | head -1
}

ts_probe_headroom() {
    local proxy="${1:-http://127.0.0.1:8787}" rc=1 token="" file="" root
    token="${HEADROOM_PROXY_TOKEN:-}"
    if [ -z "$token" ]; then
        # One rule everywhere: the stack tree is <clone>/services/. ts_stack_env_file
        # resolves it from the clone, never by walking the workspace for a sibling repo.
        file="${HEADROOM_ENV_FILE:-$(ts_stack_env_file headroom)}"
        [ -r "$file" ] && token="$(sed -n 's/^HEADROOM_PROXY_TOKEN=//p' "$file" | head -1)"
    fi
    if [ -n "$token" ] && curl -fsS --max-time 2 -H "X-Headroom-Proxy-Token: $token" "$proxy/stats" >/dev/null 2>&1; then
        printf '  Proxy:  authenticated at %s\n' "$proxy"
        rc=0
    else
        printf '  Proxy:  NOT usable at %s (unreachable, missing token, or unauthorized)\n' "$proxy"
        local seen; seen="$(ts_docker_ports headroom 2>/dev/null || true)"
        [ -n "$seen" ] && printf '          docker shows: %s\n' "$(printf '%s' "$seen" | tr '\n' ';')"
    fi
    printf '  MCP: Docker stdio; initialize is verified during headroom repair/status\n'
}

# ts_probe_agentmemory — 0 when the REST service answers at all.
ts_probe_agentmemory() {
    local rest="${1:-http://127.0.0.1:3111}" rc=1
    if ts_probe_http "$rest"; then
        printf '  Service: reachable at %s\n' "$rest"
        rc=0
    else
        printf '  Service: NOT reachable at %s\n' "$rest"
        local seen; seen="$(ts_docker_ports agentmemory 2>/dev/null || true)"
        [ -n "$seen" ] && printf '           docker shows: %s\n' "$(printf '%s' "$seen" | tr '\n' ';')"
    fi
    # The hook wiring is gated on the plugin cache, not on reachability, so a
    # missing cache is worth saying: enabling installs it, it is not an error.
    if [ -d "$HOME/.claude/plugins/cache/agentmemory" ] \
       || [ -d "${CODEX_HOME:-$HOME/.codex}/plugins/cache/agentmemory" ]; then
        printf '  Plugin:  installed\n'
    else
        printf '  Plugin:  not installed yet — turning this on installs it\n'
    fi
    return $rc
}

# ── Optional-install failure collection ────────────────────────────────────────
# NOTHING optional may ever be fatal. The bootstraps run under `set -euo
# pipefail`, and `set -e` exempts only the NON-final members of an && / || list:
#
#     brew list --cask zed >/dev/null 2>&1 || brew install --cask zed
#
# looks guarded and is not — the install is the final command, so its failure
# kills the whole script. That one line (a hand-installed /Applications/Zed.app
# that Homebrew did not know about) aborted a real install at line 55 of 207,
# taking every terminal, oh-my-zsh, chsh, chezmoi.toml and — worst — the entire
# persistence of the user's wizard answers with it, silently.
#
# So: every optional install ends in `|| ts_note_failure`, and the run reports
# what failed at the end instead of dying. This is the Windows path's existing
# discipline (windows-bootstrap.ps1 uses Install-WingetPackage "so a failure
# lands in the end-of-run report"); these two helpers bring POSIX into line.
TS_INSTALL_FAILURES=""

# ts_note_failure <what> [hint] — record and warn, never abort.
ts_note_failure() {
    local what="$1" hint="${2:-}"
    TS_INSTALL_FAILURES="${TS_INSTALL_FAILURES}${what}|${hint}
"
    echo "!! ${what} failed${hint:+ — $hint}" >&2
    return 0
}

# ts_report_failures — end-of-run summary. Returns 0 always: a report is not a
# failure, and the caller has already done everything it could.
ts_report_failures() {
    [ -n "$TS_INSTALL_FAILURES" ] || return 0
    echo
    echo "==> Some optional steps did not complete:"
    printf '%s' "$TS_INSTALL_FAILURES" | while IFS='|' read -r what hint; do
        [ -n "$what" ] || continue
        printf '    %-28s %s\n' "$what" "$hint"
    done
    echo "    Everything else was applied. Re-run the installer or the named"
    echo "    command to retry just these."
    return 0
}

# Install the selected toggleable apps via Homebrew (macOS). Idempotent: brew
# skips already-installed formulae. Debian/WSL uses common_install_selected_apps
# in _common-debian.sh instead (it needs the bespoke glow/neovim/… installers).
ts_brew_install_apps() {
    command -v brew >/dev/null 2>&1 || { echo "ts: brew not found; cannot install apps"; return 1; }
    local apps="$*"
    if [ -z "$apps" ]; then
        echo "==> No optional apps selected; skipping app install"
        return 0
    fi
    echo "==> Installing selected apps: $apps"
    local formulae="" id
    for id in $apps; do
        case "$id" in
            tmux)       formulae="$formulae tmux" ;;
            eza)        formulae="$formulae eza" ;;
            zoxide)     formulae="$formulae zoxide" ;;
            atuin)      formulae="$formulae atuin" ;;
            llmfit)     formulae="$formulae llmfit" ;;
            yazi)       formulae="$formulae yazi" ;;
            fzf)        formulae="$formulae fzf" ;;
            bat)        formulae="$formulae bat" ;;
            delta)      formulae="$formulae git-delta" ;;
            ripgrep)    formulae="$formulae ripgrep" ;;
            micro)      formulae="$formulae micro" ;;
            glow)       formulae="$formulae glow" ;;
            neovim)     formulae="$formulae neovim" ;;
            gh)         formulae="$formulae gh" ;;
            ghq)        formulae="$formulae ghq" ;;
            lazygit)    formulae="$formulae lazygit" ;;
            tldr)       formulae="$formulae tldr" ;;
            lazydocker) formulae="$formulae lazydocker" ;;
            fd)         formulae="$formulae fd" ;;
            tree)       formulae="$formulae tree" ;;
            duf)        formulae="$formulae duf" ;;
            ncdu)       formulae="$formulae ncdu" ;;
            dust)       formulae="$formulae dust" ;;
            gdu)        formulae="$formulae gdu" ;;
            btop)       formulae="$formulae btop" ;;
            bottom)     formulae="$formulae bottom" ;;
            glances)    formulae="$formulae glances" ;;
            bandwhich)  formulae="$formulae bandwhich" ;;
            gping)      formulae="$formulae gping" ;;
            rclone)     formulae="$formulae rclone" ;;
            fnm)        formulae="$formulae fnm" ;;
            node)       formulae="$formulae node" ;;
            python)     formulae="$formulae python@3.14" ;;
            uv)         formulae="$formulae uv" ;;
            pipx)       formulae="$formulae pipx" ;;
            ruff)       formulae="$formulae ruff" ;;
            ipython)    formulae="$formulae ipython" ;;
            httpie)     formulae="$formulae httpie" ;;
            poetry)     formulae="$formulae poetry" ;;
            pre-commit) formulae="$formulae pre-commit" ;;
            nvtop)      echo "==> nvtop is Linux-only; skipping on macOS" ;;
            # zed IS mapped — as a cask, handled below. Without this arm the
            # catch-all printed "no macOS package mapping; skipped" and then
            # installed it twelve lines later, so the transcript blamed the
            # wrong thing when the cask was what actually failed.
            zed)        ;;
            # herdr IS mapped — by its own installer, below. Same reason zed has
            # an empty arm: without one the catch-all blames the wrong thing.
            herdr)      ;;
            # Casks, installed by ts_install_desktops below (tap for orca).
            herdr-app|orca|t3code) ;;
            *)          ts_app_is_ai "$id" || echo "==> $id: no macOS package mapping; skipped" ;;
        esac
    done
    # `brew install $formulae` is the final command of the old `[ -n … ] && …`
    # list, so one bad bottle killed the bootstrap the same way zed did. An `if`
    # puts it in statement position where the `||` actually guards it.
    if [ -n "$formulae" ]; then
        # shellcheck disable=SC2086
        brew install $formulae || ts_note_failure "brew formulae" "retry: brew install$formulae"
    fi
    case " $apps " in *" zed "*)
        # Check the FILESYSTEM, not just Homebrew's registry. A Zed installed by
        # hand (or by zed.dev's own installer) leaves brew believing the cask is
        # absent, so a plain install collides with the existing bundle and errors
        # — which is the failure that aborted a whole bootstrap.
        #
        # A hand-placed app is not ours to replace, same rule as
        # ts_wezterm_install applies to a WezTerm outside a package manager.
        # `--cask --adopt` was tried and REJECTED: on a bundle whose xattrs brew
        # cannot rewrite it fails partway and REMOVES the app it was supposed to
        # adopt. Verified the hard way — it deleted a real /Applications/Zed.app.
        # Never adopt; never --force. Say it is there and move on.
        if brew list --cask zed >/dev/null 2>&1; then
            echo "==> zed: already installed"
        elif [ -d "${TS_ZED_APP:-/Applications/Zed.app}" ]; then
            echo "==> zed: already present at ${TS_ZED_APP:-/Applications/Zed.app} (installed outside Homebrew); leaving it alone."
        else
            brew install --cask zed || ts_note_failure "zed" "install it by hand later"
        fi ;;
    esac
    ts_install_node_lts "$apps" || ts_note_failure "Node LTS" "retry: tstack config apps node"
    ts_install_ai_clis "$apps"  || ts_note_failure "agent CLIs" "retry: tstack config apps claude,codex,…"
    ts_install_herdrs "$apps"   || ts_note_failure "herdr" "retry: tstack config apps herdr"
    ts_install_dockers "$apps"  || ts_note_failure "docker" "retry: brew install --cask docker"
    ts_install_desktops "$apps" || ts_note_failure "desktop apps" "retry: tstack config apps herdr-app,orca,t3code"
    return 0
}

# fnm installs the manager, not a runtime — without this, `node` still does not
# exist and every npm-based agent CLI below would decline. Idempotent: skipped
# when a Node is already current enough.
ts_install_node_lts() {
    case " $1 " in *" fnm "*) ;; *) return 0 ;; esac
    command -v fnm >/dev/null 2>&1 || return 0
    if [ "$(ts_node_major)" -ge 20 ] 2>/dev/null; then
        echo "==> node: $(node --version 2>/dev/null) already current"
        ts_link_fnm_node
        return 0
    fi
    echo "==> node: installing the current LTS via fnm"
    eval "$(fnm env 2>/dev/null)" || true
    fnm install --lts >/dev/null 2>&1 && fnm default lts-latest >/dev/null 2>&1 \
        || echo "!! fnm install --lts failed; run it by hand."
    eval "$(fnm env 2>/dev/null)" || true
    command -v node >/dev/null 2>&1 && echo "==> node: $(node --version)"
    ts_link_fnm_node
}

# fnm puts node on PATH per SHELL (`fnm env`), and only in a shell that ran it.
# Agent hooks run under /bin/sh with the PATH their agent started with, so a
# Claude session opened before Node existed -- or any process not launched from
# zsh -- gets "node: not found" on every agentmemory hook, each one silently
# losing its capture. ~/.local/bin is on every PATH the stack sets up, so link
# the DEFAULT version there: it follows `fnm default`, and in an interactive
# shell fnm's own per-directory entry still comes first. Never replaces a node
# that is not our link.
ts_link_fnm_node() {
    local dir bin link target
    dir="${FNM_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/fnm}"
    for bin in node npm npx; do
        target="$dir/aliases/default/bin/$bin"
        link="$HOME/.local/bin/$bin"
        [ -x "$target" ] || continue
        if [ -e "$link" ] || [ -L "$link" ]; then
            [ -L "$link" ] && [ "$(readlink "$link")" = "$target" ] && continue
            [ -L "$link" ] && case "$(readlink "$link")" in "$dir"/*) ;; *) continue ;; esac
            [ -L "$link" ] || continue
        fi
        mkdir -p "$HOME/.local/bin"
        ln -sfn "$target" "$link" && echo "==> $bin: linked into ~/.local/bin for hooks and non-interactive shells"
    done
    return 0
}

# ── Agent CLIs ─────────────────────────────────────────────────────────────────
# Not package-manager installs, so they get their own path. Each is idempotent
# (skips when already on PATH), never fatal, and only ever runs for an id the
# user actually ticked — every one of them lives in TS_APPS_OPTIONAL.
#
# Deliberately native installers and release binaries rather than npm: the Node
# on a machine is not the stack's to control (this was written on a Mac carrying
# node 10 from 2018, on which `npm` refuses to run at all), and @openai/codex
# needs Node 20+. Where npm really is the only channel, check the version and
# warn rather than fail.
ts_node_major() {
    command -v node >/dev/null 2>&1 || { echo 0; return; }
    node --version 2>/dev/null | sed -n 's/^v\([0-9][0-9]*\).*/\1/p' | head -1
}

# `npm install -g` into a prefix the user can write, else into ~/.local.
#
# A distro Node (pacman's on Omarchy, apt's nodejs) has prefix /usr, so a plain
# -g dies with EACCES on /usr/lib/node_modules - codex and gemini both failed
# that way on a fresh Omarchy. Never sudo: a root-owned global tree is what the
# next `npm update -g` then trips over. ~/.local/bin is on every stack PATH, and
# fnm/brew/mise prefixes are user-owned, so those keep the plain -g.
ts_npm_global_install() {
    local pkg="$1" prefix
    prefix="$(npm config get prefix 2>/dev/null || true)"
    if [ -n "$prefix" ] && { [ -w "$prefix/lib/node_modules" ] \
        || { [ ! -e "$prefix/lib/node_modules" ] && [ -w "$prefix" ]; }; }; then
        npm install -g "$pkg"
    else
        mkdir -p "$HOME/.local/bin"
        echo "    npm's global prefix ($prefix) is not writable; installing into ~/.local"
        # The bins land in ~/.local/bin, which a fresh login may not have on
        # PATH yet (plain Arch): without this the report says NOT FOUND and
        # every re-run installs it again. Same line as _common-debian.sh.
        case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$HOME/.local/bin:$PATH" ;; esac
        npm install -g --prefix "$HOME/.local" "$pkg"
    fi
}

ts_install_ai_cli() {
    local id="$1" bin
    bin="$(ts_app_bin "$id")"
    if command -v "$bin" >/dev/null 2>&1; then
        echo "==> $id: already installed ($(command -v "$bin"))"
        return 0
    fi
    case "$id" in
        claude)
            echo "==> claude: installing via the official installer"
            curl -fsSL https://claude.ai/install.sh | bash \
                || ts_note_failure claude "see https://docs.claude.com/en/docs/claude-code" ;;
        cursor-agent)
            echo "==> cursor-agent: installing via the official installer"
            curl -fsS https://cursor.com/install | bash \
                || ts_note_failure cursor-agent "see https://cursor.com/cli" ;;
        grok)
            # xAI ship a standalone binary, so this needs no Node at all. The
            # installer defaults to ~/.grok/bin and APPENDS a PATH line to
            # ~/.zshrc — which this stack owns whole-file, so chezmoi would wipe
            # it on the next apply. GROK_BIN_DIR puts the symlink somewhere
            # already on PATH and sidesteps that entirely.
            echo "==> grok: installing via the official installer"
            GROK_BIN_DIR="$HOME/.local/bin" bash -c \
                'curl -fsSL https://x.ai/cli/install.sh | bash' \
                || ts_note_failure grok "see https://x.ai/build" ;;
        codex|gemini|pi)
            # npm-only. @openai/codex wants Node >= 16, @google/gemini-cli >= 20,
            # @earendil-works/pi-coding-agent >= 22.19 (engines field).
            local pkg want major
            case "$id" in
                codex)  pkg="@openai/codex";     want=16 ;;
                gemini) pkg="@google/gemini-cli"; want=20 ;;
                pi)     pkg="@earendil-works/pi-coding-agent"; want=22 ;;
            esac
            major="$(ts_node_major)"
            if [ "${major:-0}" -ge "$want" ] 2>/dev/null && command -v npm >/dev/null 2>&1; then
                echo "==> $id: installing $pkg via npm"
                ts_npm_global_install "$pkg" \
                    || ts_note_failure "$id" "retry: tstack config apps $id"
            else
                # Deliberately no brew fallback for gemini: the `gemini-cli`
                # formula is deprecated upstream and scheduled for removal on
                # 2026-12-18, so installing from it would hand you a dead end.
                # Node is the supported path, and `fnm` in the runtimes group
                # is how you get one.
                echo "!! $id needs Node $want+ to install from npm (found: ${major:-none})."
                echo "   Install the runtime first: tstack config apps fnm   (then: fnm install --lts)"
            fi ;;
        *)
            echo "!! $id: no agent-CLI installer defined" ;;
    esac
}

ts_install_ai_clis() {
    local id
    for id in $1; do
        ts_app_is_ai "$id" && ts_install_ai_cli "$id"
    done
    return 0
}

# ── herdr ───────────────────────────────────────────────────────────────────────
# One Rust binary from herdr.dev's own installer. Idempotent (skips when already
# on PATH), never fatal, and only ever runs for an id actually ticked: herdr is
# `classes none` in apps.conf, so no default set pre-selects it.
#
# Not brew on macOS, deliberately -- see the comment on ts_app_is_herdr. Not apt
# or the GitHub-release fallback on Debian either: the installer resolves the
# right asset per architecture and sets up the update path that `herdr update`
# uses, and duplicating that here is how the fallback ladders in
# _common-debian.sh grew.
ts_install_herdr() {
    if command -v herdr >/dev/null 2>&1; then
        echo "==> herdr: already installed ($(command -v herdr))"
        return 0
    fi
    echo "==> herdr: installing via the official installer"
    if ! curl -fsSL https://herdr.dev/install.sh | sh; then
        echo "!! herdr install failed; see https://herdr.dev/docs/install/"
        return 0
    fi
    command -v herdr >/dev/null 2>&1 \
        || echo "!! herdr installed but not on PATH yet; open a new shell to pick it up"
    return 0
}

ts_install_herdrs() {
    local id
    for id in $1; do
        ts_app_is_herdr "$id" && ts_install_herdr
    done
    return 0
}

# docker is in the catalog but is not a package on any platform this stack
# targets, so it is route-listed for exactly the reason herdr is: the GROUP says
# what a tool IS, the ROUTE says how it arrives. Do NOT move it into `ai` to get
# a non-package install -- that hands it to ts_install_ai_cli, which has no
# branch for an engine.
#
# It lives here rather than in a distro half because the route branches on
# pacman-or-curl, and tests/test_distro.py bans each half from speaking the
# other's package manager. One implementation, the way herdr and the AI CLIs
# already are.
ts_app_is_docker() {
    case "$1" in docker) return 0 ;; *) return 1 ;; esac
}

ts_install_docker() {
    if command -v docker >/dev/null 2>&1; then
        echo "==> docker: already present ($(command -v docker))"
        return 0
    fi
    # A container never installs an engine, whatever it was ticked.
    if _ts_in_container 2>/dev/null; then
        echo "==> docker: skipped inside a container"
        return 0
    fi
    # On WSL the engine is a WINDOWS process reached through Docker Desktop's
    # integration. Installing a second one inside the distro is the mess
    # engine_advice's wsl-shim branch exists to talk people out of, so say the
    # same thing rather than creating it.
    if _ts_is_wsl 2>/dev/null; then
        echo "==> docker on WSL comes from the Windows side, not from here:"
        echo "    Docker Desktop -> Settings -> Resources -> WSL Integration -> enable this distro"
        return 0
    fi
    case "$(uname -s 2>/dev/null)" in
        Darwin)
            # `brew install docker` is the CLI ONLY: it would leave docker_kind()
            # answering `native` with no engine behind it, the worst of the four
            # states. The cask is the engine.
            #
            # And a hand-placed Docker.app is not ours to replace. `--cask
            # --adopt` on an existing bundle is what deleted a real Zed install
            # -- see ts_install_apps.
            if [ -d "${TS_DOCKER_APP:-/Applications/Docker.app}" ]; then
                echo "==> docker: already at ${TS_DOCKER_APP:-/Applications/Docker.app}; leaving it alone."
                return 0
            fi
            brew install --cask docker \
                || ts_note_failure "docker" "retry: brew install --cask docker"
            return 0
            ;;
    esac
    # Linux. Deliberately NOT apt by name: Debian ships a package called `docker`
    # that is a system-tray applet, and the engine is docker-ce from a
    # third-party repo. get.docker.com resolves that per distro -- except on
    # Arch, which refuses it and packages the engine properly.
    if ts_is_arch 2>/dev/null; then
        sudo pacman -S --needed --noconfirm docker docker-compose \
            || ts_note_failure "docker" "retry: see \`doc docker\`"
    else
        curl -fsSL https://get.docker.com | sh \
            || ts_note_failure "docker" "retry: see \`doc docker\`"
    fi
    sudo systemctl enable --now docker.service >/dev/null 2>&1 || true
    # THE GROUP. Omarchy declines it on purpose -- membership is equivalent to
    # passwordless root, because anything in it can `docker run -v /:/host` --
    # and ships omarchy-setup-security-sudoless-docker as the opt-in, behind its
    # own warning. This stack has no business quietly talking someone out of a
    # decision their distro made deliberately, so it names that distro's own
    # door instead. Same rule engine_advice's DENIED branch already follows.
    if ts_is_omarchy 2>/dev/null; then
        echo "==> docker: NOT adding you to the docker group - Omarchy declines it on purpose."
        echo "    sudo docker ...                          (per command, no escalation)"
        echo "    omarchy-setup-security-sudoless-docker   (Setup > Security, behind its warning)"
    else
        sudo usermod -aG docker "$USER" || true
        echo "!! docker: log OUT and back in before docker works for this user."
        echo "   (a new shell in the same session does not pick the group up)"
    fi
    return 0
}

ts_install_dockers() {
    local id
    for id in $1; do
        ts_app_is_docker "$id" && ts_install_docker
    done
    return 0
}

# ── Desktop agent apps (herdr-app, orca, t3code) ────────────────────────────────
# GUI workspaces for coding agents. Route-listed like herdr and docker: the group
# (`desktop`) says what they ARE, this list says how they arrive, and no single
# package manager has all three anywhere.
#
#   macOS   Homebrew casks: herdr-app, stablyai/orca/orca (a TAP -- the bare
#           `orca` cask is Plotly's unrelated tool), t3-code.
#   Debian  herdr.dev's own app installer; Orca and T3 Code from the .deb on
#           their latest GitHub release (apt resolves the deps and the package
#           owns the files, so an uninstall is `apt remove`).
#   Arch    herdr.dev's installer; Orca and T3 Code as AppImages plus a .desktop
#           entry. All three are AUR-only on Arch and the stack never runs an
#           AUR helper (tests/test_distro.py), so the vendor builds it is.
#   WSL     never: a GUI app belongs on the Windows side, and a WSL install
#           writes nothing under /mnt/c. The `desktop` platform column already
#           keeps them out of the WSL catalog; the guard below is belt and braces.
#
# A copy installed by hand is NEVER replaced -- the Zed rule (ts_brew_install_apps):
# `--adopt` on an existing bundle deleted a real app. Present means leave it.
ts_app_is_desktop() {
    case "$1" in herdr-app|orca|t3code) return 0 ;; *) return 1 ;; esac
}

# Bundle / launcher globs per id. `?` stands in for the space in "T3 Code": the
# pattern is expanded unquoted, so a literal space would split it in two.
# Orca's .desktop glob is deliberately NOT a PATH probe: /usr/bin/orca on most
# GNOME desktops is the Orca SCREEN READER, and `command -v orca` would report
# an app that is not there.
_ts_desktop_mac_bundle() {
    case "$1" in
        herdr-app) echo "Herdr.app" ;;
        orca)      echo "Orca.app" ;;
        t3code)    echo "T3?Code*.app" ;;
    esac
}
_ts_desktop_linux_entry() {
    case "$1" in
        herdr-app) echo "herdr-app.desktop" ;;
        orca)      echo "*[Oo]rca-ide*.desktop orca.desktop" ;;
        t3code)    echo "*[Tt]3*[Cc]ode*.desktop t3code.desktop" ;;
    esac
}

# Is <id> already on this machine, however it got there? Never `command -v` for
# orca/t3code (see above); herdr-app's launcher name is unambiguous.
ts_desktop_app_present() {
    local id="$1" d pat f
    if [ "$id" = herdr-app ] && command -v herdr-app >/dev/null 2>&1; then return 0; fi
    case "$(uname -s 2>/dev/null)" in
        Darwin)
            pat="$(_ts_desktop_mac_bundle "$id")"
            [ -n "$pat" ] || return 1
            for d in "${TS_APPLICATIONS_DIR:-/Applications}" "$HOME/Applications"; do
                # shellcheck disable=SC2086
                for f in "$d"/$pat; do [ -d "$f" ] && return 0; done
            done ;;
        *)
            for pat in $(_ts_desktop_linux_entry "$id"); do
                for d in "${XDG_DATA_HOME:-$HOME/.local/share}/applications" /usr/share/applications; do
                    # shellcheck disable=SC2086
                    for f in "$d"/$pat; do [ -e "$f" ] && return 0; done
                done
            done ;;
    esac
    return 1
}

# The download URL of the first asset in <repo>'s latest release matching <regex>.
# Exit 2 when the release could not be FETCHED at all (offline, DNS, the 60/h
# unauthenticated rate limit), so a caller can tell that apart from a release
# that genuinely has no such asset (exit 0, empty output) - the first is a
# retryable failure, the second is not.
_ts_github_latest_asset() {
    local json
    json="$(curl -fsSL "https://api.github.com/repos/$1/releases/latest" 2>/dev/null)" || return 2
    [ -n "$json" ] || return 2
    printf '%s\n' "$json" \
        | grep -oE '"browser_download_url":[[:space:]]*"[^"]+"' \
        | cut -d'"' -f4 \
        | grep -E "$2" \
        | head -n1
    return 0
}

# uname -m spelled the two ways these release assets use: `deb` (amd64/arm64)
# and `gnu` (x86_64/arm64). Both projects spell ARM `arm64`.
_ts_desktop_arch() {
    case "$(uname -m 2>/dev/null)" in
        aarch64|arm64) echo arm64 ;;
        *) if [ "$1" = deb ]; then echo amd64; else echo x86_64; fi ;;
    esac
}

# Release-asset regex per id and package kind (deb | appimage).
_ts_desktop_asset_re() {
    local id="$1" kind="$2"
    case "$id:$kind" in
        orca:deb)      echo "orca-ide_.*_$(_ts_desktop_arch deb)\\.deb\$" ;;
        orca:appimage) if [ "$(_ts_desktop_arch deb)" = arm64 ]
                       then echo 'orca-linux-arm64\.AppImage$'
                       else echo 'orca-linux\.AppImage$'; fi ;;
        t3code:deb)      echo "T3-Code-.*-$(_ts_desktop_arch deb)\\.deb\$" ;;
        t3code:appimage) echo "T3-Code-.*-$(_ts_desktop_arch gnu)\\.AppImage\$" ;;
    esac
}

_ts_desktop_repo() {
    case "$1" in orca) echo stablyai/orca ;; t3code) echo pingdotgg/t3code ;; esac
}
_ts_desktop_name() {
    case "$1" in herdr-app) echo "Herdr" ;; orca) echo "Orca" ;; t3code) echo "T3 Code" ;; esac
}

# Where the AppImages live. A SIBLING of the runtime clone, never inside it:
# ${XDG_DATA_HOME}/terminal-stack IS the clone on every POSIX target, and an
# untracked file there makes run_before_05-refuse-dirty-runtime refuse every
# `chezmoi apply` - which is how a fresh Omarchy install ended in "apply failed".
ts_desktop_appimage_dir() {
    echo "${XDG_DATA_HOME:-$HOME/.local/share}/terminal-stack-apps"
}

# Move an AppImage an older installer put inside the runtime clone out to
# ts_desktop_appimage_dir, repointing its launcher. Runs BEFORE the presence
# check: the launcher entry already exists, so without this the install would
# be "already installed" and the clone would stay dirty forever.
_ts_desktop_migrate_legacy() {
    local id="$1" legacy new entry
    legacy="${XDG_DATA_HOME:-$HOME/.local/share}/terminal-stack/apps"
    [ -f "$legacy/$id.AppImage" ] || return 0
    new="$(ts_desktop_appimage_dir)"
    mkdir -p "$new"
    if [ -e "$new/$id.AppImage" ]; then
        # The new location already has one, and it is the one a re-install
        # refreshes: the clone's copy can only be older. Drop it.
        rm -f "$legacy/$id.AppImage"
    else
        mv -f "$legacy/$id.AppImage" "$new/$id.AppImage" || return 0
    fi
    entry="${XDG_DATA_HOME:-$HOME/.local/share}/applications/$id.desktop"
    # Match the stable SUFFIX, not the whole old path: the same directory can
    # be spelled differently (a symlinked $HOME, a changed XDG_DATA_HOME), and a
    # missed Exec line is a launcher pointing at nothing. Rewritten in bash, not
    # sed: the new path goes into the line verbatim, never as a sed replacement.
    if [ -f "$entry" ]; then
        local line
        while IFS= read -r line || [ -n "$line" ]; do
            case "$line" in
                Exec=*terminal-stack/apps/"$id".AppImage*)
                    printf 'Exec="%s" %%U\n' "$new/$id.AppImage" ;;
                *) printf '%s\n' "$line" ;;
            esac
        done < "$entry" > "$entry.tmp" && mv -f "$entry.tmp" "$entry"
    fi
    rmdir "$legacy" 2>/dev/null || true
    echo "==> $id: moved its AppImage out of the runtime clone to $new"
}

# AppImage + launcher entry, user-space, no root. A re-run replaces the image in
# place, which is the update path.
_ts_desktop_install_appimage() {
    local id="$1" url dir img apps
    if ! url="$(_ts_github_latest_asset "$(_ts_desktop_repo "$id")" "$(_ts_desktop_asset_re "$id" appimage)")"; then
        ts_note_failure "$id" "could not read the latest $(_ts_desktop_repo "$id") release from GitHub (offline or rate-limited?); retry: tstack config apps $id"
        return 0
    fi
    if [ -z "$url" ]; then
        # Not a failure we can retry our way out of: upstream publishes no
        # AppImage (T3 Code dropped it after 0.1.9 and ships only a .deb). Say
        # where it IS, and keep the "never an AUR helper" stance.
        echo "==> $id: skipped - the latest $(_ts_desktop_repo "$id") release has no Linux AppImage for $(uname -m)."
        echo "      Options: the AUR package, or the .deb from https://github.com/$(_ts_desktop_repo "$id")/releases"
        return 0
    fi
    dir="$(ts_desktop_appimage_dir)"
    apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    img="$dir/$id.AppImage"
    mkdir -p "$dir" "$apps"
    echo "==> $id: downloading $(basename "$url")"
    if ! curl -fL --silent --show-error -o "$img.part" "$url"; then
        rm -f "$img.part"
        ts_note_failure "$id" "download failed: $url"
        return 0
    fi
    mv -f "$img.part" "$img"
    chmod 0755 "$img"
    cat > "$apps/$id.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$(_ts_desktop_name "$id")
Comment=Installed by terminal-stack (tstack config apps)
Exec="$img" %U
Terminal=false
Categories=Development;
EOF
    command -v update-desktop-database >/dev/null 2>&1 \
        && update-desktop-database "$apps" >/dev/null 2>&1 || true
    echo "==> $id: installed to $img (launcher: $(_ts_desktop_name "$id"))"
    # AppImages are FUSE 2 executables; without libfuse2 they refuse to start.
    if ! ldconfig -p 2>/dev/null | grep -q 'libfuse\.so\.2'; then
        echo "    note: AppImages need FUSE 2 (Arch: fuse2). Without it, run: $img --appimage-extract-and-run"
    fi
}

_ts_desktop_install_deb() {
    local id="$1" url tmp
    if ! url="$(_ts_github_latest_asset "$(_ts_desktop_repo "$id")" "$(_ts_desktop_asset_re "$id" deb)")"; then
        ts_note_failure "$id" "could not read the latest $(_ts_desktop_repo "$id") release from GitHub (offline or rate-limited?); retry: tstack config apps $id"
        return 0
    fi
    if [ -z "$url" ]; then
        ts_note_failure "$id" "no .deb in the latest $(_ts_desktop_repo "$id") release for $(uname -m)"
        return 0
    fi
    tmp="$(mktemp -d)"
    echo "==> $id: downloading $(basename "$url")"
    if curl -fL --silent --show-error -o "$tmp/$(basename "$url")" "$url" \
        && sudo apt-get install -y "$tmp/$(basename "$url")"; then
        echo "==> $id: installed"
    else
        ts_note_failure "$id" "retry: sudo apt-get install ./$(basename "$url")"
    fi
    rm -rf "$tmp"
}

ts_install_desktop_app() {
    local id="$1" cask
    _ts_desktop_migrate_legacy "$id"
    if ts_desktop_app_present "$id"; then
        echo "==> $id: already installed; leaving it alone."
        return 0
    fi
    if command -v _ts_in_container >/dev/null 2>&1 && _ts_in_container; then
        echo "==> $id: skipped inside a container"; return 0
    fi
    if command -v _ts_is_wsl >/dev/null 2>&1 && _ts_is_wsl; then
        echo "==> $id is a desktop app: install it on the Windows side (tstack config apps there)."
        return 0
    fi
    if command -v ts_is_headless >/dev/null 2>&1 && ts_is_headless; then
        echo "==> $id: skipped on a headless machine (it is a desktop app)"; return 0
    fi
    case "$(uname -s 2>/dev/null)" in
        Darwin)
            case "$id" in
                herdr-app)
                    if [ "$(uname -m)" != arm64 ]; then
                        echo "==> herdr-app: Herdr ships no Intel macOS build; skipped."
                        return 0
                    fi
                    cask=herdr-app ;;
                orca)   cask=stablyai/orca/orca ;;
                t3code) cask=t3-code ;;
            esac
            command -v brew >/dev/null 2>&1 || { ts_note_failure "$id" "Homebrew not found"; return 0; }
            echo "==> $id: installing the $cask cask"
            brew install --cask "$cask" || ts_note_failure "$id" "retry: brew install --cask $cask"
            return 0 ;;
    esac
    # Linux.
    if [ "$id" = herdr-app ]; then
        echo "==> herdr-app: installing via herdr.dev's app installer"
        curl -fsSL https://releases.herdr.dev/app/install.sh | sh \
            || ts_note_failure "herdr-app" "see https://herdr.dev/download/"
        return 0
    fi
    # pacman first: Arch is the AppImage route by design, and asking for apt-get
    # alone sends an Arch box that happens to carry it down the .deb path.
    if command -v pacman >/dev/null 2>&1; then
        _ts_desktop_install_appimage "$id"
    elif command -v apt-get >/dev/null 2>&1; then
        _ts_desktop_install_deb "$id"
    else
        _ts_desktop_install_appimage "$id"
    fi
    return 0
}

ts_install_desktops() {
    local id
    for id in $1; do
        ts_app_is_desktop "$id" && ts_install_desktop_app "$id"
    done
    return 0
}

# Print what each selected app resolved to, so a curl-pipe installer that failed
# quietly is visible rather than assumed.
ts_report_installed_apps() {
    local id bin path ver raw
    ts_load_node_env
    [ -z "${1:-}" ] && return 0
    echo
    echo "==> Installed tools:"
    for id in $1; do
        bin="$(ts_app_bin "$id")"
        if ts_app_is_desktop "$id"; then
            if ts_desktop_app_present "$id"; then
                printf '    %-14s %s\n' "$id" "installed (desktop app)"
            elif ! ts_app_installable "$id"; then
                printf '    %-14s %s\n' "$id" "not available on this platform"
            else
                printf '    %-14s %s\n' "$id" "NOT FOUND (desktop app)"
            fi
            continue
        fi
        if path="$(command -v "$bin" 2>/dev/null)"; then
            # Capture FIRST, then process. This used to be one four-stage
            # pipeline assigned directly, which under `set -euo pipefail` meant
            # any tool whose --version exits non-zero killed the whole function
            # — and with it `finish`, so `chezmoi apply` silently never ran.
            # tmux is exactly that tool (it wants -V and exits 1 on --version)
            # and it is FIRST in TS_APPS_RECOMMENDED, so the report died on
            # entry one every single time, printing only its own header.
            raw="$("$bin" --version 2>/dev/null || true)"
            [ -n "$raw" ] || raw="$("$bin" -V 2>/dev/null || true)"
            # Strip ANSI: btop and friends colour their own version output.
            ver="$(printf '%s\n' "$raw" | head -1 | sed $'s/\033\\[[0-9;]*m//g' | cut -c1-40 || true)"
            printf '    %-14s %s\n' "$id" "${ver:-$path}"
        elif ! ts_app_installable "$id"; then
            printf '    %-14s %s\n' "$id" "not available on this platform"
        else
            printf '    %-14s %s\n' "$id" "NOT FOUND on PATH"
        fi
    done
    echo "    (run 'exec zsh' to pick up shell integrations for newly installed tools)"
}

# ── chezmoi helpers ─────────────────────────────────────────────────────────────
ts_chezmoi_bin() {
    if [ -n "${TERMINAL_STACK_CHEZMOI:-}" ]; then echo "$TERMINAL_STACK_CHEZMOI"
    elif [ -x "$HOME/.local/bin/chezmoi" ]; then echo "$HOME/.local/bin/chezmoi"
    elif command -v chezmoi >/dev/null 2>&1; then command -v chezmoi
    elif [ -x /usr/local/bin/chezmoi ]; then echo /usr/local/bin/chezmoi
    else return 1
    fi
}

ts_toml() { echo "${HOME}/.config/chezmoi/chezmoi.toml"; }

# The canonical runtime clone location (see docs/decisions.md § "Runtime clone
# location"). WSL shares ONE clone with Windows inside the app-data dir the
# stack already owns; native Linux/macOS use the XDG data home. Pins
# The Windows username for /mnt/c paths: chezmoi [data] first, then cmd.exe interop.
# The interop half is not optional. A clone installed before the bootstrap started
# recording windowsUsername has only that answer, and ts_mirror_windows_config used to
# resolve from [data] alone and `return 0` when it came back empty -- writing no mirror
# while reporting success. That is how the two config stores silently diverged: every
# WSL-side save updated chezmoi [data] and skipped the mirror, so the next pwsh sync
# rendered Windows-side files from stale values and, for ccTtsEnabled=false, removed every
# TTS hook. Same order as run_after_90-sync-windows.sh resolve_win_user and ts-mux.sh
# win_user.
ts_win_user() {
    local wu; wu="$(ts_data_get windowsUsername 2>/dev/null || true)"
    [ -n "$wu" ] && { printf '%s' "$wu"; return 0; }
    if [ -x /mnt/c/Windows/System32/cmd.exe ]; then
        wu="$(/mnt/c/Windows/System32/cmd.exe /c 'echo %USERNAME%' 2>/dev/null | tr -d '\r\n' || true)"
        [ -n "$wu" ] && { printf '%s' "$wu"; return 0; }
    fi
    return 1
}

# Point a clone's git hooks at .githooks, so the pre-commit and pre-push gates
# actually run in it.
#
# This existed only as a claim. .githooks/pre-commit said it was "installed by
# bootstrap.sh --apply / bootstrap.ps1 -Apply, which set core.hooksPath" -- and
# neither of those files has ever existed in this repo, nothing anywhere set
# core.hooksPath, and it was unset in every clone. The repo's only automated gate
# had never run. That is how a literal TAB byte in $PROFILE survived from 54da056,
# and how services/console's suite stayed red without anyone seeing it.
#
# The interpreter tstack itself runs on. python3 is already a hard requirement of
# this stack (run_after_90-sync-windows.sh refuses to render the Windows templates
# without it), so a miss here is a broken install rather than a missing option.
# Twin: _tstack_python in dot_zshrc, Get-TstackPython in $PROFILE.
# ── terminal prompt primitives ───────────────────────────────────────────────
# These live here, not in _wizard.sh, because they are not wizard questions.
# `wso`, `ts-smb.sh`, `_smb_setup.sh`, `ts-rclone-config.sh`, `_cc_tts.sh`,
# `_cleanup.sh` and the `tstack config` menu all prompt, and none of them is the
# install questionnaire. Moving the questionnaire to Python took its whole file
# with it and left every one of those callers referring to a function that no
# longer existed -- the SMB setup, the rclone wizard, the TTS menu and five items
# of the config menu all died with "command not found" the moment they prompted.
# Sourcing _config.sh is what those files already do, so this is where the
# primitives belong. `tests/test_shell_symbols.py` now fails on the next such
# deletion instead of leaving it to be found by hand.

# Prompt on the controlling terminal: under curl|bash, stdin is the script pipe,
# so read from /dev/tty. Returns "" when there is no terminal (CI).
ts_tty_prompt() {
    local answer=""
    # Read with readline (-e) so Backspace and the arrow keys edit the line
    # instead of inserting raw control codes (^?, ^[[D); -p shows the prompt.
    # Skip cleanly when there is no controlling terminal (CI / non-interactive).
    if { true > /dev/tty; } 2>/dev/null; then
        IFS= read -e -r -p "$1" answer < /dev/tty || answer=""
    fi
    echo "$answer"
}

# One definition of "is there a human here" for every prompt in the stack, so
# headless behaviour cannot drift between them. pwsh twin: Test-TsInteractive.
ts_is_interactive() { { true > /dev/tty; } 2>/dev/null; }

# The menu prompt. Marks the default and says how to take it, accepts the
# option's name as well as its number, and RE-PROMPTS on anything else -- the old
# `case "$ans" in *) default ;; esac` silently selected option 1 for a typo, a
# stray 'y', or a fat-fingered '9', which is the opposite of what a default is
# for. Three invalid answers take the default rather than looping forever.
#
# usage: ts_prompt_choice <default-key> <title> <intro-or-empty> "key|label|note"...
# Writes the menu to /dev/tty (the caller captures stdout for the chosen key).
# Twin of bootstrap/_config.ps1 Read-TsChoice -- keep the rendered output identical.
ts_prompt_choice() {
    local def="$1" title="$2" intro="$3"; shift 3
    local n=0 opt rest key label note mark suffix ans i lower
    {
        printf '\n%s\n' "$title"
        [ -n "$intro" ] && printf '%s\n' "$intro"
        for opt in "$@"; do
            n=$((n + 1))
            key="${opt%%|*}"; rest="${opt#*|}"
            label="${rest%%|*}"; note="${rest#*|}"
            [ "$note" = "$label" ] && note=""
            mark=" "; suffix=""
            [ -n "$note" ] && suffix="  ($note)"
            if [ "$key" = "$def" ]; then mark=">"; suffix="$suffix  [default - press Enter]"; fi
            printf ' %s  %d) %s%s\n' "$mark" "$n" "$label" "$suffix"
        done
    } > /dev/tty 2>/dev/null
    n=0; for opt in "$@"; do n=$((n + 1)); done

    if ! ts_is_interactive; then
        printf 'Choose [1-%d, Enter=default]: (non-interactive - taking the default)\n' "$n" \
            > /dev/tty 2>/dev/null
        printf '%s\n' "$def"
        return 0
    fi
    local tries=0
    while [ "$tries" -lt 3 ]; do
        tries=$((tries + 1))
        ans="$(ts_tty_prompt "Choose [1-$n, Enter=default]: ")"
        ans="$(printf '%s' "$ans" | tr -d '[:space:]')"
        [ -z "$ans" ] && { printf '%s\n' "$def"; return 0; }
        case "$ans" in
            ''|*[!0-9]*) ;;
            *)  if [ "$ans" -ge 1 ] && [ "$ans" -le "$n" ]; then
                    i=0
                    for opt in "$@"; do
                        i=$((i + 1))
                        [ "$i" = "$ans" ] && { printf '%s\n' "${opt%%|*}"; return 0; }
                    done
                fi ;;
        esac
        lower="$(printf '%s' "$ans" | tr 'A-Z' 'a-z')"
        for opt in "$@"; do
            key="${opt%%|*}"
            [ "$lower" = "$(printf '%s' "$key" | tr 'A-Z' 'a-z')" ] \
                && { printf '%s\n' "$key"; return 0; }
        done
        printf "  '%s' is not one of the choices - enter 1-%s, a name, or press Enter for the default.\n" \
            "$ans" "$n" > /dev/tty 2>/dev/null
    done
    printf '  three invalid answers - taking the default.\n' > /dev/tty 2>/dev/null
    printf '%s\n' "$def"
}

ts_python() {
    local p
    for p in python3 python; do
        command -v "$p" >/dev/null 2>&1 && { command -v "$p"; return 0; }
    done
    return 1
}

# ── The installers' workspace question ─────────────────────────────────────────
# ONE copy for linux-bootstrap.sh, wsl-bootstrap.sh and mac-bootstrap.sh; the mac
# one used to carry its own, and both persisted ANY answer -- a relative word, a
# typo, text typed ahead while the install was still running. One machine ended
# up with `export WORKSPACE_DIR="tstack services"`, which broke ws/wsmb/wso, and
# because ~/.zshrc.local exports it, the next install run read it back "from env"
# and wrote it again. So every input -- env, prompt, the saved pin -- goes through
# ts_workspace_check, and the write goes through the one writer, tstack/workspace.py.
# pwsh twin: Test-TsWorkspaceChoice / Read-TsWorkspaceDir in _config.ps1.

# Resolved while the file is being sourced: bash 3.2 (macOS) leaves BASH_SOURCE
# unset inside a function called from `bash -c`, and `set -u` then aborts.
_TS_CONFIG_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")/.." 2>/dev/null && pwd -P)" || _TS_CONFIG_ROOT=""

# POSIX autodetect order; mirrors _ts_workspace (dot_zshrc) and POSIX_CANDIDATES.
ts_workspace_detect() {
    local d
    for d in "$HOME/Documents/Workspace" "$HOME/workspace" "$HOME/Workspace"; do
        [ -d "$d" ] && { printf '%s\n' "$d"; return 0; }
    done
    return 1
}

# The value ~/.zshrc.local pins, if any (last line wins, as in the shell).
ts_workspace_pinned() {
    local rc="$HOME/.zshrc.local" v
    [ -f "$rc" ] || return 1
    v="$(sed -n 's/^[[:space:]]*export[[:space:]][[:space:]]*WORKSPACE_DIR=//p' "$rc" | tail -n 1)"
    case "$v" in \"*\") v="${v#\"}"; v="${v%\"}" ;; \'*\') v="${v#\'}"; v="${v%\'}" ;; esac
    [ -n "$v" ] || return 1
    printf '%s\n' "$v"
}

# <answer> -> the normalised path on stdout and 0, or the reason on stdout and 1.
# Accepted: an absolute path (a leading ~ is expanded) to a directory that exists.
ts_workspace_check() {
    local v="$1"
    case "$v" in "~") v="$HOME" ;; "~/"*) v="$HOME/${v#\~/}" ;; esac
    [ "$v" = / ] || v="${v%/}"
    case "$v" in
        /*) ;;
        *) echo "not an absolute path"; return 1 ;;
    esac
    [ -d "$v" ] || { echo "no such directory"; return 1; }
    printf '%s\n' "$v"
}

ts_workspace_config() {
    local detected pinned current choice="" answer out tries=0 py entry
    detected="$(ts_workspace_detect)" || detected=""
    pinned="$(ts_workspace_pinned)" || pinned=""
    # The default is what `ws` resolves to today, so a rerun keeps a valid pin --
    # and a broken pin is never offered, so taking the default repairs it.
    current="$detected"
    if [ -n "$pinned" ]; then
        if out="$(ts_workspace_check "$pinned")"; then
            current="$out"
        else
            echo "$WARN ~/.zshrc.local pins WORKSPACE_DIR=\"$pinned\": $out. It will be replaced."
        fi
    fi

    if [ -n "${WORKSPACE_DIR:-}" ] && [ "${WORKSPACE_DIR}" != "$pinned" ]; then
        if out="$(ts_workspace_check "$WORKSPACE_DIR")"; then
            choice="$out"
            echo "$INFO WORKSPACE_DIR=$choice (from env; skipping prompt)"
        else
            echo "$WARN Ignoring WORKSPACE_DIR=\"$WORKSPACE_DIR\" from the environment: $out."
        fi
    fi

    if [ -z "$choice" ] && ts_is_interactive; then
        while [ "$tries" -lt 3 ]; do
            answer="$(ts_tty_prompt "Workspace directory [${current:-none}]: ")"
            [ -n "$answer" ] || break
            if out="$(ts_workspace_check "$answer")"; then
                choice="$out"
                break
            fi
            echo "$WARN \"$answer\": $out. Type an absolute path to an existing directory, or press Enter for ${current:-none}."
            tries=$((tries + 1))
        done
        [ "$tries" -lt 3 ] || echo "$WARN Three invalid answers - keeping ${current:-none}."
    fi
    choice="${choice:-$current}"

    if [ -z "$choice" ]; then
        echo "$WARN No workspace directory found or chosen."
        echo "    Set one later: tstack workspace set <dir>"
        return 0
    fi

    entry="$_TS_CONFIG_ROOT/tstack/main.py"
    py="$(ts_python)" || py=""
    if [ "$choice" = "$detected" ]; then
        echo "$INFO Workspace: $choice (autodetected; no override needed)"
        # A pin that disagrees -- the broken one above, typically -- would shadow it.
        [ -n "$pinned" ] || return 0
        if [ -n "$py" ] && [ -f "$entry" ] && "$py" "$entry" workspace reset; then
            return 0
        fi
        echo "$WARN Could not clear the WORKSPACE_DIR pin; run: tstack workspace reset"
        return 0
    fi
    [ "$choice" != "$pinned" ] || { echo "$INFO Workspace: $choice (already pinned)"; return 0; }
    if [ -n "$py" ] && [ -f "$entry" ] && "$py" "$entry" workspace set "$choice" >/dev/null; then
        echo "$INFO Pinned WORKSPACE_DIR=$choice in ~/.zshrc.local"
        return 0
    fi
    echo "$WARN Could not save the workspace; run: tstack workspace set $choice"
}

# core.hooksPath is per-clone config, so it has to be set per clone. Safe to run
# on a runtime clone too: the hooks only fire on commit or push, which nothing
# does there. Twin: Install-TsGitHooks in bootstrap/_config.ps1.
ts_install_git_hooks() {
    local dir="${1:-}"
    [ -n "$dir" ] && [ -d "$dir/.git" ] || return 0
    [ -d "$dir/.githooks" ] || return 0
    local want=".githooks" have=""
    have="$(git -C "$dir" config --local --get core.hooksPath 2>/dev/null || true)"
    [ "$have" = "$want" ] && return 0
    git -C "$dir" config --local core.hooksPath "$want" 2>/dev/null || return 0
    echo "  git hooks: core.hooksPath -> $want (pre-commit and pre-push gates active)"
}

# The canonical runtime clone location: %LOCALAPPDATA%\terminal-stack\stack on
# Windows, the XDG data home on every POSIX target INCLUDING WSL. Pins
# (TERMINAL_STACK_DIR) are only for NON-canonical locations. Twins:
# dot_zshrc _ts_canonical_clone, profile/_cleanup.ps1 Get-TsCanonicalCloneDir.
# WSL used to share the Windows clone over /mnt/c. The drvfs tax was brutal --
# `git status` 1634 ms there against 3 ms on ext4, and the 229-second apply
# noted above -- so WSL now uses the XDG data home like every other POSIX
# target, and the Windows install owns the Windows side. The old location stays
# in ts_clone_candidates so machines installed before the move still resolve.
ts_canonical_clone_dir() {
    echo "${XDG_DATA_HOME:-$HOME/.local/share}/terminal-stack"
}

# Read the sourceDir currently recorded in chezmoi.toml (empty if unset/absent).
ts_source_dir_recorded() {
    local toml; toml="$(ts_toml)"
    [ -f "$toml" ] || return 0
    grep -E '^[[:space:]]*sourceDir[[:space:]]*=' "$toml" | head -n1 \
        | sed -E 's/^[[:space:]]*sourceDir[[:space:]]*=[[:space:]]*"?([^"]*)"?.*/\1/'
}

# Write/replace the sourceDir line in chezmoi.toml, preserving everything else
# (the [data] block, windowsUsername, …). Creates the file if missing.
ts_set_source_dir() {
    local dir="$1" toml tmp; toml="$(ts_toml)"
    mkdir -p "$(dirname "$toml")"
    if [ ! -f "$toml" ]; then printf 'sourceDir = "%s"\n' "$dir" > "$toml"; return 0; fi
    tmp="$(mktemp)"
    if grep -qE '^[[:space:]]*sourceDir[[:space:]]*=' "$toml"; then
        awk -v d="$dir" '/^[[:space:]]*sourceDir[[:space:]]*=/ {print "sourceDir = \"" d "\""; next} {print}' \
            "$toml" > "$tmp" && mv "$tmp" "$toml"
    else
        { printf 'sourceDir = "%s"\n' "$dir"; cat "$toml"; } > "$tmp" && mv "$tmp" "$toml"
    fi
    rm -f "$tmp" 2>/dev/null || true
}

# Ensure chezmoi.toml's sourceDir points at <dir>. Creates the file if missing,
# repoints (preserving [data]) when it differs, no-ops when already correct.
# This is the fix for the "stale sourceDir on re-run" bug: a fresh clone at a new
# path was previously ignored because the bootstrap refused to touch an existing
# chezmoi.toml, so `chezmoi apply` kept deploying from the old clone.
ts_ensure_source_dir() {
    local dir="$1" cur; cur="$(ts_source_dir_recorded)"
    if [ -z "$cur" ]; then
        ts_set_source_dir "$dir"
        echo "$INFO chezmoi sourceDir set to $dir"
    elif [ "$cur" = "$dir" ]; then
        echo "$INFO chezmoi sourceDir already = $dir"
    else
        echo "$WARN chezmoi sourceDir was '$cur' — repointing to '$dir'"
        ts_set_source_dir "$dir"
    fi
}

# Set a scalar string key under [data], updating in place or appending.
# Uses awk + temp file (portable across GNU and BSD/macOS; no `sed -i`).
ts_data_set() {
    local key="$1" val="$2" toml tmp; toml="$(ts_toml)"
    [ -f "$toml" ] || { mkdir -p "$(dirname "$toml")"; printf '[data]\n' > "$toml"; }
    tmp="$(mktemp)"
    if grep -q "^$key = " "$toml"; then
        awk -v k="$key" -v v="$val" '$0 ~ "^"k" = " {print k" = \"" v "\""; next} {print}' "$toml" > "$tmp" && mv "$tmp" "$toml"
    elif grep -q '^\[data\]' "$toml"; then
        awk -v k="$key" -v v="$val" '{print} /^\[data\]/ && !ins {print k" = \"" v "\""; ins=1}' "$toml" > "$tmp" && mv "$tmp" "$toml"
    else
        printf '\n[data]\n%s = "%s"\n' "$key" "$val" >> "$toml"
    fi
    rm -f "$tmp" 2>/dev/null || true
}

# Set the apps array under [data].
ts_data_set_apps() {
    local toml tmp arr="" a; toml="$(ts_toml)"
    for a in "$@"; do arr="$arr${arr:+, }\"$a\""; done
    local line="apps = [$arr]"
    [ -f "$toml" ] || { mkdir -p "$(dirname "$toml")"; printf '[data]\n' > "$toml"; }
    tmp="$(mktemp)"
    if grep -q '^apps = ' "$toml"; then
        awk -v line="$line" '/^apps = / {print line; next} {print}' "$toml" > "$tmp" && mv "$tmp" "$toml"
    elif grep -q '^\[data\]' "$toml"; then
        awk -v line="$line" '{print} /^\[data\]/ && !ins {print line; ins=1}' "$toml" > "$tmp" && mv "$tmp" "$toml"
    else
        printf '\n[data]\n%s\n' "$line" >> "$toml"
    fi
    rm -f "$tmp" 2>/dev/null || true
}

# Read a derived/raw value through chezmoi (authoritative; reflects the template).
# Batched [data] read: one `chezmoi execute-template` for every key the Windows mirror
# needs. Writing that mirror made 49 separate spawns, which measured **229 seconds** on a
# combined host, because chezmoi re-reads its source state per invocation and the source
# dir lives on /mnt/c. Nobody noticed until the mirror actually started being written: the
# writer used to bail out early, so the cost was hidden behind a silent no-op.
#
# Values are framed as key=<<value>> so a value containing "=" survives. A key that is not
# prefetched still resolves, because ts_data_get falls back to its own spawn -- a missing
# entry here is only slow, never wrong. Values containing a newline are the one shape this
# cannot carry; every key below is a scalar.
TS_MIRROR_DATA_KEYS="
    ccTtsChatterboxCfgWeight ccTtsChatterboxEnergy ccTtsChatterboxTemperature 
    ccTtsChatterboxTimeout ccTtsChatterboxUrl ccTtsChatterboxVoice ccTtsDaemon 
    ccTtsDaemonPort ccTtsDebounceSec ccTtsDuckPercent ccTtsEdgeEnabled ccTtsEdgeVoice 
    ccTtsEnabled ccTtsEngine ccTtsEvents ccTtsExcitement ccTtsHaikuModel 
    ccTtsIncludeProject ccTtsKokoroFormat ccTtsKokoroSpeed ccTtsKokoroTimeout 
    ccTtsKokoroUrl ccTtsKokoroVoice ccTtsMaxChars ccTtsMessageMode ccTtsMusicMode 
    ccTtsOllamaModel ccTtsOllamaUrl ccTtsPlayer ccTtsPrefixClaude ccTtsPrefixClaudeEnabled 
    ccTtsPrefixCodex ccTtsPrefixCodexEnabled ccTtsPrefixCursor ccTtsPrefixCursorEnabled 
    ccTtsSummarizer ccTtsTemplateError ccTtsTemplatePermission ccTtsTemplateQuestion 
    ccTtsTemplateWaiting ccTtsVoicePool ccTtsVoiceByProject ccTtsProjectVoices leaderChord tmuxPrefix windowsUsername
    weztermMux weztermRestore atuinEnabled starshipPreset headroomEnabled headroomCursorMode
    cavemanEnabled agentmemoryEnabled playwrightEnabled memoryBackend herdrConfig herdrShell stackShell
    promptTransient promptTransientStyle promptNewline
    sshServer sshTargets sshWindowsPort sshWslPort sshPasswordAuth sshScope sshAgentBridge
"

ts_data_prefetch() {
    local cz tmpl="" k v line out
    cz="$(ts_chezmoi_bin)" || return 0
    for k in "$@"; do
        tmpl="${tmpl}${k}=<<{{ if hasKey . \"${k}\" }}{{ index . \"${k}\" }}{{ end }}>>
"
    done
    [ -n "$tmpl" ] || return 0
    out="$("$cz" execute-template "$tmpl" 2>/dev/null)" || return 0
    while IFS= read -r line; do
        case "$line" in *"=<<"*">>") ;; *) continue ;; esac
        k="${line%%=<<*}"
        case "$k" in ''|*[!A-Za-z0-9_]*) continue ;; esac
        v="${line#*=<<}"; v="${v%>>}"
        eval "TS_DATA_CACHE_${k}=\$v"
        eval "TS_DATA_CACHE_SET_${k}=1"
    done <<EOF
$out
EOF
}

# SSH server choices, saved on the Windows side by the wizard / tstack ssh. Read for
# the config.json mirror only, so a WSL-side save never strips them.
# Windows is authoritative for these: the wizard and `tstack ssh` save them there,
# and a WSL [data] normally lacks them. So the order is [data], then the value
# config.json already holds (TS_SSH_MIRROR_SRC, set by the mirror writer), then the
# default -- reading [data] alone reset a Windows "on" to "off" on every WSL save.
ts_ssh_get() {
    local v; v="$(ts_data_get "$1" 2>/dev/null || true)"
    if [ -z "$v" ] && [ -f "${TS_SSH_MIRROR_SRC:-}" ] && command -v python3 >/dev/null 2>&1; then
        v="$(python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1], encoding="utf-8-sig")).get(sys.argv[2], ""))
except Exception: pass' "$TS_SSH_MIRROR_SRC" "$1" 2>/dev/null || true)"
    fi
    printf '%s' "${v:-$2}"
}

ts_data_get() {
    # Prefetched value if there is one; the marker variable distinguishes "cached empty"
    # from "never fetched", which matters because plenty of these keys are legitimately "".
    local _hit=""
    eval "_hit=\${TS_DATA_CACHE_SET_${1}:-}"
    if [ -n "$_hit" ]; then
        eval "printf '%s' \"\$TS_DATA_CACHE_${1}\""
        return 0
    fi
    local cz; cz="$(ts_chezmoi_bin)" || return 1
    "$cz" execute-template "{{ if hasKey . \"$1\" }}{{ index . \"$1\" }}{{ end }}" 2>/dev/null
}

# Read the apps array as a space-separated list.
ts_data_get_apps() {
    local cz; cz="$(ts_chezmoi_bin)" || return 1
    "$cz" execute-template '{{ if hasKey . "apps" }}{{ range $i,$a := .apps }}{{ if $i }} {{ end }}{{ $a }}{{ end }}{{ end }}' 2>/dev/null
}

# Per-machine, user-global coding-agent integrations. Fresh machines default to
# off. AgentMemory alone migrates to on when its pre-toggle plugin wiring already
# exists, so an upgrade does not silently disable an established installation.
ts_agent_get() {
    local key="$1" env_name="" v=""
    case "$key" in
        headroomEnabled) env_name=TS_HEADROOM ;;
        headroomCursorMode) env_name=TS_HEADROOM_CURSOR ;;
        cavemanEnabled) env_name=TS_CAVEMAN ;;
        agentmemoryEnabled) env_name=TS_AGENTMEMORY ;;
        playwrightEnabled) env_name=TS_PLAYWRIGHT ;;
        memoryBackend) env_name=TS_MEMORY_BACKEND ;;
        *) echo "ts_agent_get: unknown key '$key'" >&2; return 2 ;;
    esac
    eval "v=\${$env_name:-}"
    [ -n "$v" ] || v="$(ts_data_get "$key" 2>/dev/null || true)"
    if [ -z "$v" ] && [ "$key" = headroomCursorMode ]; then v=mcp; fi
    # agentmemory is the default backend: it is what a machine with no answer
    # has effectively been running, since Headroom's memory needs a --memory the
    # compose file has never passed. A machine that upgrades into this key keeps
    # doing exactly what it was doing.
    if [ -z "$v" ] && [ "$key" = memoryBackend ]; then v=agentmemory; fi
    if [ -z "$v" ] && [ "$key" = agentmemoryEnabled ]; then
        if [ -d "$HOME/.claude/plugins/cache/agentmemory/agentmemory" ] \
            || [ -d "$HOME/.codex/plugins/cache/agentmemory/agentmemory" ]; then v=on; fi
        if [ -z "$v" ] && [ -d /mnt/c/Users ]; then
            local winuser=""; winuser="$(ts_win_user 2>/dev/null || true)"
            if [ -n "$winuser" ] && { [ -d "/mnt/c/Users/$winuser/.claude/plugins/cache/agentmemory/agentmemory" ] \
                || [ -d "/mnt/c/Users/$winuser/.codex/plugins/cache/agentmemory/agentmemory" ]; }; then v=on; fi
        fi
    fi
    [ -n "$v" ] || v=off
    printf '%s\n' "$(printf '%s' "$v" | tr 'A-Z' 'a-z')"
}

ts_agent_set() {
    local key="$1" value="$2"
    case "$key:$value" in
        headroomEnabled:on|headroomEnabled:off|cavemanEnabled:on|cavemanEnabled:off|agentmemoryEnabled:on|agentmemoryEnabled:off|headroomCursorMode:mcp|headroomCursorMode:byok|headroomCursorMode:off|playwrightEnabled:on|playwrightEnabled:off|memoryBackend:agentmemory|memoryBackend:headroom|memoryBackend:none) ;;
        *) echo "ts_agent_set: invalid $key=$value" >&2; return 2 ;;
    esac
    ts_data_set "$key" "$value"
    ts_mirror_windows_config
}

# ── the memory backend ───────────────────────────────────────────────────────
# AgentMemory or Headroom, never both. They do the same job, so running both
# gives you two half-filled stores and no way to know which one holds the answer
# you are looking for.
#
# This is the ONLY writer of agentmemoryEnabled. Anything that sets that key on
# its own can produce a combination the install wizard refuses to offer, which
# is how a "cannot happen" state happens.
#
# Three values:
#   agentmemory  AgentMemory remembers, Headroom compresses   (the default)
#   headroom     Headroom does both; AgentMemory is not installed
#   none         no memory at all
ts_memory_backend_get() { ts_agent_get memoryBackend; }

# The headroom stack's COMPOSE_FILE is derived, never hand-edited: Qdrant and
# Neo4j are only referenced -- and so only ever pulled -- when the overlay is
# selected, and the overlay is what passes --memory.
ts_memory_compose_spec() {                 # <backend> -> the COMPOSE_FILE value
    case "$1" in
        headroom) printf 'docker-compose.yml:docker-compose.memory.yml' ;;
        *)        printf 'docker-compose.yml' ;;
    esac
}

# Rewrite one key in a .env, in place, creating it if absent. sed -i is not
# portable (BSD wants an argument, GNU does not) and appends a newline to a file
# that lacked one, which the two script sets would then fight over.
ts_memory_write_compose_file() {           # <backend>
    local backend="$1" env_file spec tmp
    env_file="$(ts_stack_env_file headroom 2>/dev/null || true)"
    [ -n "$env_file" ] && [ -f "$env_file" ] || return 0
    spec="$(ts_memory_compose_spec "$backend")"
    tmp="$env_file.tmp.$$"
    awk -v spec="$spec" '
        /^COMPOSE_FILE=/            { print "COMPOSE_FILE=" spec; seen = 1; next }
        /^COMPOSE_PATH_SEPARATOR=/  { print; sep = 1; next }
        { print }
        END {
            if (!sep)  print "COMPOSE_PATH_SEPARATOR=:"
            if (!seen) print "COMPOSE_FILE=" spec
        }
    ' "$env_file" > "$tmp" && mv "$tmp" "$env_file"
}

ts_memory_apply() {                        # <agentmemory|headroom|none>
    local backend="$1"
    case "$backend" in
        agentmemory|headroom|none) ;;
        *) echo "ts_memory_apply: invalid backend '$backend'" >&2; return 2 ;;
    esac
    ts_agent_set memoryBackend "$backend" || return 1
    # Derived, in the same breath. A separate command to "also turn AgentMemory
    # off" is a command someone forgets to run.
    if [ "$backend" = agentmemory ]; then ts_agent_set agentmemoryEnabled on
    else                                  ts_agent_set agentmemoryEnabled off; fi
    ts_memory_write_compose_file "$backend"
}

# The agent toggles that are genuinely independent choices. agentmemoryEnabled is
# NOT among them: it is derived from memoryBackend, and ts_memory_apply is its
# only writer (see the comment above it). Every caller here follows this with
# ts_memory_apply, which is what actually records the wizard's memory answer --
# writing the derived key here and never the authoritative one is precisely how a
# machine ended up with agentmemoryEnabled=off next to memoryBackend=agentmemory,
# a combination the wizard cannot offer and ts-doctor reports as drift.
# The 4th positional argument is still accepted and ignored, so an out-of-tree
# caller does not silently start passing cursor mode into caveman.
ts_agents_save_config() {
    local headroom="${1:-off}" cursor="${2:-mcp}" caveman="${3:-off}"
    ts_data_set headroomEnabled "$headroom"
    ts_data_set headroomCursorMode "$cursor"
    ts_data_set cavemanEnabled "$caveman"
    ts_mirror_windows_config
}

# The argument is kept for call-site compatibility with the installers; what
# actually runs is `tstack agents`, which is one implementation on every platform.
ts_agents_apply_wizard() {
    local script="${1:-}" root entry python
    root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." 2>/dev/null && pwd -P)" || return 0
    entry="$root/tstack/main.py"
    [ -f "$entry" ] || return 0
    python="$(ts_python)" || return 0
    set -- "$python" "$entry" agents
    [ "${TS_WIZ_HEADROOM:-off}" = on ] && "$@" headroom on "${TS_WIZ_HEADROOM_CURSOR:-mcp}" || [ "${TS_WIZ_HEADROOM:-off}" != on ] || echo "$WARN Headroom client setup failed; retry: tstack config agents headroom repair" >&2
    [ "${TS_WIZ_CAVEMAN:-off}" = on ] && "$@" caveman on || [ "${TS_WIZ_CAVEMAN:-off}" != on ] || echo "$WARN Caveman setup failed; retry: tstack config agents caveman repair" >&2
    [ "${TS_WIZ_AGENTMEMORY:-off}" = on ] && "$@" agentmemory on || [ "${TS_WIZ_AGENTMEMORY:-off}" != on ] || echo "$WARN AgentMemory setup failed; retry: tstack config agents agentmemory repair" >&2
}

# The SERVICES half of the wizard's answers. Two steps, and they are NOT the
# same decision:
#
#   bootstrap  ALWAYS. It needs no engine, no network and no consent: it seeds
#              every services/stacks/*/.env from its tracked example, generates
#              HEADROOM_PROXY_TOKEN and NEO4J_PASSWORD, and derives headroom's
#              COMPOSE_FILE from the backend. Without it a full install leaves
#              memoryBackend=agentmemory next to no .env at all, headroom's
#              compose does not parse ("required variable HEADROOM_PROXY_TOKEN is
#              missing a value"), and Headroom.token() reads a file that is not
#              there -- which every agent-wiring step then reports as "proxy
#              token unavailable".
#   up         ONLY on TS_WIZ_SERVICES=on. It pulls 1-2 GB and starts long-lived
#              processes. THAT is what the wizard asks about.
#
# It must run BEFORE ts_agents_apply_wizard: the agent wiring probes the proxy,
# and a proxy whose token now exists turns a warning into a success.
#
# Neither step may abort the install. The product of a bootstrap is
# configuration, and an optional step that dies takes every answered question
# with it -- see the ORDERING comment in _common-posix.sh. So both end in
# ts_note_failure and the run reports them at the end.
#
# No engine probe here on purpose. `tstack services` already refuses on the
# NEEDS_ENGINE path and prints engine_advice from the one implementation of
# both; a `command -v docker` guard in this file would be a second opinion that
# is wrong in both directions (Docker Desktop's WSL stub is on PATH and exits 1
# for everything; a WSL box on interop has no Linux docker and works fine).
ts_services_apply_wizard() {
    local src="${1:-}" root entry python
    root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." 2>/dev/null && pwd -P)" || return 0
    entry="$root/tstack/main.py"
    [ -f "$entry" ] || return 0
    [ -d "$root/services/stacks" ] || return 0
    python="$(ts_python)" || return 0
    # Pinned from the bootstrap's own SOURCE_DIR: chezmoi.toml was written
    # moments ago and resolve_source_dir would usually find it, but a clone at a
    # non-candidate path -- the parity container's whole premise -- would not.
    TERMINAL_STACK_DIR="${src:-$root}" export TERMINAL_STACK_DIR

    "$python" "$entry" services bootstrap \
        || ts_note_failure "service .env files" "retry: tstack services bootstrap"

    if [ "${TS_WIZ_SERVICES:-off}" != on ]; then
        echo "$INFO Services are set up but not started."
        echo "    Start them when you want them:  tstack services up"
        echo "    See what is missing:            tstack services doctor"
        return 0
    fi
    "$python" "$entry" services up \
        || ts_note_failure "docker services" "retry: tstack services up"
    return 0
}

# ── WezTerm multiplexer domain ──────────────────────────────────────────────────
# "on"  → .wezterm.lua sets unix_domains = {{ name = 'main' }} + default_domain,
#         so panes live in wezterm-mux-server and survive a GUI crash.
# "off" → panes are spawned locally by the GUI (the default; see tstack mux -h for the
#         trade-offs). Stored on its own, not through ts_save_config, so the
#         tstack mux command can flip it without re-stating every other choice.
ts_wez_mux_get() {
    local v; v="$(ts_data_get weztermMux 2>/dev/null || true)"
    case "$v" in on|off) echo "$v" ;; *) echo off ;; esac
}

# ts_wez_mux_set <on|off> — persist, regenerate derived keys, mirror to Windows.
ts_wez_mux_set() {
    case "$1" in on|off) ;; *) echo "ts_wez_mux_set: expected on|off" >&2; return 2 ;; esac
    ts_data_set weztermMux "$1"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# ── WezTerm session restore ─────────────────────────────────────────────────────
# "on"  -> .wezterm.lua registers resurrect's gui-startup handler, so WezTerm
#          reopens the last session (tabs, panes, scrollback) at launch.
# "off" -> starts clean (the default). The autosave still runs either way, so
#          Leader+L can restore on demand. Stored on its own like weztermMux.
ts_wez_restore_get() {
    local v; v="$(ts_data_get weztermRestore 2>/dev/null || true)"
    case "$v" in on|off) echo "$v" ;; *) echo off ;; esac
}

# ts_wez_restore_set <on|off> — persist, regenerate derived keys, mirror to Windows.
ts_wez_restore_set() {
    case "$1" in on|off) ;; *) echo "ts_wez_restore_set: expected on|off" >&2; return 2 ;; esac
    ts_data_set weztermRestore "$1"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# ── atuin shell history ─────────────────────────────────────────────────────────
# "on"  -> chezmoi renders the eval line into ~/.config/terminal-stack/atuin.zsh,
#          which dot_zshrc sources. atuin then owns Ctrl+R.
# "off" -> that fragment renders empty (the default), so Ctrl+R stays with fzf.
#
# This is a saved setting rather than a `command -v atuin` guard on purpose.
# atuin *replaces* an existing binding, and the binary is frequently already
# present (a brew dependency, an old manual install) while completely dormant —
# a presence check would hijack Ctrl+R on the next apply without anyone choosing
# it. Stored on its own like weztermMux, so flipping it doesn't re-state every
# other wizard answer.
#
# dot_zshrc is deliberately NOT a chezmoi template: CLAUDE.md documents
# `chezmoi re-add ~/.zshrc`, and re-adding a rendered file into a .tmpl would
# clobber the template directives. Hence the sourced fragment.
ts_atuin_get() {
    local v; v="$(ts_data_get atuinEnabled 2>/dev/null || true)"
    case "$v" in on|off) echo "$v" ;; *) echo off ;; esac
}

# ts_atuin_set <on|off> — persist, regenerate derived keys, mirror to Windows.
ts_atuin_set() {
    case "$1" in on|off) ;; *) echo "ts_atuin_set: expected on|off" >&2; return 2 ;; esac
    ts_data_set atuinEnabled "$1"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# ── the stack's shell (Omarchy) ─────────────────────────────────────────────────
# "zsh"  -> the default: the stack lives in ~/.zshrc, as it always has.
# "bash" -> modify_dot_bashrc adds one marker block to ~/.bashrc that sources
#           ~/.config/terminal-stack/bashrc, whose functions delegate to zsh.
# Neither value runs chsh. Only Omarchy renders the block (.chezmoiignore).
ts_stack_shell_get() {
    local v; v="$(ts_data_get stackShell 2>/dev/null || true)"
    case "$v" in zsh|bash) echo "$v" ;; *) echo zsh ;; esac
}

# ts_stack_shell_set <zsh|bash> — persist and regenerate, like ts_atuin_set.
ts_stack_shell_set() {
    case "$1" in zsh|bash) ;; *) echo "ts_stack_shell_set: expected zsh|bash" >&2; return 2 ;; esac
    ts_data_set stackShell "$1"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
}

# ── herdr's managed config ──────────────────────────────────────────────────────
# "on"  -> `tstack herdr` writes ~/.config/herdr/config.toml (%APPDATA%\herdr\
#          config.toml on Windows) from the saved theme.
# "off" -> the default. herdr's own config is left alone, and flipping to off
#          restores the backup taken before the first write.
#
# Unlike atuin's fragment this is NOT rendered by chezmoi. herdr rewrites its own
# config (`herdr --default-config`, the global menu), the user hand-edits it, and
# TOML has no include mechanism -- the same "the app also writes this file"
# hazard as ~/.claude/settings.json, on a format with no cheap key splice. So one
# Python writer owns it, takes a backup first, and `off` is a restore.
#
# And, as with Ghostty: this is deliberately not a .chezmoiremove rule and not a
# sync-side delete. Both run on every machine, so either would wipe a
# hand-written herdr config on a box that never opted in. `tstack config herdr
# off` does the removal explicitly, for the machine you run it on.
#
# Default off rather than on, unlike ghosttyConfig: a machine that has never
# heard of herdr must not grow a herdr config directory on its next apply.
ts_herdr_get() {
    local v; v="$(ts_data_get herdrConfig 2>/dev/null || true)"
    case "$v" in on|off) echo "$v" ;; *) echo off ;; esac
}

# Which shell a herdr pane runs: auto|zsh|bash|pwsh|login, default auto.
#
# READ ONLY on this side. `tstack herdr shell` is the one writer and it is
# Python on ALL FOUR platforms (tstack/commands.conf gives herdr a python column
# for both), so unlike every other setting here there is no bash writer and no
# pwsh twin to keep in step -- saving and re-splicing the config file have to
# happen together, and splitting that across three implementations is how the
# store and the file come to disagree.
#
# `auto` is not "the login shell". It is the shell THIS STACK configures: pwsh
# on Windows, zsh on macOS, Ubuntu and Omarchy. On Omarchy those differ on
# purpose -- the login shell is bash and stays bash, because the fleet never
# runs chsh -- which is the case that made this a setting at all.
ts_herdr_shell_get() {
    local v; v="$(ts_data_get herdrShell 2>/dev/null || true)"
    case "$v" in auto|zsh|bash|pwsh|login) echo "$v" ;; *) echo auto ;; esac
}

# ts_herdr_set <on|off> — persist, regenerate derived keys, mirror to Windows.
ts_herdr_set() {
    case "$1" in on|off) ;; *) echo "ts_herdr_set: expected on|off" >&2; return 2 ;; esac
    ts_data_set herdrConfig "$1"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# ── Which prompt ────────────────────────────────────────────────────────────────
# "terminal-stack" (default) is this repo's own two-line Starship config; any
# other value is one of Starship's built-in presets, rendered by
# `starship preset <name>` inside dot_config/starship.toml.tmpl at apply time.
#
# Not vendored, deliberately: twelve copied TOML files would freeze at whatever
# upstream shipped the day they were copied, and the point of a preset is that it
# is Starship's rather than ours. The template falls back to our config when
# starship is not on PATH, because during a bootstrap it can be rendered before
# starship is installed and `output` on a missing binary aborts the WHOLE apply.
#
# The name is NOT validated against a hardcoded list here: `starship preset
# --list` is the authority and it grows. An unknown name renders as an empty
# config, which is why ts_starship_set asks starship first.
ts_starship_presets() {
    command -v starship >/dev/null 2>&1 || return 1
    # `--list` emits a trailing blank line, which a bare pass-through turns into
    # an empty entry in every menu and an empty "available" row on a refusal.
    starship preset --list 2>/dev/null | sed '/^[[:space:]]*$/d'
}

ts_starship_get() {
    local v; v="$(ts_data_get starshipPreset 2>/dev/null || true)"
    [ -n "$v" ] && echo "$v" || echo terminal-stack
}

# ts_starship_set <name> — persist, regenerate derived keys, mirror to Windows.
ts_starship_set() {
    local name="${1:-}"
    [ -n "$name" ] || { echo "ts_starship_set: expected a preset name" >&2; return 2; }
    if [ "$name" != terminal-stack ]; then
        if ! ts_starship_presets >/dev/null 2>&1; then
            echo "!! starship is not installed, so its presets cannot be listed." >&2
            echo "   Only 'terminal-stack' can be set without it." >&2
            return 1
        fi
        # Checked here rather than at apply time, because an unknown name makes
        # `starship preset` print nothing and the deployed config would be EMPTY
        # -- a working prompt replaced by no prompt, with nothing in the diff to
        # explain it.
        if ! ts_starship_presets | grep -qxF "$name"; then
            echo "!! no starship preset named '$name'. Available:" >&2
            ts_starship_presets | sed 's/^/     /' >&2
            echo "     terminal-stack   (this stack's own prompt)" >&2
            return 2
        fi
    fi
    ts_data_set starshipPreset "$name"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# Render one prompt exactly as it would look, without installing it.
#
# STARSHIP_SHELL must be EMPTY, not unset: with a shell name starship emits that
# shell's escaping (zsh %{...%}), which prints as literal punctuation rather than
# as colour. Empty selects the plain-ANSI path, which is what a terminal shows.
ts_starship_preview() {
    local name="${1:-terminal-stack}" cfg rc=0
    command -v starship >/dev/null 2>&1 || { echo "  (starship is not installed yet)"; return 1; }
    if [ "$name" = terminal-stack ]; then
        cfg="$HOME/.config/starship.toml"
        [ -r "$cfg" ] || { echo "  (not deployed yet -- it appears after the first apply)"; return 1; }
    else
        cfg="$(mktemp -t ts-preset)" || return 1
        # Redirect, never `-o`: mktemp CREATES the file, and `starship preset -o`
        # refuses to overwrite an existing one ("use --force"). It fails, the
        # temp file stays empty, and the preview silently shows nothing.
        starship preset "$name" > "$cfg" 2>/dev/null || { rm -f "$cfg"; echo "  (no preset named $name)"; return 1; }
        [ -s "$cfg" ] || { rm -f "$cfg"; echo "  (no preset named $name)"; return 1; }
    fi
    STARSHIP_SHELL= STARSHIP_CONFIG="$cfg" starship prompt 2>/dev/null || rc=1
    echo
    [ "$name" = terminal-stack ] || rm -f "$cfg"
    return $rc
}

# ── Ghostty config ──────────────────────────────────────────────────────────────
# "on"  (default) -> chezmoi renders ~/.config/ghostty/config and the custom
#                    light theme.
# "off"           -> .chezmoiignore drops both, so apply stops touching them.
#
# Turning it off does NOT itself delete anything: .chezmoiignore is evaluated on
# every machine, so a removal rule there would wipe a hand-written Ghostty config
# on a box that never opted in. `tstack config ghostty off` does the removal (and the
# backup restore) explicitly, for the machine you run it on.
ts_ghostty_get() {
    local v; v="$(ts_data_get ghosttyConfig 2>/dev/null || true)"
    case "$v" in on|off) echo "$v" ;; *) echo on ;; esac
}

# ts_ghostty_set <on|off> — persist, regenerate derived keys, mirror to Windows.
ts_ghostty_set() {
    case "$1" in on|off) ;; *) echo "ts_ghostty_set: expected on|off" >&2; return 2 ;; esac
    ts_data_set ghosttyConfig "$1"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# ── OS appearance detection ─────────────────────────────────────────────────────
# Echoes the baked palette (light|dark) for a theme mode. follow → detect; on any
# failure default to dark (the stack's historical look).
resolve_os_theme() {
    local mode="${1:-dark}"
    case "$mode" in
        light) echo light; return 0;;
        dark)  echo dark;  return 0;;
    esac
    if [ -r /proc/version ] && grep -qi microsoft /proc/version 2>/dev/null; then
        local v
        v="$(/mnt/c/Windows/System32/reg.exe query \
             'HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize' \
             /v AppsUseLightTheme 2>/dev/null | tr -d '\r')"
        case "$v" in *0x1*) echo light; return 0;; *0x0*) echo dark; return 0;; esac
        echo dark; return 0
    fi
    case "$(uname -s 2>/dev/null)" in
        Darwin)
            if defaults read -g AppleInterfaceStyle 2>/dev/null | grep -qi dark
            then echo dark; else echo light; fi
            return 0;;
        *)
            local cs; cs="$(gsettings get org.gnome.desktop.interface color-scheme 2>/dev/null)"
            case "$cs" in
                *dark*) echo dark; return 0;;
                *light*|*default*) echo light; return 0;;
            esac
            local th; th="$(gsettings get org.gnome.desktop.interface gtk-theme 2>/dev/null)"
            case "$th" in *-dark*|*Dark*|*-Dark*) echo dark; return 0;; esac
            echo dark; return 0;;
    esac
}

# ── Save + propagate ─────────────────────────────────────────────────────────────
# ts_save_config <leaderChord> <themeMode> <tmuxPrefix> [appId ...]
# Writes the raw choices, computes resolvedTheme, regenerates derived keys via
# `chezmoi init`, and mirrors the Windows config.json when /mnt/c is present.
ts_save_config() {
    local leader="$1" theme="$2" tprefix="$3"; shift 3 || true
    ts_data_set leaderChord "$leader"
    ts_data_set themeMode "$theme"
    ts_data_set tmuxPrefix "$tprefix"
    ts_data_set resolvedTheme "$(resolve_os_theme "$theme")"
    ts_data_set_apps "$@"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
    ts_mirror_windows_config
}

# Refresh only resolvedTheme from the live OS (used by tstack update for follow mode).
ts_refresh_resolved_theme() {
    local mode; mode="$(ts_data_get themeMode)"; [ -n "$mode" ] || mode="dark"
    ts_data_set resolvedTheme "$(resolve_os_theme "$mode")"
    local cz; if cz="$(ts_chezmoi_bin)"; then "$cz" init >/dev/null 2>&1 || true; fi
}

# Mirror the derived config to the Windows side so sync-windows.ps1 / a
# Windows-standalone tstack config agree with the source of truth.
#
# NOT on WSL any more. A WSL install is self-contained and owns only its own
# settings; writing this mirror made WSL's answers overwrite the Windows
# install's on every save, from a clone that may be at a different commit. The
# The prompt's behaviour keys, validated against their allowed values so a hand
# edit cannot reach config.json as garbage. Defaults match tstack/schema.py.
ts_prompt_setting_get() {
    local v; v="$(ts_data_get "$1" 2>/dev/null || true)"
    case "$1:$v" in
        promptTransient:on|promptTransient:off) echo "$v" ;;
        promptTransient:*) echo on ;;
        promptTransientStyle:bare|promptTransientStyle:dir|promptTransientStyle:time|promptTransientStyle:dir-time) echo "$v" ;;
        promptTransientStyle:*) echo bare ;;
        promptNewline:on|promptNewline:off) echo "$v" ;;
        promptNewline:*) echo off ;;
        *) return 2 ;;
    esac
}

# Windows side keeps its own store and writes it from pwsh.
ts_mirror_windows_config() {
    if [ -r /proc/version ] && grep -qi microsoft /proc/version 2>/dev/null; then
        return 0
    fi
    [ -d /mnt/c/Users ] || return 0
    # One render up front, so the ~49 reads below cost one chezmoi spawn between them.
    # shellcheck disable=SC2086
    ts_data_prefetch $TS_MIRROR_DATA_KEYS
    local cz; cz="$(ts_chezmoi_bin)" || return 0
    local winuser; winuser="$(ts_win_user 2>/dev/null || true)"
    if [ -z "$winuser" ] || [ ! -d "/mnt/c/Users/$winuser" ]; then
        # Loud on purpose. A silent skip leaves the Windows mirror stale while the save
        # reports success, and the next pwsh sync renders from those old values.
        echo "warning: could not resolve the Windows username - the Windows config mirror was NOT updated." >&2
        echo "  Windows-side settings keep their previous values; tstack doctor reports the divergence." >&2
        return 0
    fi
    local dst="/mnt/c/Users/$winuser/AppData/Local/terminal-stack"
    local TS_SSH_MIRROR_SRC="$dst/config.json"
    mkdir -p "$dst" 2>/dev/null || return 0
    local lk="" lm="" tm="" rt="" tr="" appscsv="" jsonapps=""
    # These six are derived expressions rather than plain [data] keys, so they cannot go
    # through ts_data_prefetch's hasKey form -- but they can still share one spawn. Six
    # separate renders cost about thirty seconds of the mirror write on a combined host.
    local _derived _dline _dk _dv
    _derived="$("$cz" execute-template 'lk=<<{{ .leaderKey }}>>
lm=<<{{ .leaderMods }}>>
tm=<<{{ .themeMode }}>>
rt=<<{{ .resolvedTheme }}>>
tr=<<{{ .tmuxPrefixResolved }}>>
appscsv=<<{{ if hasKey . "apps" }}{{ range $i,$a := .apps }}{{ if $i }},{{ end }}{{ $a }}{{ end }}{{ end }}>>' 2>/dev/null)"
    while IFS= read -r _dline; do
        case "$_dline" in *"=<<"*">>") ;; *) continue ;; esac
        _dk="${_dline%%=<<*}"
        _dv="${_dline#*=<<}"; _dv="${_dv%>>}"
        case "$_dk" in
            lk) lk="$_dv" ;;
            lm) lm="$_dv" ;;
            tm) tm="$_dv" ;;
            rt) rt="$_dv" ;;
            tr) tr="$_dv" ;;
            appscsv) appscsv="$_dv" ;;
        esac
    done <<EOF
$_derived
EOF
    local a IFS=,
    for a in $appscsv; do [ -n "$a" ] && jsonapps="$jsonapps${jsonapps:+, }\"$a\""; done
    unset IFS
    cat > "$dst/config.json" <<EOF
{
  "leaderKey": "$lk",
  "leaderMods": "$lm",
  "leaderChord": "$(ts_data_get leaderChord)",
  "themeMode": "$tm",
  "resolvedTheme": "$rt",
  "tmuxPrefix": "$(ts_data_get tmuxPrefix)",
  "tmuxPrefixResolved": "$tr",
  "weztermMux": "$(ts_wez_mux_get)",
  "weztermRestore": "$(ts_wez_restore_get)",
  "atuinEnabled": "$(ts_atuin_get)",
  "herdrConfig": "$(ts_herdr_get)",
  "sshServer": "$(ts_ssh_get sshServer off)",
  "sshTargets": "$(ts_ssh_get sshTargets both)",
  "sshWindowsPort": "$(ts_ssh_get sshWindowsPort 22)",
  "sshWslPort": "$(ts_ssh_get sshWslPort 2222)",
  "sshPasswordAuth": "$(ts_ssh_get sshPasswordAuth off)",
  "sshScope": "$(ts_ssh_get sshScope private)",
  "sshAgentBridge": "$(ts_ssh_get sshAgentBridge on)",
  "starshipPreset": "$(ts_starship_get)",
  "promptTransient": "$(ts_prompt_setting_get promptTransient)",
  "promptTransientStyle": "$(ts_prompt_setting_get promptTransientStyle)",
  "promptNewline": "$(ts_prompt_setting_get promptNewline)",
  "headroomEnabled": "$(ts_agent_get headroomEnabled)",
  "headroomCursorMode": "$(ts_agent_get headroomCursorMode)",
  "cavemanEnabled": "$(ts_agent_get cavemanEnabled)",
  "agentmemoryEnabled": "$(ts_agent_get agentmemoryEnabled)",
  "playwrightEnabled": "$(ts_agent_get playwrightEnabled)",
  "memoryBackend": "$(ts_agent_get memoryBackend)",
  "apps": [$jsonapps],
$(ts_cc_tts_json_for_mirror)
}
EOF
}
