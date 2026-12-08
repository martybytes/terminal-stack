"""The desktop agent apps: Herdr app, Orca and T3 Code.

They are route-listed (ts_app_is_desktop / Test-TsAppIsDesktop) because no one
package manager has all three anywhere: casks on macOS, winget plus herdr.dev's
script on Windows, .debs on Debian, AppImages on Arch (AUR-only there, and the
stack never runs an AUR helper).

The behavioural tests stub `uname`, `brew`, `curl`, `sudo` and `apt-get` on a
private PATH, so they run on every CI leg whatever the host is.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.shell_support import BASH, bash_path  # noqa: E402
from tstack import apps  # noqa: E402
from tstack import platform as plat  # noqa: E402

DESKTOP = ["herdr-app", "orca", "t3code"]


@pytest.fixture(autouse=True)
def _dev_clone(monkeypatch):
    monkeypatch.setenv("TERMINAL_STACK_DIR", str(ROOT))
    apps.clear_cache()
    yield
    apps.clear_cache()


# ------------------------------------------------------------------ catalog


def test_desktop_group_is_the_three_apps_opt_in_and_never_on_wsl():
    rows = [a for a in apps.catalog() if a.group == "desktop"]
    assert [a.id for a in rows] == DESKTOP
    for a in rows:
        assert a.classes == "none", f"{a.id} must never be pre-ticked (servers)"
        assert a.platforms == "desktop"
        assert a.installable(plat.MACOS)
        assert a.installable(plat.LINUX)
        assert a.installable(plat.WINDOWS)
        assert not a.installable(plat.WSL), "a WSL install writes nothing under /mnt/c"
    assert not set(DESKTOP) & set(apps.recommended())
    assert not set(DESKTOP) & set(apps.sysadmin())


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_bash_route_list_is_exactly_the_desktop_group():
    ids = " ".join(a.id for a in apps.catalog())
    got = subprocess.run(
        [
            BASH,
            "-c",
            ". bootstrap/_config.sh >/dev/null 2>&1; "
            f'for i in {ids}; do ts_app_is_desktop "$i" && echo "$i"; done',
        ],
        cwd=ROOT,
        start_new_session=True,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert got.stdout.split() == DESKTOP


def test_pwsh_route_list_names_the_same_ids():
    ps = (ROOT / "bootstrap/_config.ps1").read_text(encoding="utf-8")
    assert "$script:TsDesktopApps = @('herdr-app', 'orca', 't3code')" in ps
    # The two winget ids verified against winget-pkgs; herdr-app has none.
    assert "orca       = 'StablyAI.Orca'" in ps
    assert "t3code     = 'T3Tools.T3Code'" in ps
    assert "herdr-app  =" not in ps.split("$script:TsWingetIds = @{", 1)[1].split("}", 1)[0]


def test_no_aur_helper_in_the_desktop_route():
    """All three are AUR-only on Arch; the stack never runs an AUR helper."""
    sh = (ROOT / "bootstrap/_config.sh").read_text(encoding="utf-8")
    block = sh[sh.index("ts_app_is_desktop() {") : sh.index("ts_install_desktops() {")]
    assert "yay " not in block and "paru " not in block
    assert "--adopt" not in block and "--force" not in block


def test_neither_distro_half_defines_the_desktop_route():
    for half in ("_common-debian.sh", "_common-arch.sh"):
        text = (ROOT / "bootstrap" / half).read_text(encoding="utf-8")
        assert "ts_install_desktop_app()" not in text
        assert 'ts_install_desktops "$apps"' in text, half


# ------------------------------------------------------------------ behaviour


def _stubs(
    tmp: Path, *, os_name: str, machine: str, apt: bool = False, pacman: bool = False
) -> Path:
    """A PATH dir with uname/brew/curl/sudo/apt-get stubs that log to calls.log."""
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    log = tmp / "calls.log"
    releases = tmp / "releases.json"
    releases.write_text(
        json.dumps(
            {
                "assets": [
                    {"browser_download_url": f"https://example.invalid/{n}"}
                    for n in (
                        "orca-ide_1.4.261_amd64.deb",
                        "orca-ide_1.4.261_arm64.deb",
                        "orca-linux-arm64.AppImage",
                        "orca-linux.AppImage",
                        "T3-Code-0.1.9-amd64.deb",
                        "T3-Code-0.1.9-arm64.AppImage",
                        "T3-Code-0.1.9-x86_64.AppImage",
                    )
                ]
            },
            indent=1,
        )
    )
    scripts = {
        "uname": f'case "$1" in -s) echo {os_name} ;; -m) echo {machine} ;; *) echo {os_name} ;; esac',
        "brew": f'echo "brew $*" >> "{log}"',
        "sudo": f'echo "sudo $*" >> "{log}"; "$@"',
        # -o FILE URL -> write a fake payload; a bare URL -> the releases JSON.
        "curl": (
            f'echo "curl $*" >> "{log}"\n'
            'out=""; while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift ;; esac; shift; done\n'
            f'if [ -n "$out" ]; then echo payload > "$out"; else cat "{releases}"; fi'
        ),
        "ldconfig": "echo libfuse.so.2",
    }
    if apt:
        scripts["apt-get"] = f'echo "apt-get $*" >> "{log}"'
    if pacman:
        # Arch is told apart by pacman: a CI runner has a real apt-get on PATH.
        scripts["pacman"] = f'echo "pacman $*" >> "{log}"'
    for name, body in scripts.items():
        p = bin_dir / name
        # LF on Windows too: a CRLF shebang is /bin/sh\r, and bash falls through
        # to the real tool further down PATH.
        p.write_text("#!/bin/sh\n" + body + "\n", newline="\n")
        p.chmod(0o755)
    log.touch()
    return bin_dir


def _run(tmp: Path, bin_dir: Path, body: str, **env: str) -> subprocess.CompletedProcess:
    stubs = bash_path(bin_dir)
    base = {
        # bash_path: a raw C:\ path splits on its colon, and the stubs never run.
        "PATH": f"{stubs}:/usr/bin:/bin",
        "HOME": str(tmp / "home"),
        "XDG_DATA_HOME": str(tmp / "home/.local/share"),
        "TS_HEADLESS_RESOLVED": "0",
    }
    base.update(env)
    (tmp / "home").mkdir(exist_ok=True)
    return subprocess.run(
        # PATH again INSIDE bash: Git's bin/bash.exe launcher (what CI resolves)
        # puts /usr/bin in front of the inherited PATH, hiding every stub.
        [BASH, "-c", f'PATH="{stubs}:$PATH"; . bootstrap/_config.sh >/dev/null 2>&1; ' + body],
        cwd=ROOT,
        start_new_session=True,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=base,
    )


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_macos_leaves_a_hand_installed_bundle_alone_and_casks_the_rest(tmp_path):
    apps_dir = tmp_path / "Applications"
    (apps_dir / "T3 Code (Beta).app").mkdir(parents=True)
    (apps_dir / "Herdr.app").mkdir()
    bin_dir = _stubs(tmp_path, os_name="Darwin", machine="arm64")
    got = _run(
        tmp_path,
        bin_dir,
        'ts_install_desktops "herdr-app orca t3code"',
        TS_APPLICATIONS_DIR=str(apps_dir),
    )
    calls = (tmp_path / "calls.log").read_text()
    assert "t3code: already installed; leaving it alone" in got.stdout
    assert "herdr-app: already installed; leaving it alone" in got.stdout
    # The TAP, never the bare `orca` cask (Plotly's).
    assert calls.strip() == "brew install --cask stablyai/orca/orca"


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_macos_intel_skips_herdr_app_which_has_no_intel_build(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Darwin", machine="x86_64")
    got = _run(
        tmp_path,
        bin_dir,
        "ts_install_desktop_app herdr-app",
        TS_APPLICATIONS_DIR=str(tmp_path / "none"),
    )
    assert "no Intel macOS build" in got.stdout
    assert (tmp_path / "calls.log").read_text() == ""


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
@pytest.mark.skipif(
    __import__("shutil").which("pacman") is not None,
    reason="an Arch host's real pacman is on PATH, and pacman is what picks the AppImage route",
)
def test_debian_installs_the_matching_deb_through_apt(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", apt=True)
    got = _run(tmp_path, bin_dir, 'ts_install_desktops "orca t3code"')
    calls = (tmp_path / "calls.log").read_text()
    assert "orca-ide_1.4.261_amd64.deb" in calls, got.stdout + got.stderr
    assert "T3-Code-0.1.9-amd64.deb" in calls
    assert calls.count("sudo apt-get install -y ") == 2
    assert "arm64" not in calls


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_arch_installs_appimages_with_a_launcher_entry(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="aarch64", pacman=True)
    got = _run(tmp_path, bin_dir, 'ts_install_desktops "orca t3code"')
    share = tmp_path / "home/.local/share"
    calls = (tmp_path / "calls.log").read_text()
    assert "orca-linux-arm64.AppImage" in calls, got.stdout + got.stderr
    assert "T3-Code-0.1.9-arm64.AppImage" in calls
    for app_id in ("orca", "t3code"):
        img = share / f"terminal-stack-apps/{app_id}.AppImage"
        assert img.is_file()
        # NTFS has no exec bit: under Git Bash `chmod +x` succeeds and changes nothing.
        if sys.platform != "win32":
            assert img.stat().st_mode & 0o111
        entry = (share / f"applications/{app_id}.desktop").read_text()
        # as_posix on both sides: on Windows HOME is backslashed and the script appends with "/".
        assert f'Exec="{img.as_posix()}" %U' in entry.replace("\\", "/")
    # Now present: a second run downloads nothing.
    (tmp_path / "calls.log").write_text("")
    again = _run(tmp_path, bin_dir, 'ts_install_desktops "orca t3code"')
    assert (tmp_path / "calls.log").read_text() == ""
    assert again.stdout.count("leaving it alone") == 2


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_appimages_never_land_inside_the_runtime_clone(tmp_path):
    """${XDG_DATA_HOME}/terminal-stack IS the runtime clone on POSIX. An AppImage
    written under it left `?? apps/` and run_before_05 refused every apply."""
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", pacman=True)
    got = _run(tmp_path, bin_dir, "ts_install_desktop_app orca")
    share = tmp_path / "home/.local/share"
    assert (share / "terminal-stack-apps/orca.AppImage").is_file(), got.stdout + got.stderr
    assert not (share / "terminal-stack").exists()


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_a_legacy_appimage_in_the_clone_is_moved_out_and_its_launcher_repointed(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", pacman=True)
    share = tmp_path / "home/.local/share"
    legacy = share / "terminal-stack/apps"
    legacy.mkdir(parents=True)
    (legacy / "orca.AppImage").write_text("payload")
    (share / "applications").mkdir()
    old = (legacy / "orca.AppImage").as_posix()
    (share / "applications/orca.desktop").write_text(
        f'[Desktop Entry]\nName=Orca\nExec="{old}" %U\n'
    )
    got = _run(tmp_path, bin_dir, "ts_install_desktop_app orca")
    new = share / "terminal-stack-apps/orca.AppImage"
    assert new.read_text() == "payload", got.stdout + got.stderr
    assert not legacy.exists()
    assert (share / "terminal-stack").is_dir(), "the clone itself is never touched"
    entry = (share / "applications/orca.desktop").read_text()
    # as_posix on both sides: on Windows HOME is backslashed and the script appends with "/".
    assert f'Exec="{new.as_posix()}" %U' in entry.replace("\\", "/")
    assert "terminal-stack/apps/" not in entry.replace("\\", "/")
    # Present after the move: nothing was downloaded.
    assert "leaving it alone" in got.stdout
    assert (tmp_path / "calls.log").read_text() == ""


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_a_release_with_no_appimage_is_a_skip_not_a_failure(tmp_path):
    """T3 Code stopped shipping a Linux AppImage; that is not retryable, so it must
    not land in the end-of-run failure summary."""
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", pacman=True)
    releases = tmp_path / "releases.json"
    data = json.loads(releases.read_text())
    data["assets"] = [a for a in data["assets"] if "AppImage" not in a["browser_download_url"]]
    releases.write_text(json.dumps(data, indent=1))
    got = _run(
        tmp_path,
        bin_dir,
        'ts_install_desktop_app t3code; printf "failures=[%s]\\n" "$TS_INSTALL_FAILURES"',
    )
    assert "has no Linux AppImage" in got.stdout, got.stdout + got.stderr
    assert "failures=[]" in got.stdout


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_an_unreachable_github_is_a_failure_not_a_missing_appimage(tmp_path):
    """Offline or rate-limited is retryable, and orca DOES ship an AppImage:
    calling it "no AppImage" would be false and drop it from the summary."""
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", pacman=True)
    (bin_dir / "curl").write_text("#!/bin/sh\nexit 22\n", newline="\n")
    got = _run(
        tmp_path,
        bin_dir,
        'ts_install_desktop_app orca; printf "failures=[%s]\\n" "$TS_INSTALL_FAILURES"',
    )
    assert "has no Linux AppImage" not in got.stdout, got.stdout + got.stderr
    assert "failures=[orca|could not read the latest stablyai/orca release" in got.stdout


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_migration_never_overwrites_a_newer_image_with_the_clones_copy(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", pacman=True)
    share = tmp_path / "home/.local/share"
    legacy = share / "terminal-stack/apps"
    legacy.mkdir(parents=True)
    (legacy / "orca.AppImage").write_text("old")
    (share / "terminal-stack-apps").mkdir()
    (share / "terminal-stack-apps/orca.AppImage").write_text("new")
    got = _run(tmp_path, bin_dir, "_ts_desktop_migrate_legacy orca")
    assert (share / "terminal-stack-apps/orca.AppImage").read_text() == "new", got.stderr
    assert not legacy.exists()


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_on_pacman_zed_is_never_the_zfs_event_daemon(tmp_path):
    """Arch ships Zed as `zeditor`; /usr/bin/zed there is zfs-utils' daemon."""
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", pacman=True)
    daemon = bin_dir / "zed"
    daemon.write_text("#!/bin/sh\nexit 0\n", newline="\n")
    daemon.chmod(0o755)
    got = _run(tmp_path, bin_dir, "ts_app_bin zed")
    assert got.stdout.strip() == "zeditor"


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_the_orca_screen_reader_on_path_is_not_the_orca_app(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64")
    reader = bin_dir / "orca"
    reader.write_text("#!/bin/sh\nexit 0\n")
    reader.chmod(0o755)
    got = _run(tmp_path, bin_dir, "ts_desktop_app_present orca && echo yes || echo no")
    assert got.stdout.strip() == "no"


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_wsl_and_headless_install_nothing(tmp_path):
    bin_dir = _stubs(tmp_path, os_name="Linux", machine="x86_64", apt=True)
    wsl = _run(tmp_path, bin_dir, "_ts_is_wsl() { return 0; }; ts_install_desktop_app orca")
    assert "Windows side" in wsl.stdout
    headless = _run(
        tmp_path, bin_dir, "ts_is_headless() { return 0; }; ts_install_desktop_app t3code"
    )
    assert "headless" in headless.stdout
    assert (tmp_path / "calls.log").read_text() == ""


@pytest.mark.skipif(not BASH, reason="compatible bash is unavailable")
def test_pending_uses_presence_not_path_for_desktop_apps(tmp_path):
    apps_dir = tmp_path / "Applications"
    (apps_dir / "Orca.app").mkdir(parents=True)
    bin_dir = _stubs(tmp_path, os_name="Darwin", machine="arm64")
    got = _run(
        tmp_path,
        bin_dir,
        "ts_data_get_apps() { echo 'orca t3code'; }; ts_apps_pending",
        TS_APPLICATIONS_DIR=str(apps_dir),
    )
    pending = got.stdout.split()
    assert "orca" not in pending
    assert "t3code" in pending


def test_t3code_presence_covers_where_winget_puts_it():
    """winget installs T3 Code (Beta).exe under a t3code folder; that pair was missing,
    so a working install read as NOT FOUND and update would nag for it forever."""
    ps = (ROOT / "bootstrap/_config.ps1").read_text(encoding="utf-8")
    table = ps.split("$script:TsAppFixedPaths = @{", 1)[1].split("\n}", 1)[0]
    assert r'"$env:LOCALAPPDATA\Programs\t3code\T3 Code (Beta).exe"' in table


_PWSH = __import__("shutil").which("pwsh")


@pytest.mark.skipif(sys.platform != "win32" or _PWSH is None, reason="Windows pwsh")
def test_the_pwsh_summary_never_probes_a_desktop_app(tmp_path):
    """Twin of the bash summary: herdr-app is on the PATH and got --version and -V,
    which a GUI app may answer by opening its window."""
    script = (
        f". '{ROOT / 'bootstrap' / '_config.ps1'}'\n"
        'function Get-TsAppVersionLine { throw "probed $args" }\n'
        "function Test-TsAppInstalled([string]$id) { $id -eq 'orca' }\n"
        "Show-TsInstalledApps @('herdr-app', 'orca', 't3code')\n"
    )
    got = subprocess.run(
        [_PWSH, "-NoProfile", "-NonInteractive", "-Command", script],  # type: ignore[list-item]
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
        start_new_session=True,
    )
    assert "probed" not in got.stdout + got.stderr
    lines = {
        ln.split()[0]: " ".join(ln.split()[1:])
        for ln in got.stdout.splitlines()
        if ln.startswith("    ")
    }
    assert lines == {
        "herdr-app": "NOT FOUND (desktop app)",
        "orca": "installed (desktop app)",
        "t3code": "NOT FOUND (desktop app)",
    }, got.stdout + got.stderr
