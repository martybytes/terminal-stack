"""Regressions from a fresh Omarchy install (12/2026) that ended in `apply failed`.

The AppImage-in-the-clone half lives in test_desktop_apps.py and the WezTerm
nightly half in test_wezterm.py; these are the two bash install paths that
failed loudly but were never reported in the end-of-run summary.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.shell_support import BASH

ROOT = Path(__file__).resolve().parent.parent
needs_bash = pytest.mark.skipif(BASH is None or os.name != "posix", reason="POSIX bash only")


def _bash(script: str, tmp_path: Path, path_prefix: Path) -> subprocess.CompletedProcess:
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {
        "HOME": str(home),
        "PATH": f"{path_prefix}:/usr/bin:/bin",
        "TS_HEADLESS_RESOLVED": "1",
    }
    return subprocess.run(
        [BASH, "-c", f'PATH="{path_prefix}:$PATH"; {script}'],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
        start_new_session=True,
    )


def _npm_stub(tmp_path: Path, prefix: Path) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npm = bin_dir / "npm"
    npm.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = config ]; then echo "{prefix}"; exit 0; fi\n'
        f'echo "npm $*" >> "{tmp_path}/calls.log"\n',
        newline="\n",
    )
    npm.chmod(0o755)
    (tmp_path / "calls.log").touch()
    return bin_dir


@needs_bash
@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can write anything")
def test_a_root_owned_npm_prefix_installs_into_dot_local(tmp_path):
    """pacman's node has prefix /usr: a bare `npm install -g` died with EACCES."""
    prefix = tmp_path / "usr"
    (prefix / "lib/node_modules").mkdir(parents=True)
    (prefix / "lib/node_modules").chmod(0o555)
    try:
        bin_dir = _npm_stub(tmp_path, prefix)
        got = _bash(
            ". bootstrap/_config.sh >/dev/null 2>&1; ts_npm_global_install @openai/codex",
            tmp_path,
            bin_dir,
        )
    finally:
        (prefix / "lib/node_modules").chmod(0o755)
    calls = (tmp_path / "calls.log").read_text()
    home = tmp_path / "home"
    assert f"npm install -g --prefix {home}/.local @openai/codex" in calls, got.stdout + got.stderr


@needs_bash
def test_a_user_owned_npm_prefix_keeps_the_plain_global_install(tmp_path):
    """fnm / brew / mise prefixes are the user's: nothing changes for them."""
    prefix = tmp_path / "fnm"
    (prefix / "lib/node_modules").mkdir(parents=True)
    bin_dir = _npm_stub(tmp_path, prefix)
    _bash(
        ". bootstrap/_config.sh >/dev/null 2>&1; ts_npm_global_install @google/gemini-cli",
        tmp_path,
        bin_dir,
    )
    assert (tmp_path / "calls.log").read_text().strip() == "npm install -g @google/gemini-cli"


@needs_bash
def test_a_failed_npm_install_reaches_the_failure_summary(tmp_path):
    """codex/gemini failed and the summary still said 'Everything else was applied'."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {
        "node": "echo v26.0.0",
        "npm": 'if [ "$1" = config ]; then echo /nonexistent; exit 0; fi; exit 1',
    }.items():
        p = bin_dir / name
        p.write_text(f"#!/bin/sh\n{body}\n", newline="\n")
        p.chmod(0o755)
    got = _bash(
        ". bootstrap/_config.sh >/dev/null 2>&1; "
        "command -v codex >/dev/null 2>&1 && { echo SKIP; exit 0; }; "
        'ts_install_ai_cli codex; printf "failures=[%s]\\n" "$TS_INSTALL_FAILURES"',
        tmp_path,
        bin_dir,
    )
    if "SKIP" in got.stdout:
        pytest.skip("a real codex is on this host's PATH")
    assert "failures=[codex|" in got.stdout, got.stdout + got.stderr


@needs_bash
def test_arch_skips_a_tool_already_on_path_instead_of_fighting_its_package(tmp_path):
    """Omarchy ships the `tldr` package; tealdeer conflicts with it and failed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tldr = bin_dir / "tldr"
    tldr.write_text("#!/bin/sh\nexit 0\n", newline="\n")
    tldr.chmod(0o755)
    got = _bash(
        ". bootstrap/_config.sh >/dev/null 2>&1; . bootstrap/_common-arch.sh >/dev/null 2>&1; "
        f'ts_pacman_add() {{ echo "pacman-add $*" >> "{tmp_path}/calls.log"; }}; '
        "ts_install_ai_clis() { :; }; ts_install_herdrs() { :; }; ts_install_desktops() { :; }; "
        "common_install_selected_apps tldr",
        tmp_path,
        bin_dir,
    )
    assert "tldr: already installed" in got.stdout, got.stdout + got.stderr
    log = tmp_path / "calls.log"
    assert not log.exists() or "tealdeer" not in log.read_text()
