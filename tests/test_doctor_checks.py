"""The rest of the doctor checks, plus collect() and the CLI surface.

Split from test_doctor.py only for size. Same discipline: every check gets
injected state, so a branch that only exists on macOS or on a Windows-standalone
install is still exercised from here - which is the point, since two of the four
targets cannot be run on this machine.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_doctor import as_platform, statuses  # noqa: E402
from tstack import checks, paths, store  # noqa: E402
from tstack import platform as plat  # noqa: E402
from tstack.checks import Report  # noqa: E402
from tstack.commands import doctor  # noqa: E402


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    store.clear_cache()
    for fn in (plat.kind, plat.is_wsl, plat.windows_username):
        if hasattr(fn, "cache_clear"):
            fn.cache_clear()
    monkeypatch.setattr(store, "chezmoi_data", lambda: {})
    monkeypatch.setattr(store, "mirror", lambda: {})
    monkeypatch.setattr(store, "mirror_path", lambda: None)
    monkeypatch.setattr(doctor, "_probe_http", lambda *a, **k: False)
    # check_git_hooks reads the AMBIENT working directory, which is a dev clone
    # whenever the suite runs from one. Left live it makes every report in this
    # module depend on where pytest was invoked from -- exactly what the module
    # docstring says it does not do. Reachability gets its own test below.
    monkeypatch.setattr(paths, "dev_clone_at", lambda *a, **k: None)
    yield
    store.clear_cache()


# ------------------------------------------------- shell integration and PATH


def test_shell_integration_wants_the_block_on_posix(monkeypatch, tmp_path):
    as_platform(monkeypatch, plat.LINUX)
    home = tmp_path / "h"
    home.mkdir()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))

    missing = Report()
    doctor.check_shell_integration(missing)
    assert statuses(missing)["zshrc"] == checks.FAIL

    (home / ".zshrc").write_text("nothing of ours here\n", encoding="utf-8")
    stale = Report()
    doctor.check_shell_integration(stale)
    assert statuses(stale)["zshrc"] == checks.FAIL
    assert statuses(stale)["zshrc-doc"] == checks.FAIL

    (home / ".zshrc").write_text("# terminal-stack-zsh-start\n# doc-start\n", encoding="utf-8")
    good = Report()
    doctor.check_shell_integration(good)
    assert statuses(good) == {"zshrc": checks.OK, "zshrc-doc": checks.OK}


def test_shell_integration_wants_the_block_on_windows(monkeypatch, tmp_path):
    as_platform(monkeypatch, plat.WINDOWS)
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path / "nowhere"))
    monkeypatch.delenv("TS_PROFILE_PATH", raising=False)

    absent = Report()
    doctor.check_shell_integration(absent)
    assert statuses(absent)["pwsh-profile"] == checks.FAIL

    profile = tmp_path / "Microsoft.PowerShell_profile.ps1"
    profile.write_text("# ---- terminal-stack-update-start ----\n", encoding="utf-8")
    monkeypatch.setenv("TS_PROFILE_PATH", str(profile))
    good = Report()
    doctor.check_shell_integration(good)
    assert statuses(good)["pwsh-profile"] == checks.OK


def test_windows_does_not_demand_zsh_on_path(monkeypatch):
    as_platform(monkeypatch, plat.WINDOWS)
    report = Report()
    doctor.check_tools_on_path(report)
    assert "path-zsh" not in statuses(report)

    as_platform(monkeypatch, plat.LINUX)
    posix = Report()
    doctor.check_tools_on_path(posix)
    assert "path-zsh" in statuses(posix)


# ------------------------------------------------------------- store checks


def test_config_store_divergence_is_reported_with_both_values(monkeypatch, tmp_path):
    """Windows-side rule, unchanged. Only the platform moved: a WSL install no
    longer writes the mirror, so it is the Windows install that must notice the
    two stores disagreeing."""
    as_platform(monkeypatch, plat.WINDOWS)
    # A Windows machine WITH a configured chezmoi: that is the only one where
    # two stores exist to disagree. (Deciding this by the developer's real
    # chezmoi.toml is how this test passed locally and failed on every runner.)
    monkeypatch.setattr(store, "writes_to_mirror", lambda: False)
    mirror = tmp_path / "config.json"
    mirror.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(store, "mirror_path", lambda: mirror)
    monkeypatch.setattr(store, "chezmoi_data", lambda: {"weztermMux": "on"})
    monkeypatch.setattr(store, "divergences", lambda: [("weztermMux", "on", "false")])
    report = Report()
    doctor.check_config_stores(report)
    assert statuses(report)["config-divergence"] == checks.FAIL
    message = next(r.message for r in report.results if r.check == "config-divergence")
    assert "'on'" in message and "'false'" in message


def test_a_missing_mirror_is_a_failure_on_windows_and_silent_on_wsl(monkeypatch):
    monkeypatch.setattr(store, "mirror_path", lambda: None)

    as_platform(monkeypatch, plat.WINDOWS)
    win = Report()
    doctor.check_config_stores(win)
    assert statuses(win)["config-mirror"] == checks.FAIL

    as_platform(monkeypatch, plat.WSL)
    wsl = Report()
    doctor.check_config_stores(wsl)
    assert wsl.results == []


def test_config_stores_are_not_checked_on_native_posix(monkeypatch):
    as_platform(monkeypatch, plat.LINUX)
    report = Report()
    doctor.check_config_stores(report)
    assert report.results == []


# --------------------------------------------------------------- clone notes


def test_other_clones_are_a_note_listing_them(monkeypatch, tmp_path):
    here, there = tmp_path / "a", tmp_path / "b"
    here.mkdir()
    there.mkdir()
    monkeypatch.setattr(
        paths, "clones", lambda: [paths.Clone(here, "origin", ""), paths.Clone(there, "origin", "")]
    )
    report = Report()
    doctor.check_other_clones(report, here)
    assert statuses(report)["other-clones"] == checks.NOTE
    assert str(there) in report.results[0].message


def test_a_single_clone_produces_no_note(monkeypatch, tmp_path):
    here = tmp_path / "a"
    here.mkdir()
    monkeypatch.setattr(paths, "clones", lambda: [paths.Clone(here, "origin", "")])
    report = Report()
    doctor.check_other_clones(report, here)
    assert report.results == []


def _version(branch: str, upstream: str, dirty: bool = False) -> dict:
    return {
        "path": "",
        "sha": "",
        "short": "",
        "branch": branch,
        "upstream": upstream,
        "subject": "",
        "dirty": dirty,
    }


def test_a_clone_on_the_release_branch_is_ok(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "clone_version", lambda _s: _version("main", "origin/main"))
    report = Report()
    doctor.check_clone_branch(report, tmp_path / "runtime")
    assert statuses(report)["clone-branch"] == checks.OK


def test_a_clone_on_another_live_branch_is_a_note_not_a_failure(monkeypatch, tmp_path):
    """Testing unreleased work on a runtime clone is legitimate; say so, don't fail."""
    monkeypatch.setattr(paths, "clone_version", lambda _s: _version("develop", "origin/develop"))
    report = Report()
    doctor.check_clone_branch(report, tmp_path / "runtime")
    assert statuses(report)["clone-branch"] == checks.NOTE
    assert report.issues == 0
    assert "develop" in report.results[0].message


def test_a_clone_whose_upstream_is_gone_fails(monkeypatch, tmp_path):
    """The state that started this: branch merged and deleted, so nothing can pull."""
    monkeypatch.setattr(paths, "clone_version", lambda _s: _version("feat/gone", ""))
    report = Report()
    doctor.check_clone_branch(report, tmp_path / "runtime")
    assert statuses(report)["clone-branch"] == checks.FAIL
    assert "feat/gone" in report.results[0].message


def test_a_detached_head_is_named_as_such(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "clone_version", lambda _s: _version("HEAD", ""))
    report = Report()
    doctor.check_clone_branch(report, tmp_path / "runtime")
    assert "detached HEAD" in report.results[0].message


def test_a_dev_clone_is_never_nagged_about_its_branch(monkeypatch, tmp_path):
    """A dev checkout on a feature branch is the point of a dev checkout."""
    monkeypatch.setattr(paths, "is_dev_clone", lambda _p: True)
    monkeypatch.setattr(paths, "clone_version", lambda _s: _version("feat/x", ""))
    report = Report()
    doctor.check_clone_branch(report, tmp_path / "dev")
    assert report.results == []


def test_repair_refuses_to_switch_a_dirty_clone(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(paths, "is_dev_clone", lambda _p: False)
    monkeypatch.setattr(paths, "clone_version", lambda _s: _version("feat/gone", "", dirty=True))
    ran = []
    monkeypatch.setattr(doctor, "_run", lambda argv, **k: ran.append(argv))
    assert doctor.repair_clone_branch(tmp_path) == 1
    assert ran == [], "a branch switch must not touch uncommitted work"
    assert "uncommitted changes" in capsys.readouterr().err


def test_git_hooks_are_only_checked_in_a_dev_clone(tmp_path):
    runtime = tmp_path / "runtime"
    (runtime / ".githooks").mkdir(parents=True)
    report = Report()
    doctor.check_git_hooks(report, runtime)
    assert report.results == [], "a runtime clone never commits, so it needs no hook"


def test_git_hooks_is_reachable_when_the_resolved_clone_is_the_runtime_one(monkeypatch, tmp_path):
    """The check was DEAD, and its other tests could not see it.

    They pass a dev clone straight in, so they exercise the body. collect() can
    only ever pass the RESOLVED clone, and resolve_source_dir() refuses to return
    a dev clone by design -- so on any machine with a runtime clone the check
    returned early and never fired. This pins the reachability rather than the
    body: resolved clone is the runtime one, the developer is standing in a dev
    clone, and the check must still report.
    """
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    dev = tmp_path / "src" / "github.com" / "o" / "terminal-stack"
    (dev / ".githooks").mkdir(parents=True)
    monkeypatch.setattr(paths, "dev_clone_at", lambda *a, **k: dev)
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 1, "", "")
    )
    report = Report()
    doctor.check_git_hooks(report, runtime)
    assert statuses(report)["git-hooks"] == checks.FAIL
    assert str(dev) in report.results[0].hint, "the hint must name the clone to fix"


def test_git_hooks_missing_in_a_dev_clone_is_a_failure(monkeypatch, tmp_path):
    dev = tmp_path / "src" / "github.com" / "o" / "terminal-stack"
    (dev / ".githooks").mkdir(parents=True)
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 1, "", "")
    )
    report = Report()
    doctor.check_git_hooks(report, dev)
    assert statuses(report)["git-hooks"] == checks.FAIL
    assert "core.hooksPath" in report.results[0].hint


def test_git_hooks_set_in_a_dev_clone_is_ok(monkeypatch, tmp_path):
    dev = tmp_path / "src" / "github.com" / "o" / "terminal-stack"
    (dev / ".githooks").mkdir(parents=True)
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, ".githooks\n", "")
    )
    report = Report()
    doctor.check_git_hooks(report, dev)
    assert statuses(report)["git-hooks"] == checks.OK


def test_the_wsl_docker_shim_warns_about_an_ext4_clone(monkeypatch, tmp_path):
    """The one sharp edge the clone move creates. On the docker "wsl-shim" path
    the engine is a Windows process that cannot bind-mount a path reaching it as
    a 9p share -- and it surfaces inside a container as tar reporting a missing
    file, which reads as a corrupt archive rather than a broken mount.

    A note, not a failure: the stack is fine, only the services stack is hurt,
    and the fix is one checkbox.
    """
    from tstack import engine

    as_platform(monkeypatch, plat.WSL)
    monkeypatch.setattr(engine, "docker_kind", lambda: engine.WSL_SHIM)
    report = Report()
    doctor.check_wsl_docker_shim(report, Path("/home/u/.local/share/terminal-stack"))
    assert statuses(report)["wsl-docker-shim"] == checks.NOTE
    assert "WSL Integration" in report.results[0].hint


def test_a_native_docker_on_wsl_says_nothing(monkeypatch):
    """The common case, and the one this machine is in: Docker Desktop with WSL
    integration ON gives a native Linux docker, which mounts ext4 fine."""
    from tstack import engine

    as_platform(monkeypatch, plat.WSL)
    monkeypatch.setattr(engine, "docker_kind", lambda: engine.NATIVE)
    report = Report()
    doctor.check_wsl_docker_shim(report, Path("/home/u/.local/share/terminal-stack"))
    assert report.results == []


def test_the_shim_check_is_silent_off_wsl(monkeypatch):
    as_platform(monkeypatch, plat.WINDOWS)
    report = Report()
    doctor.check_wsl_docker_shim(report, Path("C:/x"))
    assert report.results == []


def test_the_config_stores_are_not_compared_on_wsl(monkeypatch, tmp_path):
    """A WSL install owns only its own settings now. Comparing them against a
    store the Windows install writes reported a divergence on every key the two
    machines are entitled to disagree about."""
    as_platform(monkeypatch, plat.WSL)
    mirror = tmp_path / "config.json"
    mirror.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(store, "mirror_path", lambda: mirror)
    monkeypatch.setattr(store, "divergences", lambda: [("weztermMux", "on", "false")])
    report = Report()
    doctor.check_config_stores(report)
    assert report.results == []


def test_git_ssh_command_is_windows_only(monkeypatch):
    """A C:/ path in core.sshCommand would break git on every POSIX target, so
    the setting is not shipped there and the check must stay silent."""
    as_platform(monkeypatch, plat.WSL)
    report = Report()
    doctor.check_git_ssh_command(report)
    assert report.results == [], "on WSL this measured WSL's own git, which must use Linux ssh"
    as_platform(monkeypatch, plat.LINUX)
    doctor.check_git_ssh_command(report)
    assert report.results == []


def test_git_ssh_command_unset_is_a_failure(monkeypatch):
    """The reported bug: git falls back to Git for Windows' bundled MSYS ssh,
    which cannot reach the agent pipe, so every command prompts for the
    passphrase while ssh-add lists the keys."""
    as_platform(monkeypatch, plat.WINDOWS)
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 1, "", "")
    )
    report = Report()
    doctor.check_git_ssh_command(report)
    assert statuses(report)["git-ssh-command"] == checks.FAIL
    assert "tstack apply" in report.results[0].hint


def test_git_ssh_command_pointing_at_a_missing_binary_is_a_failure(monkeypatch, tmp_path):
    """A machine without the Windows OpenSSH client feature. Naming the gap
    beats git failing with a bare exec error on every fetch."""
    as_platform(monkeypatch, plat.WINDOWS)
    gone = tmp_path / "System32" / "OpenSSH" / "ssh.exe"
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, str(gone), "")
    )
    report = Report()
    doctor.check_git_ssh_command(report)
    assert statuses(report)["git-ssh-command"] == checks.FAIL


def test_git_ssh_command_set_to_another_ssh_is_a_note_not_a_failure(monkeypatch, tmp_path):
    """Someone may deliberately route through 1Password or a custom agent. That
    is their call -- say so, do not fail an install over it."""
    as_platform(monkeypatch, plat.WINDOWS)
    other = tmp_path / "ssh.exe"
    other.write_text("", encoding="utf-8")
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, str(other), "")
    )
    report = Report()
    doctor.check_git_ssh_command(report)
    assert statuses(report)["git-ssh-command"] == checks.NOTE


def test_git_ssh_command_pointing_at_windows_openssh_is_ok(monkeypatch, tmp_path):
    native = tmp_path / "Windows" / "System32" / "OpenSSH" / "ssh.exe"
    native.parent.mkdir(parents=True)
    native.write_text("", encoding="utf-8")
    as_platform(monkeypatch, plat.WINDOWS)
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, str(native), "")
    )
    report = Report()
    doctor.check_git_ssh_command(report)
    assert statuses(report)["git-ssh-command"] == checks.OK


# ------------------------------------------------------------ agentmemory/tts


def test_agentmemory_wiring_is_silent_when_the_backend_is_off(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "get", lambda k, d=None: "off")
    report = Report()
    doctor.check_agentmemory_wiring(report, tmp_path)
    assert report.results == []


def test_agentmemory_wiring_failure_names_the_repair(monkeypatch, tmp_path):
    as_platform(monkeypatch, plat.LINUX)
    (tmp_path / "bootstrap").mkdir()
    (tmp_path / "bootstrap" / "ts-agentmemory.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(store, "get", lambda k, d=None: "on")
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 3, "", "")
    )
    report = Report()
    doctor.check_agentmemory_wiring(report, tmp_path)
    assert statuses(report)["agentmemory-wiring"] == checks.FAIL
    assert "repair" in report.results[0].hint


def test_claude_tts_hooks_missing_is_a_failure(monkeypatch, tmp_path):
    as_platform(monkeypatch, plat.WINDOWS)
    home = tmp_path / "h"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text('{"hooks":{}}', encoding="utf-8")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    report = Report()
    doctor._check_claude_tts_hooks(report)
    assert statuses(report)["tts-hooks"] == checks.FAIL


def test_claude_tts_hooks_present_is_ok(monkeypatch, tmp_path):
    as_platform(monkeypatch, plat.WINDOWS)
    home = tmp_path / "h"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text(
        '{"hooks": "terminal-stack-tts.exe hook stop"}', encoding="utf-8"
    )
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    report = Report()
    doctor._check_claude_tts_hooks(report)
    assert statuses(report)["tts-hooks"] == checks.OK


def test_the_tts_port_falls_back_when_the_config_is_unreadable(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    assert doctor._tts_port() == 8890
    cfg = tmp_path / ".claude" / "tts"
    cfg.mkdir(parents=True)
    (cfg / "config.json").write_text('{"daemon": {"port": 9999}}', encoding="utf-8")
    assert doctor._tts_port() == 9999
    (cfg / "config.json").write_text("not json", encoding="utf-8")
    assert doctor._tts_port() == 8890


# ------------------------------------------------------------- collect / main


def _stub_everything(monkeypatch, tmp_path, *, healthy: bool) -> None:
    as_platform(monkeypatch, plat.LINUX)
    clone = tmp_path / "clone"
    (clone / ".git").mkdir(parents=True, exist_ok=True)
    # A real file: check_chezmoi verifies the binary exists, which is one of the
    # bugs this port fixed, so a stub returning a fictional path would fail here
    # for the right reason and make the test look wrong.
    binary = tmp_path / "chezmoi"
    binary.write_text("", encoding="utf-8")
    monkeypatch.setattr(plat, "find_chezmoi", lambda: str(binary))
    monkeypatch.setattr(
        doctor, "_run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, str(clone), "")
    )
    monkeypatch.setattr(paths, "resolve_source_dir", lambda *a, **k: clone)
    monkeypatch.setattr(paths, "is_stack_clone", lambda p: True)
    monkeypatch.setattr(paths, "clones", lambda: [paths.Clone(clone, "origin", "")])
    monkeypatch.setattr(paths, "canonical_clone_dir", lambda: clone)
    monkeypatch.setattr(
        store,
        "get",
        lambda k, d=None: {
            "memoryBackend": "agentmemory",
            "agentmemoryEnabled": "on" if healthy else "off",
            "ccTtsEnabled": "false",
        }.get(k, d or ""),
    )
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / ".zshrc").write_text("terminal-stack-zsh-start\ndoc-start\n", encoding="utf-8")
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    # A healthy machine with agentmemory ON has the plugin installed somewhere.
    # Without a cache the wiring check correctly reports "enabled but not
    # installed for any agent" -- which is the whole point of that gate, so the
    # sandbox has to be honest about which machine it is pretending to be.
    if healthy:
        (home / ".claude/plugins/cache/agentmemory/agentmemory").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CODEX_HOME", str(home / ".codex"))
    monkeypatch.setattr(doctor.shutil, "which", lambda t: "/usr/bin/" + t)
    # herdr is optional, and its checks read the real machine. The `which` stub
    # above answers yes to every program, so without this the sandbox grows a
    # herdr AND a tmux and reports the prefix collision between them -- on a box
    # that has neither. Say which machine this is pretending to be rather than
    # inheriting whatever the developer running the suite happens to have.
    monkeypatch.setattr(doctor.herdr, "binary", lambda: None)
    # Docker Desktop's integration is asked of wsl.exe and tasklist.exe, which the
    # `which` stub above would otherwise send to the real machine.
    monkeypatch.setattr(doctor.docker_desktop, "integration_status", lambda: ("n/a", []))


def test_collect_runs_every_check_without_touching_the_machine(monkeypatch, tmp_path):
    _stub_everything(monkeypatch, tmp_path, healthy=True)
    report = doctor.collect()
    ids = {r.check for r in report.results}
    assert {"clone", "zshrc", "path-zsh", "memory-backend"} <= ids
    assert report.issues == 0


def test_main_exit_code_follows_the_health(monkeypatch, tmp_path, capsys):
    _stub_everything(monkeypatch, tmp_path, healthy=True)
    assert doctor.main([]) == 0
    assert doctor.PASSED in capsys.readouterr().out

    _stub_everything(monkeypatch, tmp_path, healthy=False)
    assert doctor.main([]) == 1
    assert "issue(s) found" in capsys.readouterr().out


def test_main_json_emits_a_parseable_document(monkeypatch, tmp_path, capsys):
    _stub_everything(monkeypatch, tmp_path, healthy=True)
    assert doctor.main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["platform"] == plat.LINUX
    assert payload["issues"] == 0
    assert all({"check", "status", "message"} <= set(c) for c in payload["checks"])


def test_main_quiet_prints_nothing_when_healthy(monkeypatch, tmp_path, capsys):
    _stub_everything(monkeypatch, tmp_path, healthy=True)
    assert doctor.main(["--quiet"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_repair_without_a_clone_says_so(capsys):
    assert doctor.repair(None) == 1
    assert "no clone to repair" in capsys.readouterr().err


def test_repair_needs_the_cleanup_helper(tmp_path, capsys):
    assert doctor.repair(tmp_path) == 1
    assert "not found" in capsys.readouterr().err


def test_repair_runs_the_cleanup_checklist(monkeypatch, tmp_path, capsys):
    """It used to PRINT the checklist's path with "follow the prompts" and return
    0 without running it, so every "repair: tstack doctor --repair" hint led
    nowhere."""
    as_platform(monkeypatch, plat.LINUX)
    (tmp_path / "bootstrap").mkdir()
    (tmp_path / "bootstrap" / "_cleanup.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    ran: list[list[str]] = []
    monkeypatch.setattr(doctor, "repair_clone_branch", lambda s: 0)
    monkeypatch.setattr(doctor, "repair_headroom_token", lambda: 0)
    monkeypatch.setattr(doctor, "repair_clone_location", lambda s: 0)
    monkeypatch.setattr(doctor, "_run_attached", lambda argv: ran.append(argv) or 0)
    assert doctor.repair(tmp_path) == 0
    assert "cleanup checklist" in capsys.readouterr().out
    assert ran and "ts_cleanup_menu" in ran[0][-1] and str(tmp_path) in ran[0][-1]


# ------------------------------------------------------- the prompt preset


def _prompt_report(monkeypatch, preset: str, *, starship: str | None, presets: list[str]):
    from tstack import checks as tschecks
    from tstack import store as tsstore
    from tstack.commands import doctor as doc

    monkeypatch.setattr(
        tsstore, "get", lambda k, d=None: preset if k == "starshipPreset" else (d or "")
    )
    monkeypatch.setattr(doc.shutil, "which", lambda name: starship)
    monkeypatch.setattr(doc, "_starship_presets", lambda _s: presets)
    report = tschecks.Report()
    doc.check_prompt(report)
    return report


def test_the_default_prompt_is_not_reported_at_all(monkeypatch):
    """`terminal-stack` is the actual answer, not a fallback. A check that says
    "ok" for it adds a line to every run and tells nobody anything."""
    report = _prompt_report(monkeypatch, "terminal-stack", starship="/s", presets=["tokyo-night"])
    assert report.results == []


def test_a_chosen_preset_with_no_starship_is_a_failure_not_a_note(monkeypatch):
    """The template falls back to this stack's own prompt when starship is
    missing -- deliberately, because a bootstrap can render it before starship
    exists and chezmoi's `output` on a missing binary aborts the WHOLE apply.

    The cost of that safety is a machine whose setting says one thing and whose
    prompt is another, with nothing reporting it. That is what doctor is for.
    """
    report = _prompt_report(monkeypatch, "tokyo-night", starship=None, presets=[])
    assert report.issues == 1
    said = report.results[0].render()
    assert "not on PATH" in said and "this stack's own" in said
    assert "install starship" in said, "a failing check names the fix"


def test_an_unknown_preset_is_reported_as_an_empty_config(monkeypatch):
    """`starship preset nonsense` prints nothing and exits non-zero, so the
    rendered config is EMPTY -- a working prompt replaced by no prompt. The set
    check at save time is the guard; this catches a value that got in another
    way, such as a hand-edited chezmoi.toml."""
    report = _prompt_report(
        monkeypatch, "nonsense", starship="/s", presets=["tokyo-night", "jetpack"]
    )
    assert report.issues == 1
    assert "EMPTY config" in report.results[0].render()


def test_a_valid_preset_reports_ok(monkeypatch):
    report = _prompt_report(monkeypatch, "tokyo-night", starship="/s", presets=["tokyo-night"])
    assert report.issues == 0
    assert "tokyo-night" in report.results[0].render()


def test_an_unlistable_starship_does_not_invent_a_failure(monkeypatch):
    """If `starship preset --list` cannot be read, the honest answer is that the
    name could not be checked -- not that it is wrong. Failing here would report
    every preset as broken on a starship whose CLI changed."""
    report = _prompt_report(monkeypatch, "tokyo-night", starship="/s", presets=[])
    assert report.issues == 0


def test_the_prompt_check_runs_in_collect():
    """A check nothing calls is a check that does not exist."""
    import inspect

    from tstack.commands import doctor as doc

    assert "check_prompt(report)" in inspect.getsource(doc.collect)


# ------------------------------------------------------------ winget symlinks


def _symlink_report(monkeypatch, *, ssh, links, blocked):
    monkeypatch.setattr(doctor, "winget_links", lambda: Path(links) if links else None)
    monkeypatch.setattr(doctor, "remote_symlinks_blocked", lambda: blocked)
    if ssh:
        monkeypatch.setenv("SSH_CONNECTION", "10.0.0.9 5000 10.0.0.2 2222")
    else:
        monkeypatch.delenv("SSH_CONNECTION", raising=False)
    report = Report()
    doctor.check_winget_symlinks(report)
    return report


def test_the_winget_symlink_check_says_nothing_in_a_local_session(monkeypatch, tmp_path):
    """The same machine at the console follows those symlinks happily, so a local
    `tstack doctor` reporting them would be reporting a non-problem."""
    report = _symlink_report(monkeypatch, ssh=False, links=str(tmp_path), blocked=True)
    assert report.results == []


def test_the_winget_symlink_check_says_nothing_once_the_policy_allows_it(monkeypatch, tmp_path):
    report = _symlink_report(monkeypatch, ssh=True, links=str(tmp_path), blocked=False)
    assert report.results == []


def test_the_winget_symlink_check_is_a_note_carrying_the_fsutil_command(monkeypatch, tmp_path):
    """NOTE, not FAIL: machine policy rather than a broken install, and the
    repair needs an elevation this process does not have. The hint has to be the
    command itself -- naming the symptom without it is what left this
    undiagnosed over ssh."""
    report = _symlink_report(monkeypatch, ssh=True, links=str(tmp_path), blocked=True)
    assert [r.status for r in report.results] == [checks.NOTE]
    assert report.issues == 0
    line = report.results[0].render()
    assert "fsutil behavior set SymlinkEvaluation R2L:1" in line
    assert "ELEVATED" in line


def test_a_missing_registry_value_counts_as_blocked(monkeypatch):
    """Windows ships remote-to-local evaluation DISABLED and writes no value for
    it, so "absent" must not read as "fine"."""
    as_platform(monkeypatch, plat.WINDOWS)
    monkeypatch.setattr(
        doctor, "remote_symlinks_blocked", doctor.remote_symlinks_blocked
    )  # real one
    if sys.platform != "win32":
        pytest.skip("registry read is Windows-only")
    import winreg

    def boom(*_args, **_kwargs):
        raise OSError("no such value")

    monkeypatch.setattr(winreg, "QueryValueEx", boom)
    assert doctor.remote_symlinks_blocked() is True


def test_the_winget_symlink_check_runs_in_collect():
    import inspect

    assert "check_winget_symlinks(report)" in inspect.getsource(doctor.collect)


# ------------------------------------------------------------------ nerd font


def test_the_nerd_font_check_fails_while_the_old_machine_wide_font_is_installed(
    monkeypatch, tmp_path
):
    """The winget copy was 3.3.0 and DirectWrite prefers it over a newer per-user
    copy, so newer icons (eza's YAML icon, U+E8EB) render as boxes. The hint has
    to be the elevated uninstall itself."""
    as_platform(monkeypatch, plat.WINDOWS)
    (tmp_path / "Fonts").mkdir()
    (tmp_path / "Fonts" / "JetBrainsMonoNerdFont-Regular.ttf").write_bytes(b"")
    monkeypatch.setenv("WINDIR", str(tmp_path))
    report = Report()
    doctor.check_nerd_font(report)
    assert [r.check for r in report.results] == ["nerd-font"]
    assert report.issues == 1
    assert "winget uninstall --id DEVCOM.JetBrainsMonoNerdFont" in report.results[0].render()


def test_the_nerd_font_check_is_silent_without_the_old_font(monkeypatch, tmp_path):
    as_platform(monkeypatch, plat.WINDOWS)
    monkeypatch.setenv("WINDIR", str(tmp_path))
    report = Report()
    doctor.check_nerd_font(report)
    assert report.results == []


def test_the_nerd_font_check_runs_in_collect():
    import inspect

    assert "check_nerd_font(report)" in inspect.getsource(doctor.collect)


def test_the_windows_bootstrap_no_longer_installs_the_winget_nerd_font():
    """DEVCOM.JetBrainsMonoNerdFont was stuck at 3.3.0 and shadows the per-user
    font Install-TsNerdFont puts in place. Installing it again brings the boxes
    back."""
    root = Path(__file__).resolve().parents[1]
    boot = (root / "bootstrap" / "windows-bootstrap.ps1").read_text(encoding="utf-8")
    assert "'DEVCOM.JetBrainsMonoNerdFont'" not in boot
    assert "Install-TsNerdFont" in boot
    lib = (root / "bootstrap" / "_config.ps1").read_text(encoding="utf-8")
    assert "function Install-TsNerdFont" in lib
    assert "releases/latest/download/JetBrainsMono.zip" in lib


# ----------------------------------------------------- agentmemory: one server


def _split_brain(monkeypatch, tmp_path, hooks_url: str, mcp_url: str):
    """A HOME whose two agentmemory clients point where the test says."""
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"AGENTMEMORY_URL": hooks_url}}) if hooks_url else "{}",
        encoding="utf-8",
    )
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"agentmemory": {"env": {"AGENTMEMORY_URL": mcp_url}}}})
        if mcp_url
        else "{}",
        encoding="utf-8",
    )
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.setattr(store, "get", lambda k, d=None: "on")
    report = Report()
    doctor.check_agentmemory_one_server(report)
    return report


def test_capture_and_recall_pointing_at_different_servers_is_reported(monkeypatch, tmp_path):
    """Found on a real machine, and invisible by construction.

    The hooks posted to localhost:3111 -- this stack writes that, hardcoded --
    while the MCP entry pointed at a remote host over Tailscale. Nothing was
    listening locally, so automatic capture had been doing nothing: every vendor
    hook is `fetch(...).catch(() => {})` then `exit(0)`. Manual recall worked
    perfectly against the remote box, so "agentmemory is broken" and "agentmemory
    answers when I use it" were both true at once.
    """
    report = _split_brain(
        monkeypatch,
        tmp_path,
        "http://localhost:3111/_agent/claude",
        "http://100.94.21.96:3111",
    )
    assert statuses(report)["agentmemory-one-server"] == checks.FAIL
    assert "localhost:3111" in report.results[0].message
    assert "100.94.21.96:3111" in report.results[0].message


def test_the_two_clients_agreeing_is_ok_however_localhost_is_spelled(monkeypatch, tmp_path):
    """127.0.0.1 and localhost are the same server, and the hook URL carries a
    /_agent/<agent> tag the MCP one does not -- so the comparison is host:port,
    not the string."""
    report = _split_brain(
        monkeypatch,
        tmp_path,
        "http://localhost:3111/_agent/claude",
        "http://127.0.0.1:3111",
    )
    assert statuses(report)["agentmemory-one-server"] == checks.OK


def test_the_one_server_check_is_silent_when_there_is_nothing_to_compare(monkeypatch, tmp_path):
    """No MCP entry, or no hook env, is not a disagreement. And a machine with
    agentmemory off is not asked at all."""
    assert _split_brain(monkeypatch, tmp_path, "http://localhost:3111", "").results == []
    assert _split_brain(monkeypatch, tmp_path, "", "http://localhost:3111").results == []

    monkeypatch.setattr(store, "get", lambda k, d=None: "off")
    report = Report()
    doctor.check_agentmemory_one_server(report)
    assert report.results == []


def test_the_one_server_check_never_writes_claude_s_own_state(monkeypatch, tmp_path):
    """~/.claude.json is Claude Code's file. The point is to NOTICE a
    disagreement; a doctor that silently reconciled it would be the second writer
    this repo keeps getting bitten by."""
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"AGENTMEMORY_URL": "http://localhost:3111"}}), encoding="utf-8"
    )
    claude = home / ".claude.json"
    claude.write_text(
        json.dumps(
            {"mcpServers": {"agentmemory": {"env": {"AGENTMEMORY_URL": "http://far:3111"}}}}
        ),
        encoding="utf-8",
    )
    before = claude.read_bytes()
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.setattr(store, "get", lambda k, d=None: "on")
    doctor.check_agentmemory_one_server(Report())
    assert claude.read_bytes() == before


def test_the_one_server_check_runs_in_collect():
    import inspect

    assert "check_agentmemory_one_server(report)" in inspect.getsource(doctor.collect)
