"""Every file at the repo root is either a chezmoi source entry or ignored.

chezmoi's ignore file is allow-by-default: a root file nobody listed is deployed
into $HOME on every target. `uv.lock` was, for months -- a fresh Omarchy install
grew a 52-byte ~/uv.lock -- because it arrived with the dependency tooling and
nothing compared the root against .chezmoiignore. This does.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# chezmoi source-state prefixes: these ARE the deployment, by design.
SOURCE_PREFIXES = ("dot_", "modify_", "run_", "executable_", "private_", ".chezmoi")


def _tracked_root_files() -> list[str]:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git not installed")
    result = subprocess.run(
        [git, "-C", str(ROOT), "ls-files"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=False,
        start_new_session=True,
    )
    if result.returncode != 0:
        pytest.skip("not a git checkout")
    return [line for line in result.stdout.splitlines() if line and "/" not in line]


def test_no_repo_root_file_leaks_into_home():
    ignored = {
        line.strip() for line in (ROOT / ".chezmoiignore").read_text(encoding="utf-8").splitlines()
    }
    leaks = [
        name
        for name in _tracked_root_files()
        if not name.startswith(SOURCE_PREFIXES) and name not in ignored
    ]
    assert not leaks, f"deployed into $HOME by chezmoi; add to .chezmoiignore: {leaks}"
