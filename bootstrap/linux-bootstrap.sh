#!/usr/bin/env bash
# linux-bootstrap.sh — install native-Linux prerequisites for the terminal-stack.
# Targets Debian/Ubuntu- and Arch-family distros (Omarchy included). Idempotent.
# See ../INSTALL.md § Linux for context.
#
# Difference vs wsl-bootstrap.sh: no Windows-username prompt. SOURCE_DIR itself
# is identical in both -- dirname $0/.. -- and the installers pass the same
# canonical default now that WSL keeps its clone on the Linux filesystem too.
# The post-apply hook (run_after_90-sync-windows.sh) self-no-ops when /mnt/c/Users/
# is absent, so no extra gating is required here.

set -euo pipefail

# Which package manager this host actually runs decides which half of the
# installer contract to source (_common-debian.sh for apt, _common-arch.sh for
# pacman); _common-posix.sh holds everything they share and is pulled in by
# whichever one wins. _detect.sh is sourced FIRST and on its own, because the
# choice has to be made before either candidate is loaded.
#
# This is the line whose absence made the whole installer fail on Arch at
# `sudo apt-get update` — before the questionnaire, before anything was written,
# with `sudo: apt-get: command not found` as the entire explanation.
# shellcheck source=_detect.sh
. "$(dirname -- "$0")/_detect.sh"
_TS_LIB="$(ts_common_lib)"
if [ ! -f "$(dirname -- "$0")/$_TS_LIB" ]; then
    echo "!! no installer for this host: $(ts_distro_id) (package manager: $(ts_pkg_manager))" >&2
    echo "   Supported: Debian/Ubuntu family (apt), Arch family incl. Omarchy (pacman)." >&2
    exit 1
fi
# shellcheck source=_common-debian.sh
. "$(dirname -- "$0")/$_TS_LIB"

common_require_non_root

echo "$INFO Terminal stack Linux bootstrap"
echo "    Detected: user $USER, home $HOME"
echo "    Distro:   $(ts_distro_id) ($(ts_pkg_manager)) via $_TS_LIB"

# Persist the wizard's answers. Called by common_install_all BEFORE anything
# optional runs, via TS_PERSIST_HOOK — an install that fails must never be able
# to discard answers the user already typed.
_ts_persist_wizard() {

    # chezmoi.toml — point sourceDir at this repo. No windowsUsername on native Linux.
    # ts_ensure_source_dir (from _config.sh, sourced via _common-debian.sh) creates
    # the toml or repoints a stale sourceDir, preserving any [data] block.
    # Default: the clone this script lives in (self-relative, like mac-bootstrap).
    _TS_BOOTSTRAP_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
    SOURCE_DIR="${SOURCE_DIR:-$(cd -- "$_TS_BOOTSTRAP_DIR/.." && pwd)}"
    TOML="$HOME/.config/chezmoi/chezmoi.toml"
    if [ -d "$SOURCE_DIR" ]; then
        ts_ensure_source_dir "$SOURCE_DIR"
        ts_install_git_hooks "$SOURCE_DIR"
    else
        echo "$WARN $SOURCE_DIR not found; skipping chezmoi.toml. Set SOURCE_DIR env var and re-run, or edit manually."
    fi

    # Persist the wizard's config choices into chezmoi [data] (regenerates the derived
    # leaderKey/leaderMods/resolvedTheme via `chezmoi init`). Requires chezmoi.toml.
    if [ -f "$TOML" ]; then
        # shellcheck disable=SC2086
        ts_save_config "${TS_WIZ_LEADER:-ctrl-backslash}" "${TS_WIZ_THEME:-dark}" "${TS_WIZ_TMUX:-ctrl-b}" ${TS_WIZ_APPS:-}
        ts_agents_save_config "${TS_WIZ_HEADROOM:-off}" "${TS_WIZ_HEADROOM_CURSOR:-mcp}" "${TS_WIZ_CAVEMAN:-off}" "${TS_WIZ_AGENTMEMORY:-off}"
        # The memory answer itself. Stored through ts_memory_apply, not through
        # ts_agents_save_config, because that helper writes only independent toggles
        # and this one also DERIVES agentmemoryEnabled. Without this line the wizard
        # asked the question and threw the answer away.
        ts_memory_apply "${TS_WIZ_MEMORY_BACKEND:-agentmemory}"
        # Stored on its own, not through ts_save_config: the mux key is positional-
        # argument-free by design so tstack mux can flip it without re-stating the rest.
        ts_wez_mux_set "${TS_WIZ_WEZ_MUX:-off}"
        ts_wez_restore_set "${TS_WIZ_WEZ_RESTORE:-off}"
        ts_atuin_set "${TS_WIZ_ATUIN:-off}"
        ts_stack_shell_set "${TS_WIZ_SHELL:-zsh}"
        ts_herdr_set "${TS_WIZ_HERDR:-off}"
        # Same shape as the three above: its own writer, so choosing a prompt
        # does not have to re-state every other answer.
        ts_starship_set "${TS_WIZ_STARSHIP:-terminal-stack}" || true
        ts_cc_tts_apply_wizard_choice "${TS_WIZ_CC_TTS:-off}" off "${TS_WIZ_CC_TTS_MESSAGE:-}"
        ts_cc_tts_finish
        echo "$INFO Saved terminal-stack config to $TOML [data]"
    fi
}
TS_PERSIST_HOOK=_ts_persist_wizard

# rc 3 is the wizard's "user quit at the review". Under `set -e` a bare call
# aborts here with no message; 3 is propagated so the installer can tell a
# cancellation from a genuine failure.
common_install_all || { _rc=$?; [ "$_rc" = 3 ] && exit 3; exit "$_rc"; }

# The SERVICES half. `services bootstrap` runs whatever was answered -- it needs
# no engine and no network -- and `services up` only when the wizard said so.
# BEFORE the agent wiring, because that wiring probes the proxy and reads the
# headroom .env this step is what creates.
if [ -f "${TOML:-}" ]; then
    ts_services_apply_wizard "$SOURCE_DIR"
fi

# The agent WIRING half: needs the claude/codex CLIs, so unlike the settings it
# has to wait until after the app install.
if [ -f "${TOML:-}" ]; then
    ts_agents_apply_wizard "$SOURCE_DIR"
fi

echo ""
echo "$INFO Linux bootstrap done."
# Where chezmoi landed depends on the package manager: the apt side curls it into
# ~/.local/bin, Arch has `extra/chezmoi` at /usr/bin. Print the one that exists.
echo "    Next: $(ts_chezmoi_bin 2>/dev/null || echo "$HOME/.local/bin/chezmoi") apply -v"
echo "    See INSTALL.md § Linux for the full sequence."
