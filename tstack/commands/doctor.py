"""`tstack doctor` - diagnose the install, and repair what can be repaired.

Replaces bootstrap/ts-doctor.sh + bootstrap/_doctor.sh (bash) and Invoke-TsDoctor
+ Test-TsInstall (pwsh). Those two had drifted a long way apart: the bash side ran
about twenty checks, the pwsh side about eight, and neither knew what the other
looked at. Every check below runs on every platform it makes sense on, which is
the first time that has been true.

Three deliberate differences from the shell it replaces, each a bug that the
characterization recording exposed:

1.  `ts_chezmoi_bin` returned $TERMINAL_STACK_CHEZMOI without checking it, so a
    pin at a path with no binary was reported as `ok  chezmoi: <path>`. It is now
    verified.
2.  The bash doctor resolved the clone through `chezmoi source-path` ALONE, so a
    machine with a working $TERMINAL_STACK_DIR pin and a broken chezmoi reported
    "no source dir" - while every other command in the stack honoured the pin.
    It now uses the same resolution as everything else.
3.  `--json`, so the checks are a read model rather than prose to scrape.

Repair keeps shelling out for the destructive parts (clone relocation, the
cleanup checklist). Those live in bootstrap/_cleanup.{sh,ps1}, which are shared
with the installers and are not doctor's twins to delete.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .. import (
    checks,
    confirm,
    docker_desktop,
    engine,
    headroom_token,
    herdr,
    hotkey,
    paths,
    proc,
    ssh,
    ssh_acl,
    stacks,
    store,
)
from .. import platform as plat
from ..checks import Report
from . import agents

HEADER = "==> terminal-stack doctor"
PASSED = "==> all checks passed."


def _run(argv: list[str], timeout: int = 15) -> subprocess.CompletedProcess | None:
    return proc.capture(argv, timeout=timeout)


# --------------------------------------------------------------------- checks


def check_chezmoi(report: Report) -> str | None:
    """The chezmoi binary. Absent is fatal on POSIX and normal on Windows.

    A Windows-standalone install has no chezmoi at all and is not broken; it
    reads and writes the config.json mirror instead.
    """
    binary = plat.find_chezmoi()
    if binary and Path(binary).exists():
        report.ok("chezmoi", f"chezmoi: {binary}")
        return binary

    if binary:
        # The pinned path does not exist. The shell version reported this as ok.
        report.fail(
            "chezmoi",
            f"TERMINAL_STACK_CHEZMOI points at '{binary}', which does not exist",
            "unset it, or install chezmoi",
        )
        return None
    if plat.kind() == plat.WINDOWS:
        report.note("chezmoi", "chezmoi not installed (normal for a Windows-only install)")
        return None
    report.fail(
        "chezmoi",
        "chezmoi binary not found (~/.local/bin/chezmoi or PATH)",
        "re-run the install one-liner",
    )
    return None


def check_clone(report: Report, chezmoi: str | None) -> Path | None:
    """Where the stack is installed from."""
    src: Path | None = None
    notes: list[str] = []
    try:
        src = paths.resolve_source_dir(warn=notes.append)
    except paths.CloneNotFound as exc:
        report.fail("clone", str(exc), "re-run the install one-liner")
        return None

    if not paths.is_stack_clone(src):
        report.fail("clone", f"'{src}' is a git repo but not a terminal-stack clone")
        return src

    report.ok("clone", f"clone: {src}")

    # chezmoi's own view, separately: the two can disagree, and that disagreement
    # is exactly what makes an apply deploy from somewhere unexpected.
    #
    # POSIX only. On Windows the apply path is scripts/sync-windows.ps1 and
    # chezmoi is not consulted at all -- it is often present merely because winget
    # installed it, pointing at whatever directory it defaulted to. Reporting that
    # as a failure is a false positive on every Windows box, and a doctor that
    # cries wolf is a doctor nobody reads.
    if chezmoi and plat.kind() != plat.WINDOWS:
        got = _run([chezmoi, "source-path"], timeout=60)
        recorded = got.stdout.strip() if got and got.returncode == 0 else ""
        if not recorded:
            report.fail(
                "chezmoi-sourcedir",
                "chezmoi has no source dir (chezmoi.toml missing sourceDir)",
                "repair: tstack doctor --repair",
            )
        elif Path(recorded).resolve() != src.resolve():
            report.fail(
                "chezmoi-sourcedir",
                f"chezmoi applies from '{recorded}' but the resolved clone is '{src}'",
                "repair: tstack doctor --repair",
            )
        else:
            report.ok("chezmoi-sourcedir", f"sourceDir: {recorded}")

    for note in notes:
        report.note("clone-resolution", note.strip())
    return src


def check_shell_integration(report: Report) -> None:
    """The deployed shell files actually carry our blocks."""
    if plat.kind() == plat.WINDOWS:
        profile = os.environ.get("TS_PROFILE_PATH")
        candidates = [Path(profile)] if profile else []
        home = Path.home()
        candidates += [
            home / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1",
            home / "OneDrive" / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1",
        ]
        found = next((p for p in candidates if p.is_file()), None)
        if not found:
            report.fail("pwsh-profile", "$PROFILE not found", "run scripts/sync-windows.ps1")
            return
        body = found.read_text(encoding="utf-8", errors="replace")
        if "terminal-stack-update-start" in body:
            report.ok("pwsh-profile", "$PROFILE has the terminal-stack block")
        else:
            report.fail(
                "pwsh-profile",
                "$PROFILE is missing the terminal-stack block",
                "re-run scripts/sync-windows.ps1",
            )
        return

    zshrc = Path.home() / ".zshrc"
    if not zshrc.is_file():
        report.fail(
            "zshrc", "~/.zshrc not found (chezmoi apply not run yet?)", "run: chezmoi apply"
        )
        return
    body = zshrc.read_text(encoding="utf-8", errors="replace")
    if "terminal-stack-zsh-start" in body:
        report.ok("zshrc", "~/.zshrc has the terminal-stack block")
    else:
        report.fail(
            "zshrc",
            "~/.zshrc is missing the terminal-stack block (stale or not applied)",
            "run: chezmoi apply",
        )
    if "doc-start" in body:
        report.ok("zshrc-doc", "~/.zshrc has the 'doc' command")
    else:
        report.fail(
            "zshrc-doc",
            "~/.zshrc has no 'doc' command (source predates the doc feature)",
            "run: tstack update",
        )
    check_bash_shims(report)


def check_bash_shims(report: Report) -> None:
    """On an Omarchy that chose bash, ~/.bashrc must carry the block and the
    shim file must be there for it to source. Silent everywhere else: no other
    target has a bash half, and reporting "ok" there would claim one.
    """
    if not plat.is_omarchy() or store.get("stackShell", "zsh") != "bash":
        return
    bashrc = Path.home() / ".bashrc"
    body = bashrc.read_text(encoding="utf-8", errors="replace") if bashrc.is_file() else ""
    if "terminal-stack-bash-start" not in body:
        report.fail(
            "bashrc",
            "stackShell is bash but ~/.bashrc has no terminal-stack block",
            "run: chezmoi apply",
        )
        return
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    if not (Path(xdg) / "terminal-stack" / "bashrc").is_file():
        report.fail(
            "bashrc",
            "~/.bashrc sources ~/.config/terminal-stack/bashrc, which is missing",
            "run: chezmoi apply",
        )
        return
    report.ok("bashrc", "~/.bashrc has the terminal-stack block (stack commands in bash)")


def check_tools_on_path(report: Report) -> None:
    wanted = ("starship",) if plat.kind() == plat.WINDOWS else ("zsh", "starship")
    for tool in wanted:
        if shutil.which(tool):
            report.ok(f"path-{tool}", f"{tool} on PATH")
        else:
            report.fail(
                f"path-{tool}", f"{tool} not on PATH", f"install it: tstack config apps {tool}"
            )


def winget_links() -> Path | None:
    """The winget shim directory, if this machine has one on PATH."""
    local = os.environ.get("LOCALAPPDATA")
    if plat.kind() != plat.WINDOWS or not local:
        return None
    links = Path(local) / "Microsoft" / "WinGet" / "Links"
    if not links.is_dir():
        return None
    entries = [e for e in os.environ.get("PATH", "").split(os.pathsep) if e]
    if not any(e.rstrip(r"\/").lower() == str(links).rstrip(r"\/").lower() for e in entries):
        return None
    return links


def remote_symlinks_blocked() -> bool:
    """Whether Windows would refuse to follow a local symlink for a remote logon.

    A MISSING value is the default, and the default is disabled -- so absent
    counts as blocked. Read from the registry rather than `fsutil behavior
    query`, which is the same answer for the cost of a process.
    """
    # sys.platform, not just plat.kind(): typeshed gates every winreg attribute
    # behind win32, so on a Linux CI host `winreg.OpenKey` does not exist as far
    # as mypy is concerned. This form narrows statically on every platform, where
    # a `type: ignore` would be flagged as unused on Windows by
    # warn_unused_ignores and fail the gate on the other side.
    if sys.platform != "win32" or plat.kind() != plat.WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem"
        ) as key:
            value, _ = winreg.QueryValueEx(key, "SymlinkRemoteToLocalEvaluation")
    except OSError:
        return True
    return value != 1


def check_winget_symlinks(report: Report) -> None:
    """Every winget shim is a symlink, which an ssh session cannot traverse.

    Only over ssh, because that is the only session where it is true: the same
    machine at the console follows those symlinks happily. Reported as a NOTE --
    it is machine policy rather than a broken install, and the repair needs an
    elevation this process does not have. `$PROFILE` prints the same guidance at
    login; this is the copy you can ask for.
    """
    if not os.environ.get("SSH_CONNECTION"):
        return
    links = winget_links()
    if links is None or not remote_symlinks_blocked():
        return
    try:
        shims = sum(1 for e in os.scandir(links) if e.is_symlink())
    except OSError:
        shims = 0
    report.note(
        "winget-symlinks",
        f"{shims} winget shim(s) in {links} cannot start in an ssh session "
        "(remote-to-local symlink evaluation is disabled)",
        "on the console, in an ELEVATED prompt: fsutil behavior set SymlinkEvaluation R2L:1",
    )


def legacy_nerd_font() -> Path | None:
    """The machine-wide JetBrainsMono Nerd Font the old winget package installed."""
    windir = os.environ.get("WINDIR")
    if not windir:
        return None
    path = Path(windir) / "Fonts" / "JetBrainsMonoNerdFont-Regular.ttf"
    return path if path.exists() else None


def check_nerd_font(report: Report) -> None:
    """The winget DEVCOM.JetBrainsMonoNerdFont copy shadows the current font.

    That package was stuck at 3.3.0, and DirectWrite resolves a family from
    C:\\Windows\\Fonts before a per-user copy of the same name, so while it is
    installed every icon newer than 3.3.0 renders as a box and WezTerm warns
    "No fonts contain glyphs". FAIL: the fix needs an elevation this process
    does not have, so the hint is the command itself.
    """
    if not plat.is_windows_side():
        return
    legacy = legacy_nerd_font()
    if legacy is None:
        return
    report.fail(
        "nerd-font",
        f"an old machine-wide JetBrainsMono Nerd Font ({legacy}) hides the current one; "
        "newer icons render as boxes",
        "in an ELEVATED prompt: winget uninstall --id DEVCOM.JetBrainsMonoNerdFont --exact, "
        "then re-run bootstrap/windows-bootstrap.ps1, which installs the current font per user",
    )


def check_config_stores(report: Report) -> None:
    """The two stores must agree, or one silently undoes the other.

    Outside every feature gate, deliberately: the failure is one store saying
    "off" while the other says "on", so gating on either blinds the check exactly
    when it matters. On 2026-08-21 the mirror said false, chezmoi [data] said
    true, the pwsh sync had deleted every TTS hook, and the doctor reported
    "tts daemon healthy".

    Windows only. A WSL install is self-contained: it no longer writes the mirror,
    so comparing its [data] against a store the Windows install owns reported a
    divergence on every key the two machines legitimately disagree about.
    """
    if plat.kind() != plat.WINDOWS:
        return
    mirror = store.mirror_path()
    if not mirror or not mirror.is_file():
        report.fail(
            "config-mirror",
            f"config.json missing ({mirror})",
            "run install.ps1 or tstack config",
        )
        return
    report.ok("config-mirror", f"config: {mirror}")

    if store.writes_to_mirror():
        # No configured chezmoi here: the mirror IS the store, and a chezmoi.toml
        # a stray winget binary may have left holds nothing that renders. Comparing
        # against it reported divergences nobody could act on.
        return
    found = store.divergences()
    for key, mine, theirs in found:
        report.fail(
            "config-divergence",
            f"config stores disagree on {key}: chezmoi [data]='{mine}' "
            f"but the Windows mirror='{theirs}'",
            "[data] wins for a WSL apply, the mirror for a pwsh sync; set it again from WSL",
        )
    if not found and store.chezmoi_data():
        report.ok("config-divergence", "config stores agree")


def check_memory_backend(report: Report) -> None:
    """One backend, and the derived key agreeing with it.

    Drift means something wrote agentmemoryEnabled directly, which is how a
    machine ends up half-configured for two memory systems that do the same job.
    """
    backend = store.get("memoryBackend", "agentmemory")
    derived = store.normalise(store.get("agentmemoryEnabled", "off"))
    expected = "true" if backend == "agentmemory" else "false"
    if derived == expected:
        report.ok("memory-backend", f"memory backend: {backend}")
    else:
        report.fail(
            "memory-backend",
            f"memoryBackend is '{backend}' but agentmemoryEnabled is '{derived}'",
            f"fix: tstack config memory {backend}",
        )


def check_prompt(report: Report) -> None:
    """A chosen Starship preset that is not the prompt you are actually running.

    `dot_config/starship.toml.tmpl` falls back to this stack's own prompt when
    starship is not on PATH -- deliberately, because a bootstrap can render that
    template before starship is installed and chezmoi's `output` on a missing
    binary aborts the entire apply. The cost of that safety is a state where the
    setting says one thing and the deployed file is another, with nothing
    anywhere reporting it. That is precisely this command's job.

    Silent on the default, which is not a fallback but the actual answer.
    """
    preset = store.get("starshipPreset", "terminal-stack")
    if preset == "terminal-stack":
        return

    starship = shutil.which("starship")
    if not starship:
        report.fail(
            "prompt-preset",
            f"prompt is set to '{preset}' but starship is not on PATH, "
            "so the deployed prompt is this stack's own",
            "install starship, then: chezmoi apply",
        )
        return

    known = _starship_presets(starship)
    if known and preset not in known:
        report.fail(
            "prompt-preset",
            f"no starship preset named '{preset}'; it renders an EMPTY config",
            "fix: tstack config prompt list",
        )
        return
    report.ok("prompt-preset", f"prompt: {preset}")


def check_leader_hotkey(report: Report) -> None:
    """The WezTerm leader is held by another program's global hotkey (Windows).

    A FAILURE, not a note: the leader is the prefix for every pane, tab and
    workspace binding, and a held chord means none of them work -- silently,
    with a config that loads and lists the leader correctly. Silent when the
    answer cannot be known (not Windows, or a chord with no key code): "cannot
    tell" must never print as "ok".
    """
    chord = store.get("leaderChord", "ctrl-backslash") or "ctrl-backslash"
    held = hotkey.held_elsewhere(chord)
    if held is None:
        return
    if held:
        report.fail(
            "leader-hotkey",
            f"WezTerm leader {hotkey.label(chord)} is taken by another program's global hotkey, "
            "so WezTerm never sees it and no leader binding works",
            hotkey.one_line_fix(),
        )
        return
    report.ok("leader-hotkey", f"WezTerm leader {hotkey.label(chord)}: no other program holds it")


def check_herdr(report: Report) -> None:
    """Two things that can be wrong about herdr, only one of which is a failure.

    A FAILURE: `herdrConfig` says on, but the deployed config carries none of our
    line. That is drift between the setting and the machine, which is this
    command's whole reason to exist -- and here it also means an apply on a
    second machine would produce a different file from this one.

    A WARNING: herdr's prefix equals the saved tmux prefix or WezTerm leader.
    herdr keeps its own `ctrl+b` default and the stack stores no prefix key for
    it (docs/decisions.md), which makes this collision reachable rather than
    impossible -- herdr sits beside tmux rather than replacing it. It only bites
    once one is nested inside the other, so it is reported, never enforced, and
    never rewritten: which of the two chords to move is the user's call.

    Silent when herdr is not installed. An uninstalled optional tool is not a
    problem with the install.
    """
    if herdr.binary() is None:
        return

    if herdr.setting() == "on" and herdr.is_ours(herdr.target().config) is not True:
        report.fail(
            "herdr-config",
            "herdrConfig is on, but herdr's config does not carry the stack's key",
            "fix: tstack herdr on",
        )
    elif herdr.setting() == "on":
        report.ok("herdr-config", "herdr config: managed")

    for key, chord in herdr.collisions():
        report.note(
            "herdr-prefix",
            f"herdr's prefix ({herdr.configured_prefix()}) is also {key} ({chord}); "
            f"nested, the inner one never sees it",
            f"change {key} with `tstack config`, or [keys] prefix in {herdr.target().config}",
        )


def _starship_presets(starship: str) -> list[str]:
    got = _run([starship, "preset", "--list"], timeout=10)
    if got is None or got.returncode != 0:
        return []
    return [line.strip() for line in got.stdout.splitlines() if line.strip()]


def check_tts(report: Report) -> None:
    """Only when the feature is on. An enabled-but-dead daemon is a failure: the
    hooks degrade silently to direct playback and the user chose otherwise."""
    if store.normalise(store.get("ccTtsEnabled", "false")) != "true":
        return

    engine = store.get("ccTtsEngine", "kokoro")
    if engine == "kokoro":
        kokoro = (store.get("ccTtsKokoroUrl", "") or "http://127.0.0.1:8880").rstrip("/")
        alive = _probe_http(f"{kokoro}/health") or _probe_http(f"{kokoro}/")
        if alive:
            report.ok("tts-engine", "kokoro TTS engine reachable")
        else:
            report.fail(
                "tts-engine",
                "kokoro is the chosen TTS engine and it is not reachable - "
                "voice notifications are silently off",
                "start it: tstack services up kokoro",
            )

    if store.normalise(store.get("ccTtsDaemon", "off")) == "true":
        port = _tts_port()
        if _daemon_reachable(port):
            report.ok("tts-daemon", "tts daemon healthy")
        else:
            report.fail(
                "tts-daemon",
                "tts daemon is enabled but not reachable - hooks fall back to direct playback",
                "start: tstack config tts daemon on",
            )

    _check_claude_tts_hooks(report)

    # The untracked local override beats the rendered config, so `cctts on` can
    # report success while every hook stays silent. On a combined host the file
    # that counts is the WINDOWS one -- the EXE merges that, not the WSL copy.
    local = _tts_local_json()
    if local and local.is_file():
        try:
            body = json.loads(local.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            body = {}
        if body.get("enabled") is False:
            report.fail(
                "tts-local-override",
                f"{local} forces enabled=false, which overrides the saved setting",
                "remove that key (ccmute is the way to go quiet)",
            )


def _daemon_hosts(port: int) -> list[str]:
    """The addresses the TTS daemon might answer on, in order.

    On WSL the daemon is a WINDOWS process, and WSL2's 127.0.0.1 is the VM's
    loopback, not Windows'. With mirrored networking loopback works; under NAT it
    does not, and the daemon is reachable only via the default gateway or the
    resolv.conf nameserver. Probing 127.0.0.1 alone reported "daemon not
    reachable" on a machine whose daemon was healthy -- the shell hooks carry this
    same ladder in cc_tts_daemon_host, and the first version of this port did not.
    """
    hosts = ["127.0.0.1"]
    if plat.kind() != plat.WSL:
        return hosts
    gateway = _run(["ip", "route", "show", "default"], timeout=5)
    if gateway and gateway.returncode == 0:
        parts = gateway.stdout.split()
        if len(parts) >= 3:
            hosts.append(parts[2])
    try:
        for line in Path("/etc/resolv.conf").read_text(encoding="utf-8").splitlines():
            if line.startswith("nameserver"):
                addr = line.split()[1]
                if addr not in hosts:
                    hosts.append(addr)
                break
    except (OSError, IndexError):
        pass
    return hosts


def _daemon_token() -> str:
    """The dashboard token, needed for any non-loopback probe."""
    for candidate in (
        Path.home() / ".claude" / "tts" / "state" / "secrets.json",
        Path.home() / ".claude" / "tts" / "local.json",
    ):
        try:
            body = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key in ("token", "dashboardToken"):
            if isinstance(body, dict) and body.get(key):
                return str(body[key])
    return ""


def _daemon_reachable(port: int) -> bool:
    token = ""
    for host in _daemon_hosts(port):
        if host != "127.0.0.1" and not token:
            token = _daemon_token()
        headers = {"X-TS-Token": token} if (host != "127.0.0.1" and token) else {}
        if _probe_http(f"http://{host}:{port}/healthz", headers=headers):
            return True
    return False


def _check_claude_tts_hooks(report: Report) -> None:
    """A hook that does not exist cannot be degraded, slow, or muted - it is
    simply absent, and every other TTS check still looks healthy. That is the
    one-line version of the outage that removed all five of them.

    Windows only. These hooks live in the Windows profile and are installed by
    the Windows sync; a WSL install no longer writes them, so checking them from
    WSL reported on a file another install owns.
    """
    if plat.kind() != plat.WINDOWS:
        return
    settings = Path.home() / ".claude" / "settings.json"
    if not settings.is_file():
        return
    body = settings.read_text(encoding="utf-8", errors="replace")
    if "terminal-stack-tts.exe hook" in body:
        report.ok("tts-hooks", "Claude TTS hooks installed")
    else:
        report.fail(
            "tts-hooks",
            f"TTS is enabled but {settings} has no terminal-stack-tts hooks - "
            "nothing will ever call the daemon",
            "repair: tstack config tts on, then 'tstack update' in PowerShell",
        )


def agentmemory_plugin_caches() -> list[Path]:
    """Where each vendor keeps the agentmemory plugin, for the host whose config
    counts (the Windows profile when this is WSL)."""
    root = agents.user_root()
    codex = os.environ.get("CODEX_HOME")
    codex_root = Path(codex) if codex else root / ".codex"
    return [
        root / ".claude" / "plugins" / "cache" / "agentmemory" / "agentmemory",
        codex_root / "plugins" / "cache" / "agentmemory" / "agentmemory",
    ]


def check_agentmemory_wiring(report: Report, src: Path | None) -> None:
    """Vendor plugin caches hold the hook scripts, so a plugin upgrade reverts
    every edit and retrieval silently stops. Nothing else reports it.

    "Nothing is wired" and "the wiring is intact" are different answers, and
    `--check` cannot tell them apart: every host gates on its plugin cache and
    returns 0 when there is none, so a machine with no agentmemory plugin at all
    reported `ok wiring intact` while capturing nothing. Ask the same question
    --check asks -- does a plugin cache exist -- before believing it.
    """
    if src is None:
        return
    if store.normalise(store.get("agentmemoryEnabled", "off")) != "true":
        return
    if not any(cache.is_dir() for cache in agentmemory_plugin_caches()):
        report.fail(
            "agentmemory-wiring",
            "agentmemory is enabled but its plugin is not installed for any agent "
            "- nothing captures",
            "install it: tstack agents agentmemory repair",
        )
        return
    script = src / "bootstrap" / "ts-agentmemory.sh"
    if plat.kind() == plat.WINDOWS:
        script = src / "bootstrap" / "ts-agentmemory.ps1"
        pwsh = plat.find_pwsh()
        if not pwsh or not script.is_file():
            return
        got = _run(
            [
                pwsh,
                "-NoLogo",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Check",
            ],
            timeout=120,
        )
    else:
        if not script.is_file():
            return
        got = _run(["bash", str(script), "--check"], timeout=120)
    if got is None:
        return
    if got.returncode == 0:
        report.ok("agentmemory-wiring", "agentmemory hook wiring intact")
    else:
        report.fail(
            "agentmemory-wiring",
            "agentmemory hook wiring is incomplete (a plugin upgrade reverts it)",
            "repair: tstack config agents agentmemory repair",
        )


def _agentmemory_container(kind_hint: str = "") -> str:
    """The running agentmemory server container, or "".

    Never the console: it shares the name prefix and holds no secret. Bounded,
    because a wedged Docker must not hang the report -- Python's own timeout is
    the portable watchdog the shell had to hand-write, macOS having no timeout(1).
    """
    got = _run(
        ["docker", "ps", "--filter", "name=agentmemory", "--format", "{{.Names}}"], timeout=5
    )
    if not got or got.returncode != 0:
        return ""
    for name in got.stdout.splitlines():
        name = name.strip()
        if name and "console" not in name:
            return name
    return ""


def _agentmemory_recovered_secret(src: Path | None) -> str:
    """The value a hook would recover to on THIS host, or "".

    Windows-side: a freshly spawned cmd.exe reads the current user environment,
    which is what the hook's recovery re-reads -- not this process's possibly stale
    copy. That read is gated on the Windows side existing, because cmd.exe exits
    127 on every host that is not Windows.

    Unix: there is no HKCU\\Environment, so the 0600 cache IS what a hook recovers
    to. A group- or world-readable cache is refused, matching what the hook would
    have trusted.
    """
    if plat.is_windows_side():
        got = _run(["cmd.exe", "/c", "echo %AGENTMEMORY_SECRET%"], timeout=5)
        value = (got.stdout.strip() if got and got.returncode == 0 else "").strip()
        return "" if "%AGENTMEMORY_SECRET%" in value else value
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    for name in ("terminal-stack", "docker-local"):
        cache = Path(base) / name / "agentmemory.secret"
        if not cache.is_file():
            continue
        try:
            if (cache.stat().st_mode & 0o777) != 0o600:
                continue
            value = cache.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if value:
            return value
    return ""


def _claude_mcp_agentmemory_url() -> str:
    """AGENTMEMORY_URL from Claude Code's own user-scope MCP entry, or "".

    ~/.claude.json is Claude Code's state file, not ours. It is READ here and
    never written by this check: the whole point is to notice a disagreement, and
    a doctor that silently reconciled it would be the second writer this repo
    keeps getting bitten by.
    """
    path = Path.home() / ".claude.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    server = (data.get("mcpServers") or {}).get("agentmemory") or {}
    return str((server.get("env") or {}).get("AGENTMEMORY_URL") or "")


def _url_host(url: str) -> str:
    """host:port, so localhost:3111 and 127.0.0.1:3111/_agent/claude compare."""
    rest = url.split("://", 1)[-1].split("/", 1)[0]
    host, _, port = rest.partition(":")
    if host in ("localhost", "127.0.0.1", "::1", "[::1]"):
        host = "localhost"
    return f"{host}:{port}" if port else host


def check_agentmemory_one_server(report: Report) -> None:
    """The hooks and the MCP tools must be talking to the SAME server.

    Found on a real machine: the hooks posted to localhost:3111 (this stack
    writes that, hardcoded) while the MCP entry pointed at a remote host over
    Tailscale. Nothing was listening locally, so automatic capture had been doing
    nothing for an unknown length of time -- every vendor hook is
    `fetch(...).catch(() => {})` then `exit(0)`, so it fails silently by
    construction -- while manual recall worked perfectly against the remote box.
    "agentmemory is broken" and "agentmemory answers when I use it" were both
    true, which is why nobody could pin it down.

    Two stores split across two hosts is the same failure `memoryBackend` exists
    to make unrepresentable between two products, so it gets the same treatment:
    reported, never silently reconciled.
    """
    if store.normalise(store.get("agentmemoryEnabled", "off")) != "true":
        return
    mcp = _claude_mcp_agentmemory_url()
    if not mcp:
        return
    settings = Path.home() / ".claude" / "settings.json"
    try:
        hooks = str(
            (json.loads(settings.read_text(encoding="utf-8")).get("env") or {}).get(
                "AGENTMEMORY_URL"
            )
            or ""
        )
    except (OSError, ValueError):
        return
    if not hooks:
        return
    if _url_host(hooks) == _url_host(mcp):
        report.ok("agentmemory-one-server", f"capture and recall agree ({_url_host(mcp)})")
        return
    report.fail(
        "agentmemory-one-server",
        f"capture posts to {_url_host(hooks)} but the MCP tools read {_url_host(mcp)} "
        "- two stores, and only one of them is being written",
        "point the agentmemory entry in ~/.claude.json at the one you want to keep",
    )


def check_agentmemory_secret(report: Report, src: Path | None) -> None:
    """A stale secret 401s every request, and both capture and retrieval swallow
    it -- so a whole session's observations vanish with nothing in any log.

    Compares the container's copy against the one this host's hooks would recover
    to. Skips quietly when Docker is unreachable: the container is not this repo's
    concern. NEITHER VALUE IS EVER PRINTED.
    """
    if src is None:
        return
    if store.normalise(store.get("agentmemoryEnabled", "off")) != "true":
        return
    # The engine probe, not `which("docker")`: Docker Desktop's WSL stub is on
    # PATH and exits 1 for everything, and a WSL box on the interop path has no
    # Linux `docker` at all -- so this check never fired where it mattered.
    kind = engine.docker_kind(timeout=5)
    if not engine.is_up(kind, timeout=5):
        return
    container = _agentmemory_container()
    if not container:
        return
    got = _run([engine.binary_for(kind), "exec", container, "cat", "/data/.hmac"], timeout=5)
    in_container = (got.stdout.strip() if got and got.returncode == 0 else "").strip()
    recovered = _agentmemory_recovered_secret(src)
    if not in_container or not recovered:
        return
    if in_container != recovered:
        report.fail(
            "agentmemory-secret",
            "agentmemory secret mismatch: the container's differs from the one your "
            "hooks would recover - every request 401s and is swallowed",
            "refresh it with the plugin's setup",
        )


def _tts_port() -> int:
    cfg = Path.home() / ".claude" / "tts" / "config.json"
    try:
        return int(json.loads(cfg.read_text(encoding="utf-8"))["daemon"]["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return 8890


def _tts_local_json() -> Path | None:
    """The TTS daemon's local.json on the side that runs the daemon."""
    if plat.kind() == plat.WSL:
        home = plat.windows_home()
        return home / ".claude" / "tts" / "local.json" if home else None
    return Path.home() / ".claude" / "tts" / "local.json"


def _probe_http(url: str, timeout: float = 2.0, headers: dict[str, str] | None = None) -> bool:
    """Answering is the test, never a 2xx. One implementation: wizard.probes."""
    from ..wizard import probes

    return probes.answers(url, timeout, headers)


def check_smb(report: Report) -> None:
    """Gated on actually using it: three lines, not the full `tstack smb doctor`."""
    if plat.kind() == plat.WINDOWS:
        return
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    conf = cfg_home / "terminal-stack" / "shares.local.conf"
    state = state_home / "terminal-stack" / "smb"
    records = sorted(state.glob("*.mnt")) if state.is_dir() else []
    if not conf.is_file() and not records:
        return

    rclone = shutil.which("rclone")
    if not rclone:
        report.fail(
            "smb-rclone",
            "tstack smb: shares are configured but rclone is missing",
            "repair: tstack config apps rclone",
        )
    else:
        report.ok("smb-rclone", "tstack smb: rclone present")
        if plat.kind() == plat.MACOS:
            real = str(Path(rclone).resolve())
            if "/Cellar/" in real or real.startswith(("/opt/homebrew/", "/usr/local/Homebrew/")):
                report.fail(
                    "smb-rclone-build",
                    "tstack smb: this rclone is the Homebrew build, which cannot mount on "
                    "macOS (browsing is unaffected)",
                    "install the official binary from https://rclone.org/downloads/",
                )

    # Never stat, ls or glob the MOUNTPOINT: a dead FUSE mount blocks forever and
    # takes this process with it. Only the record file and the pid are consulted.
    stale = 0
    for record in records:
        pid = None
        for line in record.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "pid":
                pid = parts[1]
        if pid is None or not pid.isdigit():
            stale += 1
            continue
        try:
            os.kill(int(pid), 0)
        except (OSError, ProcessLookupError):
            stale += 1
    if stale:
        report.fail(
            "smb-stale-mounts",
            f"tstack smb: {stale} stale mount record(s)",
            "repair: tstack smb umount --all --force",
        )


def check_clone_location(report: Report, src: Path | None) -> None:
    """Advisory, never a failure: a working install at a legacy path still works."""
    if src is None:
        return
    canon = paths.canonical_clone_dir()
    if not canon:
        return
    try:
        same = src.resolve() == canon.resolve()
    except OSError:
        same = str(src) == str(canon)
    if same:
        return
    if paths.is_dev_clone(src):
        report.note(
            "clone-location",
            "clone is a dev checkout (workspace tier path) - deliberate pin, left alone",
        )
    elif paths.is_windows_side_clone(src):
        # Shared with the Windows install from before the split. Moving it would
        # orphan that install; the fix is a clone of WSL's own.
        report.note(
            "clone-location",
            "WSL still shares the Windows install's clone; re-run the WSL install "
            f"one-liner to give WSL its own at {canon} (it clones fresh and repoints chezmoi)",
        )
    else:
        report.note(
            "clone-location",
            f"clone is at a legacy location; 'tstack doctor --repair' can move it to {canon}",
        )


HEADROOM_TOKEN_KEY = "HEADROOM_PROXY_TOKEN"


def _headroom_live_token() -> str:
    """The token the running Headroom proxy holds, or "" (no engine, not running)."""
    kind = engine.docker_kind(timeout=5)
    if not engine.is_up(kind, timeout=5):
        return ""
    return stacks.running_env(kind, "ts-headroom", HEADROOM_TOKEN_KEY)


def _headroom_env(clone: Path) -> Path:
    return clone / "services" / "stacks" / "headroom" / ".env"


def _headroom_stale(live: str) -> tuple[bool, list[Path]]:
    """(machine token stale, clones whose .env holds a different token)."""
    machine_stale = headroom_token.read() != live
    clones = []
    for clone in paths.clones():
        if paths.is_windows_side_clone(clone.path):
            continue  # a WSL install writes nothing under /mnt/c; Windows repairs its own
        env = _headroom_env(clone.path)
        value = stacks.env_value(env, HEADROOM_TOKEN_KEY) if env.is_file() else ""
        if value and value != live:
            clones.append(clone.path)
    return machine_stale, clones


def check_headroom_token(report: Report) -> None:
    """One proxy per machine, so one token per machine.

    Each clone used to carry its own, and only the one that started the proxy
    matched it: every agent launched from any other clone's shell printed
    "Headroom is enabled but unavailable" and went direct, silently. Fingerprints
    only; a token is never printed.
    """
    if store.normalise(store.get("headroomEnabled", "off")) != "true":
        return
    live = _headroom_live_token()
    if not live:
        return
    machine_stale, clones = _headroom_stale(live)
    if not machine_stale and not clones:
        report.ok(
            "headroom-token", f"one token, the running proxy's ({stacks.secret_fingerprint(live)})"
        )
        return
    parts = []
    if machine_stale:
        parts.append("the machine token file")
    parts += [str(c) for c in clones]
    report.fail(
        "headroom-token",
        "the running proxy rejects the token in "
        + ", ".join(parts)
        + " - agents launched there go direct",
        "tstack doctor --repair",
    )


def repair_headroom_token() -> int:
    """Align the machine file and every clone's .env with the running proxy."""
    if store.normalise(store.get("headroomEnabled", "off")) != "true":
        return 0
    live = _headroom_live_token()
    if not live:
        return 0
    machine_stale, clones = _headroom_stale(live)
    rc = 0
    if machine_stale:
        if headroom_token.write(live):
            print(f"  headroom token: {headroom_token.path()} <- running proxy")
        else:
            print("  !! could not write the machine headroom token", file=sys.stderr)
            rc = 1
    for clone in clones:
        env = _headroom_env(clone)
        if stacks.replace_in_file(
            env, f"^{HEADROOM_TOKEN_KEY}=.*$", f"{HEADROOM_TOKEN_KEY}={live}"
        ):
            print(f"  headroom token: {env} <- running proxy")
        else:
            print(f"  !! could not update {env}", file=sys.stderr)
            rc = 1
    return rc


def check_wsl_docker_shim(report: Report, src: Path | None) -> None:
    """WSL + Docker Desktop with this distro's integration OFF + an ext4 clone.

    The canonical WSL clone moved to the Linux filesystem, which is right for
    every other reason but leaves one sharp edge: on the docker "wsl-shim" path
    the engine is a WINDOWS process, and it cannot bind-mount a path that reaches
    it as \\wsl.localhost. Nothing fails at apply time -- it surfaces much later,
    inside a container, as tar saying "Cannot open: No such file or directory",
    which reads as a corrupt archive rather than a broken mount.

    A note, not a failure: the stack itself is fine, and this only bites the
    services stack. The fix is one checkbox, and it is the same one that gives
    WSL a native Linux docker.
    """
    if plat.kind() != plat.WSL or src is None:
        return
    if engine.docker_kind() != engine.WSL_SHIM:
        return
    reason = engine.require_windows_visible(src)
    if not reason:
        return
    report.note(
        "wsl-docker-shim",
        "the clone is on the Linux filesystem and Docker here is the Windows engine, "
        "which cannot bind-mount it",
        "fix: Docker Desktop -> Settings -> Resources -> WSL Integration, enable this distro",
    )


def check_docker_integration(report: Report) -> None:
    """Docker Desktop's WSL integration lost its backend socket (a stale WSL VM).

    The one Docker fault every other probe misses: on Windows `docker` works and
    containers run, while inside WSL docker is gone and Docker Desktop shows a
    dialog whose Restart button fails the same way every time. Only asked of a
    distro that is already running, so doctor never boots one; a machine without
    Docker Desktop, or with every integrated distro stopped, reports nothing.
    """
    status, distros = docker_desktop.integration_status()
    if status == docker_desktop.STALE:
        report.fail(
            "docker-integration",
            f"{docker_desktop.STALE_ADVICE} ({', '.join(distros)})",
            docker_desktop.STALE_FIX,
        )
    elif status == docker_desktop.HEALTHY:
        report.ok("docker-integration", f"Docker Desktop reaches {', '.join(distros)}")


def check_clone_branch(report: Report, src: Path | None) -> None:
    """A runtime clone must track the release branch, and must track something.

    A clone left on a feature branch that is later merged and deleted upstream
    cannot pull at all -- the installer dies on git's "no such ref was fetched",
    and `tstack update` used to read the same state as "already up to date" and
    apply anyway. Nothing reconciled it, because nothing looked.

    Dev clones are exempt and not merely quiet: a checkout at a workspace tier
    path is where branches are SUPPOSED to be, and nagging there would train the
    reader to ignore this check. Same reasoning as check_clone_location's
    dev-clone arm.
    """
    if src is None or paths.is_dev_clone(src):
        return
    version = paths.clone_version(src)
    branch = str(version.get("branch") or "")
    upstream = str(version.get("upstream") or "")
    if not branch:
        # git answered nothing at all, so this is not a working repo. check_clone
        # owns that; a second failure for one cause reads as two problems.
        return
    if not upstream:
        where = "a detached HEAD" if branch == "HEAD" else f"'{branch}'"
        report.fail(
            "clone-branch",
            f"clone is on {where} with no upstream on the remote - it can never update",
            "repair: tstack doctor --repair",
        )
    elif branch != paths.RELEASE_BRANCH:
        report.note(
            "clone-branch",
            f"clone is on '{branch}', not {paths.RELEASE_BRANCH} (tracking {upstream})",
            f"'tstack doctor --repair' can return it to {paths.RELEASE_BRANCH}",
        )
    else:
        report.ok("clone-branch", f"clone tracks {upstream}")


def check_other_clones(report: Report, src: Path | None) -> None:
    others = [
        c.path
        for c in paths.clones()
        if (src is None or c.path.resolve() != src.resolve())
        # The Windows side's own clone is not "other": it is the other side's.
        and not paths.is_windows_side_clone(c.path)
    ]
    if others:
        listed = ", ".join(str(p) for p in others)
        report.note(
            "other-clones",
            f"other terminal-stack clones present: {listed}",
            "'tstack doctor --repair' can clean them up",
        )


def check_git_hooks(report: Report, src: Path | None) -> None:
    """Only meaningful in a dev clone, where commits happen.

    Until 2026-08-25 nothing set core.hooksPath, so the repo's only automated
    gate had never run anywhere.

    The clone to look at is the one the developer is STANDING IN. Keying off
    `src` alone meant this check returned early on every machine and never once
    fired: `resolve_source_dir()` deliberately refuses to return a dev clone, so
    `is_dev_clone(src)` is false by construction wherever a runtime clone exists.
    A dead check is worse than an absent one, because it reads as coverage -- and
    the unit tests could not see it, since they pass a dev clone in directly and
    so exercise the body without the reachability.
    """
    target = src if src is not None and paths.is_dev_clone(src) else paths.dev_clone_at()
    if target is None:
        return
    if not (target / ".githooks").is_dir():
        return
    src = target
    got = _run(["git", "-C", str(src), "config", "--local", "--get", "core.hooksPath"])
    value = got.stdout.strip() if got and got.returncode == 0 else ""
    if value == ".githooks":
        report.ok("git-hooks", "dev clone: pre-commit and pre-push gates active")
    else:
        report.fail(
            "git-hooks",
            "dev clone: core.hooksPath is not set, so no commit gate runs",
            f"fix: git -C {src} config --local core.hooksPath .githooks",
        )


def check_git_ssh_command(report: Report) -> None:
    r"""Which ssh binary git runs on Windows.

    Unset, git uses Git for Windows' BUNDLED MSYS ssh, which cannot speak
    \\.\pipe\openssh-ssh-agent -- so every git command over ssh asks for the key
    passphrase while `ssh-add -l` in the same pane lists the keys. Measured in
    one pane, one environment: System32's ssh authenticated to GitHub and the
    bundled one returned `Permission denied (publickey)`.

    Windows-side only. The value ships in the Windows gitconfig mirror, so a
    failure here means the sync has not run yet or something overrode it later
    in ~/.gitconfig -- both worth naming, because the symptom (a passphrase
    prompt) looks like an agent problem and is not.

    Windows only, not "Windows side". On WSL this measured WSL's OWN git, which
    should use the Linux ssh and never a C:/ path -- so it failed on every WSL
    host for a setting that would be wrong there if it were set.
    """
    if plat.kind() != plat.WINDOWS:
        return
    got = _run(["git", "config", "--get", "core.sshCommand"])
    value = got.stdout.strip() if got and got.returncode == 0 else ""
    if not value:
        report.fail(
            "git-ssh-command",
            "git will use Git for Windows' bundled ssh, which cannot reach the agent",
            "fix: tstack apply (the Windows gitconfig sets core.sshCommand)",
        )
        return
    exe = Path(value.strip('"'))
    if not exe.is_file():
        report.fail(
            "git-ssh-command",
            f"core.sshCommand points at a missing binary: {value}",
            "fix: install the Windows OpenSSH client, or clear core.sshCommand",
        )
        return
    if exe.name.lower() != "ssh.exe" or "system32" not in str(exe).lower():
        report.note(
            "git-ssh-command",
            f"core.sshCommand is not Windows OpenSSH: {value}",
            "the agent pipe needs C:/Windows/System32/OpenSSH/ssh.exe",
        )
        return
    report.ok("git-ssh-command", "git uses Windows OpenSSH, so the agent works")


def check_ssh_key_acl(report: Report) -> None:
    """Private keys in ~/.ssh that someone else can open, so Windows OpenSSH skips them.

    The failure is silent from the user's side: ssh prints "bad permissions",
    skips the key, and the server answers `Permission denied (publickey)`. Seen
    first with the Codex sandbox's profile-wide ACE. Rationale in tstack/ssh_acl.py.
    """
    if plat.kind() != plat.WINDOWS:
        return
    found = ssh_acl.exposed(ssh.ssh_dir())
    if found:
        report.fail("ssh-key-acl", ssh_acl.summary(found), "repair: tstack doctor --repair")
        return
    report.ok("ssh-key-acl", "~/.ssh is private to you, so ssh will use its keys")


def collect() -> Report:
    report = Report()
    chezmoi = check_chezmoi(report)
    src = check_clone(report, chezmoi)
    check_shell_integration(report)
    check_tools_on_path(report)
    check_winget_symlinks(report)
    check_nerd_font(report)
    check_config_stores(report)
    check_memory_backend(report)
    check_prompt(report)
    check_leader_hotkey(report)
    check_herdr(report)
    check_tts(report)
    check_agentmemory_wiring(report, src)
    check_agentmemory_one_server(report)
    check_agentmemory_secret(report, src)
    check_headroom_token(report)
    check_smb(report)
    check_clone_location(report, src)
    check_clone_branch(report, src)
    check_other_clones(report, src)
    check_git_hooks(report, src)
    check_git_ssh_command(report)
    check_ssh_key_acl(report)
    check_wsl_docker_shim(report, src)
    check_docker_integration(report)
    return report


# ---------------------------------------------------------------------- entry


def render(report: Report, quiet: bool) -> list[str]:
    lines: list[str] = []
    if not quiet:
        lines.append(HEADER)
    for result in report.results:
        if result.status == checks.OK and quiet:
            continue
        lines.append(result.render())
    if report.issues == 0:
        if not quiet:
            lines.append(PASSED)
    else:
        lines.append(f"!! {report.issues} issue(s) found - run 'tstack doctor --repair' to fix.")
    return lines


def repair(src: Path | None) -> int:
    """Fix what is fixable, confirming each step, and say how it went.

    Clone relocation and the cleanup checklist live in bootstrap/_cleanup.{sh,ps1},
    which the installers also use; they are RUN here, attached to the terminal so
    their prompts work, rather than reimplemented. This used to print the path
    of the checklist with "follow the prompts" and return 0 without running it,
    so every hint that said "repair: tstack doctor --repair" led nowhere.
    """
    if src is None:
        print(
            "tstack doctor --repair: no clone to repair. Re-run the install one-liner.",
            file=sys.stderr,
        )
        return 1
    print("==> tstack doctor --repair")
    rc = 0
    rc |= repair_clone_branch(src)
    rc |= repair_headroom_token()
    rc |= repair_ssh_key_acl()
    rc |= repair_clone_location(src)
    cleanup = src / "bootstrap" / ("_cleanup.ps1" if plat.kind() == plat.WINDOWS else "_cleanup.sh")
    if not cleanup.is_file():
        print(f"  !! {cleanup} not found; cannot run the cleanup checklist.", file=sys.stderr)
        return 1
    print("  cleanup checklist (old clones and leftover files; nothing is removed unconfirmed):")
    rc |= _run_attached(_cleanup_argv(cleanup, "menu", src))
    return 1 if rc else 0


def _cleanup_argv(cleanup: Path, what: str, src: Path, dest: Path | None = None) -> list[str]:
    if plat.kind() == plat.WINDOWS:
        pwsh = plat.find_pwsh() or "pwsh"
        call = (
            f"Invoke-TsCleanupMenu '{src}'"
            if what == "menu"
            else f"if (-not (Move-TsClone -Source '{src}' -Dest '{dest}')) {{ exit 1 }}"
        )
        return [
            pwsh,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            f". '{cleanup}'; {call}",
        ]
    call = f'ts_cleanup_menu "{src}"' if what == "menu" else f'ts_relocate_clone "{src}" "{dest}"'
    return ["bash", "-c", f'. "{cleanup}"; {call}']


def _run_attached(argv: list[str]) -> int:
    """Inherit the terminal: these scripts ask questions on /dev/tty. Deliberately
    not proc.capture (no new session, no captured output)."""
    try:
        return subprocess.run(argv, check=False).returncode
    except OSError as exc:
        print(f"  !! could not run {argv[0]}: {exc}", file=sys.stderr)
        return 1


def repair_clone_location(src: Path) -> int:
    """Offer to move a legacy-path runtime clone to the canonical location.

    Never for a dev clone (a deliberate pin), and never for the clone WSL shares
    with the Windows install: moving that one onto ext4 orphans the Windows
    side. There the right fix is a fresh WSL clone, which the installer does.
    """
    canon = paths.canonical_clone_dir()
    if not canon or paths.is_dev_clone(src):
        return 0
    try:
        if src.resolve() == canon.resolve():
            return 0
    except OSError:
        if str(src) == str(canon):
            return 0
    if paths.is_windows_side_clone(src):
        print(
            "  clone location: WSL shares the Windows install's clone. Not moving it -\n"
            "  re-run the WSL install one-liner; it clones fresh and repoints chezmoi."
        )
        return 0
    if canon.exists():
        print(
            f"  clone location: {canon} already exists; the cleanup checklist below offers the extra one."
        )
        return 0
    if not confirm.confirm(f"  move the runtime clone {src} -> {canon}", tool="tstack doctor"):
        return 0
    cleanup = src / "bootstrap" / ("_cleanup.ps1" if plat.kind() == plat.WINDOWS else "_cleanup.sh")
    if not cleanup.is_file():
        print(f"  !! {cleanup} not found; cannot move the clone.", file=sys.stderr)
        return 1
    return _run_attached(_cleanup_argv(cleanup, "move", src, canon))


def repair_ssh_key_acl() -> int:
    """Make ~/.ssh private again: break inheritance there, children follow it.

    Confirmed, because it rewrites a DACL. Afterwards it checks again rather than
    trusting icacls's exit code, since a key that is still exposed is the one
    thing the user needs to hear about.
    """
    if plat.kind() != plat.WINDOWS:
        return 0
    d = ssh.ssh_dir()
    found = ssh_acl.exposed(d)
    if not found:
        return 0
    print(f"  ssh keys: {ssh_acl.summary(found)}")
    if not confirm.confirm(
        f"  make {d} private (you, SYSTEM, Administrators only)", tool="tstack doctor"
    ):
        for line in ssh_acl.manual_fix(d):
            print(f"    {line}")
        return 0
    if not ssh_acl.fix(d) or ssh_acl.exposed(d):
        print("  !! ~/.ssh is still readable by others. Run by hand:", file=sys.stderr)
        for line in ssh_acl.manual_fix(d):
            print(f"    {line}", file=sys.stderr)
        return 1
    print("  ssh keys: ~/.ssh is now private")
    return 0


def repair_clone_branch(src: Path) -> int:
    """Return a runtime clone to the release branch.

    Clean trees only. A branch switch on a dirty tree either fails or carries the
    changes across, and neither is something to do to someone's work without
    asking -- the installers refuse for the same reason.
    """
    if paths.is_dev_clone(src):
        return 0
    version = paths.clone_version(src)
    branch = str(version.get("branch") or "")
    if branch == paths.RELEASE_BRANCH and version.get("upstream"):
        return 0
    if version.get("dirty"):
        print(f"  !! {src} has uncommitted changes; leaving its branch alone.", file=sys.stderr)
        return 1
    print(f"  clone branch: '{branch or 'detached'}' -> {paths.RELEASE_BRANCH}")
    fetched = _run(["git", "-C", str(src), "fetch", "--quiet", "--prune", "origin"], timeout=300)
    if fetched is None or fetched.returncode != 0:
        print("  !! git fetch failed (offline?); branch left alone.", file=sys.stderr)
        return 1
    got = _run(["git", "-C", str(src), "checkout", paths.RELEASE_BRANCH])
    if got is None or got.returncode != 0:
        got = _run(
            [
                "git",
                "-C",
                str(src),
                "checkout",
                "-b",
                paths.RELEASE_BRANCH,
                f"origin/{paths.RELEASE_BRANCH}",
            ]
        )
    if got is None or got.returncode != 0:
        print(f"  !! could not switch {src} to {paths.RELEASE_BRANCH}.", file=sys.stderr)
        return 1
    pulled = _run(["git", "-C", str(src), "pull", "--ff-only"], timeout=300)
    if pulled is None or pulled.returncode != 0:
        print(f"  !! on {paths.RELEASE_BRANCH}, but git pull --ff-only failed.", file=sys.stderr)
        return 1
    print(f"  now on {paths.RELEASE_BRANCH}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="tstack doctor",
        description="Diagnose the terminal-stack install, and repair what can be repaired.",
        epilog=(
            "examples:\n"
            "  tstack doctor              run every check\n"
            "  tstack doctor --quiet      only what is wrong\n"
            "  tstack doctor --json       machine-readable, for scripts and the dashboard\n"
            "  tstack doctor --repair     fix what is fixable, confirming each step\n"
            "\nexit status: 0 healthy, 1 issues found."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--quiet", "-q", action="store_true", help="suppress the per-check 'ok' lines"
    )
    parser.add_argument(
        "--json", action="store_true", help="emit one record per check instead of prose"
    )
    parser.add_argument(
        "--repair", action="store_true", help="fix what is fixable, confirming each step"
    )
    args = parser.parse_args(argv)

    report = collect()

    if args.json:
        src = None
        with contextlib.suppress(paths.CloneNotFound):
            src = paths.resolve_source_dir()
        payload = report.as_dict()
        payload["platform"] = plat.kind()
        payload["clone"] = str(src) if src else None
        print(json.dumps(payload, indent=2))
        return 1 if report.issues else 0

    for line in render(report, args.quiet):
        print(line)

    if args.repair:
        try:
            src = paths.resolve_source_dir()
        except paths.CloneNotFound:
            src = None
        return repair(src)

    return 1 if report.issues else 0
