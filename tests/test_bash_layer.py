"""bash on Omarchy: the ~/.bashrc splice and the shims it sources.

`stackShell = bash` puts the stack's commands in Omarchy's own shell without
owning ~/.bashrc and without a second implementation: the shims in
dot_config/terminal-stack/bashrc run the real dot_zshrc functions in a child
zsh. These tests pin the three promises that make that safe:

- the splice touches only its own block, and removing it restores the file
  byte for byte;
- a shim never shadows a name Omarchy's bash already defines (`c`, `cy`);
- a cd-shim lands this shell where the zsh function landed, and passes the
  function's output and exit status through untouched.

The shim tests use a FAKE `zsh` -- a bash script that understands exactly the
`zsh -ic <script> <name> <args...>` shape the shims send -- so they run on every
CI host. One extra test drives real zsh when the machine has it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from shell_support import find_bash  # noqa: E402

BASH = find_bash()
SHIMS = ROOT / "dot_config" / "terminal-stack" / "bashrc"
SPLICE = ROOT / "modify_dot_bashrc.tmpl"
IGNORE = ROOT / ".chezmoiignore"

pytestmark = pytest.mark.skipif(BASH is None or os.name == "nt", reason="needs a POSIX bash")

OMARCHY_BASHRC = textwrap.dedent(
    """\
    # Omarchy environment (OMARCHY_PATH + PATH), needed even for non-interactive shells
    [[ -r /usr/share/omarchy/default/bash/env-bootstrap ]] && source /usr/share/omarchy/default/bash/env-bootstrap

    # If not running interactively, don't do anything else (leave this above the rc source)
    [[ $- != *i* ]] && return

    source "$OMARCHY_PATH/default/bash/rc"

    # >>> set-ssh-permissions: ssh-agent >>>
    export SSH_AUTH_SOCK=/run/user/1000/ssh-agent.socket
    # <<< set-ssh-permissions: ssh-agent <<<
    """
)


# ------------------------------------------------------------------ the splice


def _splice_module(want: bool) -> dict:
    """The modify_ script with its one template action resolved, as chezmoi would."""
    source = SPLICE.read_text(encoding="utf-8")
    action = next(line for line in source.splitlines() if line.startswith("WANT = "))
    source = source.replace(action, f"WANT = {want}")
    assert "{{" not in source, "a template action the test does not resolve"
    namespace: dict = {"__name__": "splice_under_test"}
    exec(compile(source, str(SPLICE), "exec"), namespace)
    return namespace


def _run_splice(current: str, want: bool) -> str:
    return _splice_module(want)["splice"](current, want)


def test_bash_adds_one_block_and_keeps_every_other_byte():
    out = _run_splice(OMARCHY_BASHRC, True)
    assert out.startswith(OMARCHY_BASHRC)
    assert out.count("terminal-stack-bash-start") == 1
    assert out.rstrip().endswith("# ---- terminal-stack-bash-end ----")


def test_reapplying_is_a_no_op():
    once = _run_splice(OMARCHY_BASHRC, True)
    assert _run_splice(once, True) == once


def test_zsh_removes_the_block_byte_for_byte():
    """`tstack config shell zsh` must hand back exactly the file it found."""
    added = _run_splice(OMARCHY_BASHRC, True)
    assert _run_splice(added, False) == OMARCHY_BASHRC


def test_zsh_on_a_file_without_the_block_changes_nothing():
    assert _run_splice(OMARCHY_BASHRC, False) == OMARCHY_BASHRC


def test_a_stale_block_is_replaced_in_place_not_duplicated():
    """Lines the user added AFTER our block stay after it."""
    stale = (
        OMARCHY_BASHRC
        + "\n# ---- terminal-stack-bash-start ----\nold body\n# ---- terminal-stack-bash-end ----\n"
        + "alias mine='true'\n"
    )
    out = _run_splice(stale, True)
    assert "old body" not in out
    assert out.count("terminal-stack-bash-start") == 1
    assert out.endswith("alias mine='true'\n")


def test_the_template_resolves_on_the_saved_setting():
    source = SPLICE.read_text(encoding="utf-8")
    assert '{{ if eq (index . "stackShell" | default "zsh") "bash" }}' in source


def test_only_omarchy_ever_gets_a_bashrc_target():
    """Every other target chsh'es to zsh and has no bash half to splice."""
    text = IGNORE.read_text(encoding="utf-8")
    gate = text.index('{{ if ne (index . "distroId" | default "") "omarchy" }}\n.bashrc')
    body = text[gate : text.index("{{ end }}", gate)]
    assert ".bashrc" in body and ".config/terminal-stack/bashrc" in body


# ------------------------------------------------------------------- the shims


FAKE_ZSH = textwrap.dedent(
    """\
    #!/usr/bin/env bash
    # Understands only what the shims send: zsh -ic <script> <name> [args...]
    [ "$1" = -ic ] || { echo "fake zsh: unexpected $1" >&2; exit 99; }
    script="$2"; shift 3
    print() { [ "$1" = -r ] && shift; [ "$1" = -- ] && shift; printf '%s\\n' "$*"; }
    ws()     { cd "$FAKE_WS" || return; echo "ws: landed"; }
    wsj()    { echo "wsj: nothing picked"; return 0; }
    tstack() { echo "tstack:$*:${TS_DELEGATED_FROM:-}"; return 7; }
    eval "$script"
    """
)


@pytest.fixture
def sandbox(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    fake = bindir / "zsh"
    fake.write_text(FAKE_ZSH, encoding="utf-8")
    fake.chmod(0o755)
    ws = tmp_path / "Workspace"
    ws.mkdir()
    return tmp_path, bindir, ws


def _bash(sandbox, body: str) -> subprocess.CompletedProcess:
    home, bindir, ws = sandbox
    env = {
        "HOME": str(home),
        "PATH": f"{bindir}:/usr/bin:/bin",
        "FAKE_WS": str(ws),
        "TERM": "dumb",
    }
    script = f"alias c='echo omarchy-c'; alias cy='echo omarchy-cy'\nsource {SHIMS}\n" + body
    assert BASH is not None
    # -i so the interactive-only guard at the top of the shim file lets it load.
    return subprocess.run(
        [BASH, "--norc", "--noprofile", "-i", "-c", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(home),
        timeout=30,
        start_new_session=True,
        check=False,
        stdin=subprocess.DEVNULL,
    )


def test_the_shim_file_parses():
    assert BASH is not None
    result = subprocess.run(
        [BASH, "-n", str(SHIMS)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        start_new_session=True,
    )
    assert result.returncode == 0, result.stderr


def test_the_core_commands_resolve_in_bash(sandbox):
    result = _bash(sandbox, "type -t tstack ws wso doc cc cyr clipcopy wsj y")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["function"] * 9


def test_omarchys_names_are_never_shadowed(sandbox):
    result = _bash(sandbox, "type -t c cy")
    assert result.stdout.split() == ["alias", "alias"], result.stdout + result.stderr


def test_a_run_shim_passes_args_output_and_exit_status(sandbox):
    result = _bash(sandbox, 'tstack config "two words"; echo "rc=$?"')
    assert "tstack:config two words:bash" in result.stdout, result.stderr
    assert "rc=7" in result.stdout


def test_a_cd_shim_moves_this_shell_and_keeps_stdout(sandbox):
    _home, _bindir, ws = sandbox
    result = _bash(sandbox, 'ws; echo "pwd=$PWD"')
    assert "ws: landed" in result.stdout, result.stderr
    assert f"pwd={ws}" in result.stdout


def test_a_cd_shim_that_does_not_move_leaves_the_shell_alone(sandbox):
    home, _bindir, _ws = sandbox
    result = _bash(sandbox, 'wsj; echo "pwd=$PWD"')
    assert f"pwd={home}" in result.stdout, result.stderr


def test_without_zsh_the_shims_say_so_instead_of_breaking(tmp_path):
    assert BASH is not None
    env = {"HOME": str(tmp_path), "PATH": str(tmp_path), "TERM": "dumb"}
    result = subprocess.run(
        [BASH, "--norc", "--noprofile", "-i", "-c", f"source {SHIMS}; type -t tstack || echo none"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        start_new_session=True,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    assert "zsh is not installed" in result.stderr
    assert "none" in result.stdout


@pytest.mark.skipif(shutil.which("zsh") is None, reason="real zsh not installed")
def test_real_zsh_accepts_the_exact_shape_the_shims_send(tmp_path):
    """The fake proves the bash half; this proves zsh reads `-ic <script> <name>
    <args>` the way the fake assumes, with fd 3 surviving into the child."""
    zsh = shutil.which("zsh")
    assert zsh is not None and BASH is not None
    script = 'f() { cd /; echo "args:$#:$1"; }; f "$@"; print -r -- "$PWD" >&3'
    result = subprocess.run(
        [BASH, "-c", f'{{ d=$({zsh} -fc \'{script}\' f "a b" 3>&1 1>&4); }} 4>&1; echo "d=$d"'],
        capture_output=True,
        text=True,
        timeout=30,
        start_new_session=True,
        check=False,
    )
    assert "args:1:a b" in result.stdout, result.stderr
    assert "d=/" in result.stdout


# ------------------------------------------------------- transient prompt


def _bash_version_ok() -> bool:
    """${PS1@P} needs bash 4.4; macOS's 3.2 is not a target for this file."""
    assert BASH is not None
    out = subprocess.run(
        [BASH, "-c", "echo ${BASH_VERSINFO[0]} ${BASH_VERSINFO[1]}"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
        start_new_session=True,
    ).stdout.split()
    return len(out) == 2 and (int(out[0]), int(out[1])) >= (4, 4)


def _drive_pty(tmp_path: Path, keys: list[bytes]) -> bytes:
    """Run interactive bash on a real pty with a plain two-line prompt and the
    shim file, type `keys`, and return everything the terminal received."""
    import pty
    import select
    import time

    rc = tmp_path / "rc.bash"
    rc.write_text(
        f"PS1=$'top\\n> '\nPS0=''\nPROMPT_COMMAND=()\nsource {SHIMS}\n",
        encoding="utf-8",
    )
    assert BASH is not None
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "TERM": "xterm", "COLUMNS": "80"}
    pid, fd = pty.fork()
    if pid == 0:  # pragma: no cover - child
        os.execve(BASH, [BASH, "--rcfile", str(rc), "-i"], env)
    out = b""

    def pump(seconds: float) -> None:
        nonlocal out
        end = time.time() + seconds
        while time.time() < end:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    out += os.read(fd, 65536)
                except OSError:
                    return

    try:
        pump(1.5)
        for key in keys:
            os.write(fd, key)
            pump(1.0)
    finally:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    return out


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs a pty")
def test_a_finished_prompt_collapses_to_the_short_form(tmp_path):
    if not _bash_version_ok():
        pytest.skip("bash < 4.4")
    out = _drive_pty(tmp_path, [b"echo one\r", b" echo spaced\r"])
    # Prompt is two rows (`top` + `> echo one`): up 2, clear, then the short `> cmd` mark.
    assert b"\x1b[2F\x1b[J\x1b[1;34m\xe2\x9d\xaf\x1b[0m echo one\r\n" in out, out
    # Space-prefixed: HISTCONTROL would drop it from history, the capture does not.
    assert b"\xe2\x9d\xaf\x1b[0m  echo spaced\r\n" in out, out


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs a pty")
def test_a_continued_command_keeps_its_full_prompt(tmp_path):
    """Rows of a PS2 continuation cannot be counted reliably, so it is left
    alone rather than collapsed over the wrong lines."""
    if not _bash_version_ok():
        pytest.skip("bash < 4.4")
    out = _drive_pty(tmp_path, [b"echo a\\\r", b"b\r"])
    assert b"\x1b[J" not in out, out


def test_fzf_zsh_init_needs_a_terminal():
    """Without one, fzf's script printed "can't change option: zle" twice for
    every bash shim run with redirected stdin."""
    text = (ROOT / "dot_zshrc").read_text(encoding="utf-8")
    assert "[[ -t 0 ]] && command -v fzf >/dev/null && source <(fzf --zsh" in text
