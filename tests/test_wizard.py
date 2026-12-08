"""The install questionnaire, once, in Python.

Replaced `bootstrap/_wizard.sh` (944 lines) and the `Read-Ts*` half of
`bootstrap/_config.ps1` (~800) -- two implementations of the same fourteen
questions, kept in agreement by hand and already drifted: the pwsh tick-list
rejected a whole multi-answer where bash applied the valid tokens and warned
about the rest.

Every test drives a SCRIPTED console, so the suite exercises the real prompt
loops without a terminal and without the flakiness of a pty.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tstack import store  # noqa: E402
from tstack.wizard import emit, flow  # noqa: E402
from tstack.wizard.console import Console  # noqa: E402
from tstack.wizard.prompts import Option, choice, collapse_exclusive, multi  # noqa: E402

# What `flow.headless()` reads out of the ambient environment. Stripping TS_* was
# never enough: these decide `bare`, and `bare` short-circuits the whole agents
# question to its unattended defaults.
AMBIENT = ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION", "SSH_TTY", "SSH_CLIENT")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, tmp_path):
    """No ambient environment leaking in from the developer's shell, and a
    throwaway store.

    TS_* was the obvious half. The other half is the SSH and display variables:
    `flow.headless()` answers True for ANY ssh session, `bare` follows, and
    `_agents` then returns its unattended defaults without asking anything. So
    four tests in this module passed at a console and failed over ssh -- same
    commit, same machine, different way in -- and passed in CI and in the parity
    containers, where nothing sets SSH_CONNECTION. Measured on an Omarchy box
    reached over Tailscale: SSH_CONNECTION set, headless() True, the memory
    answers ("off", "off") instead of ("on", "on").

    Cleared rather than pinned: with none of them set, `headless()` computes
    False on Linux by its own rules, which is what CI has always exercised. A
    test that wants the headless path sets TS_HEADLESS_RESOLVED itself, and the
    two that test the detection set these variables themselves.
    """
    for name in list(__import__("os").environ):
        if name.startswith("TS_"):
            monkeypatch.delenv(name, raising=False)
    for name in AMBIENT:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERMINAL_STACK_DIR", str(ROOT))
    # Not Omarchy, whatever box runs this: Omarchy adds a question (the stack
    # shell), which shifts every scripted answer after it. Set-but-empty means
    # "this host has no ID" (_detect.sh / plat.distro), so the live
    # /etc/os-release is never read. The shell tests opt back in themselves.
    monkeypatch.setenv("TS_DISTRO_ID", "")
    monkeypatch.setenv("TS_DISTRO_LIKE", "")
    flow.plat.clear_distro_cache()
    monkeypatch.setattr(store, "chezmoi_data", lambda: {})
    monkeypatch.setattr(store, "mirror", lambda: {})
    monkeypatch.setattr(store, "mirror_path", lambda: None)
    store.clear_cache()
    yield
    store.clear_cache()
    flow.plat.clear_distro_cache()


# --------------------------------------------------------------- the console


def test_the_wizard_reads_the_terminal_and_never_stdin():
    """`curl ... | bash` and `irm ... | iex` are documented install paths, and on
    both of them stdin is the SCRIPT. Reading answers from it would consume the
    installer and prompt with its own source."""
    body = (ROOT / "tstack/wizard/console.py").read_text(encoding="utf-8")
    assert '"/dev/tty"' in body
    assert "CONIN$" in body and "CONOUT$" in body
    assert "sys.stdin" not in body, "stdin is the installer, not the answers"


def test_a_console_that_cannot_open_a_terminal_is_not_an_error():
    """A container, a CI runner and a piped installer all land here, and every
    one of them must still complete with defaults."""
    console = Console()
    assert not console.interactive
    assert console.ask("anything? ") is None
    console.say("this goes nowhere")


def test_eof_is_an_empty_answer_not_a_failure():
    """EOF on an open tty means take the default and move on, exactly as Enter
    does. Treating it as an error strands a half-configured machine."""
    console = Console.scripted([])
    assert console.ask("q: ") == ""


# -------------------------------------------------------------- the choice


def _pick(script: list[str], default: str = "dark") -> tuple[str, bool]:
    options = [Option("dark", "dark"), Option("light", "light"), Option("follow", "follow OS")]
    return choice(Console.scripted(script), "Theme:", options, default)


def test_a_choice_accepts_an_index_a_name_or_enter():
    assert _pick(["2"])[0] == "light"
    assert _pick([""])[0] == "dark", "Enter takes the default"
    assert _pick(["follow"])[0] == "follow"
    assert _pick(["FOLLOW"])[0] == "follow", "case-insensitive"
    assert _pick([" 3 "])[0] == "follow", "whitespace is stripped"


def test_a_choice_gives_up_after_three_wrong_answers():
    """An automated caller feeding rubbish can never spin here."""
    value, asked = _pick(["9", "nonsense", "zz", "2"])
    assert value == "dark", "the default, not the fourth answer"
    assert asked


def test_a_choice_returns_its_default_verbatim_and_unvalidated():
    """Load-bearing for the prompt question: it offers what the installed
    starship ships and defaults to whatever is saved, which may be a preset this
    machine no longer has. Silently rewriting someone's saved value to the first
    row would be worse than offering it back."""
    assert _pick([""], default="a-preset-that-is-gone")[0] == "a-preset-that-is-gone"


def test_a_non_interactive_choice_takes_the_default_and_says_so():
    console = Console()
    value, asked = choice(console, "Theme:", [Option("dark"), Option("light")], "dark")
    assert (value, asked) == ("dark", False)


# ------------------------------------------------------------- the tick-list


TERMINALS = [Option("wezterm-nightly"), Option("wezterm-stable"), Option("ghostty")]
GROUP = ("wezterm-nightly", "wezterm-stable")


def test_ticking_outside_an_exclusive_group_leaves_it_alone():
    """The bug this guard exists for: `keep` is an index no group member equals,
    so every ticked member failed `j == keep` and was cleared -- ticking Ghostty
    silently unticked WezTerm on macOS."""
    console = Console.scripted(["3", ""])
    got, _asked = multi(console, "Terminals:", TERMINALS, ["wezterm-nightly"], exclusive=GROUP)
    assert got == ["wezterm-nightly", "ghostty"]


def test_ticking_inside_the_group_collapses_it():
    console = Console.scripted(["2", ""])
    got, _asked = multi(console, "Terminals:", TERMINALS, ["wezterm-nightly"], exclusive=GROUP)
    assert got == ["wezterm-stable"], "the two channels cannot coexist"


def test_both_preticked_collapses_before_the_first_render():
    """A machine mid-channel-switch can legitimately have both installed, and
    showing `[x] [x]` for an exclusive pair invites someone to believe it.
    Nightly wins, matching the channel tie-break."""
    console = Console.scripted([""])
    got, _asked = multi(
        console, "Terminals:", TERMINALS, ["wezterm-nightly", "wezterm-stable"], exclusive=GROUP
    )
    assert got == ["wezterm-nightly"]
    rendered = "\n".join(console.captured)
    assert "[x]  1)" in rendered and "[x]  2)" not in rendered


def test_a_multi_answer_applies_its_valid_tokens_and_warns_about_the_rest():
    """The one behaviour the two shells disagreed on. Someone typing `1 3 9` at a
    three-row list means the first two, and throwing that away is how people stop
    reading menus. The pwsh all-or-nothing was the bug and is not ported."""
    console = Console.scripted(["1 3 99", ""])
    got, _asked = multi(console, "T:", TERMINALS, [])
    assert got == ["wezterm-nightly", "ghostty"]
    assert any("enter a number 1-3" in line for line in console.captured)


def test_numbers_split_on_space_or_comma_and_never_fuse():
    """Deliberately NOT the choice prompt's strip-everything, which would fuse
    "1 2" into "12" and toggle row twelve."""
    for answer in ("1 2", "1,2", "1, 2"):
        console = Console.scripted([answer, ""])
        got, _asked = multi(console, "T:", TERMINALS, [])
        assert got == ["wezterm-nightly", "wezterm-stable"], answer


def test_the_tick_list_verbs():
    for answer, want in (("a", 3), ("all", 3), ("n", 0), ("none", 0)):
        console = Console.scripted([answer, ""])
        got, _asked = multi(console, "T:", TERMINALS, ["ghostty"])
        assert len(got) == want, answer
    console = Console.scripted(["s"])
    got, _asked = multi(console, "T:", TERMINALS, ["ghostty"])
    assert got == [], "skip clears and leaves"


def test_all_re_collapses_an_exclusive_group():
    console = Console.scripted(["a", ""])
    got, _asked = multi(console, "T:", TERMINALS, [], exclusive=GROUP)
    assert got == ["wezterm-nightly", "ghostty"], "'all' cannot select both channels"


def test_a_non_interactive_tick_list_keeps_the_pre_ticks():
    """Not none, and not all: the pre-ticks are the considered default."""
    got, asked = multi(Console(), "T:", TERMINALS, ["ghostty"])
    assert (got, asked) == (["ghostty"], False)


def test_an_empty_tick_list_renders_nothing():
    got, asked = multi(Console.scripted([]), "T:", [], [])
    assert (got, asked) == ([], False)


def test_the_collapse_guard_directly():
    keys = ["a", "b", "c"]
    ticked = [True, False, True]
    collapse_exclusive(ticked, keys, ("a", "b"), 2)  # c is not in the group
    assert ticked == [True, False, True], "an outsider wins nothing"
    ticked = [True, True, False]
    collapse_exclusive(ticked, keys, ("a", "b"), 1)
    assert ticked == [False, True, False]
    ticked = [True, True, False]
    collapse_exclusive(ticked, keys, ("a", "b"), -1)
    assert ticked == [True, False, False], "no winner keeps the first"


# ------------------------------------------------------------------- the flow


def test_just_the_prompt_stops_asking(monkeypatch):
    """The honest answer to "can I only have the prompt" has to be yes, and the
    wizard has to stop after it.

    The prompt question is pinned: it only RENDERS where starship is installed,
    so a scripted answer list that assumes it does passes on a developer's Mac
    and consumes the wrong answers in a container.
    """
    monkeypatch.setenv("TS_STARSHIP_PRESET", "terminal-stack")
    answers = flow.collect(Console.scripted(["1", "2"]))
    assert answers.profile == "prompt"
    assert answers.apps == [] and answers.terminals == []
    assert answers.cc_tts == "off" and answers.memory_backend == "none"
    assert answers.caveman == "off" and answers.atuin == "off"
    assert answers.theme == "light", "the theme still applies - it is the prompt's palette"


def test_the_development_answer_picks_the_app_class(monkeypatch):
    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "no")
    monkeypatch.setenv("TS_APPS", "recommended")
    answers = flow.collect(Console())
    assert answers.app_class == "sysadmin"
    assert "claude" not in answers.apps and "fnm" not in answers.apps
    assert "btop" in answers.apps


@pytest.mark.parametrize("spec", ["lazygit fnm pipx", "lazygit,fnm,pipx", "lazygit, fnm  pipx"])
def test_an_app_list_may_be_spaced_or_comma_separated(monkeypatch, spec):
    """`tstack update` passes its pending list space-separated. A comma-only
    split read it as ONE unknown id, installed nothing, and saved an empty
    selection over the machine's real one."""
    monkeypatch.setenv("TS_APPS", spec)
    got = flow._apps(flow.Asker(Console()), "developer")
    assert {"lazygit", "fnm", "pipx"} <= set(got)


def test_the_agent_questions_are_skipped_when_there_are_no_agents(monkeypatch):
    """Voice announces what an AGENT is doing; a memory backend stores what one
    learned. On a machine getting neither they are questions about something not
    being installed."""
    monkeypatch.setenv("TS_PROFILE", "shell")
    monkeypatch.setenv("TS_APPS", "none")
    answers = flow.collect(Console())
    assert answers.cc_tts == "off" and answers.memory_backend == "none"


def test_headless_never_asks_about_a_gui_it_does_not_have(monkeypatch):
    monkeypatch.setenv("TS_HEADLESS_RESOLVED", "1")
    monkeypatch.setenv("TS_APPS", "none")
    answers = flow.collect(Console())
    assert answers.profile == "shell", "the only profile whose questions still mean something"
    assert answers.wez_mux == "off" and answers.wez_restore == "off"
    assert answers.leader == "ctrl-backslash"


def test_the_tmux_prefix_is_never_reset_by_a_re_run(monkeypatch):
    """This used to be a bare `${TS_TMUX:-ctrl-b}`, so any machine whose prefix
    had been changed had it forced back by the next reconfigure."""
    monkeypatch.setattr(store, "chezmoi_data", lambda: {"tmuxPrefix": "ctrl-a"})
    store.clear_cache()
    monkeypatch.setenv("TS_PROFILE", "prompt")
    monkeypatch.setenv("TS_THEME", "dark")
    assert flow.collect(Console()).tmux == "ctrl-a"


def test_one_memory_question_not_two(monkeypatch):
    """Headroom and AgentMemory used to be asked separately, which made "both
    memory systems on" a single keystroke away -- and they do the same job."""
    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "yes")
    monkeypatch.setenv("TS_APPS", "none")
    monkeypatch.setenv("TS_CC_TTS", "off")
    for backend, want in (
        ("agentmemory", ("on", "on")),
        ("headroom", ("on", "off")),
        ("none", ("on", "off")),
    ):
        monkeypatch.setenv("TS_MEMORY_BACKEND", backend)
        answers = flow.collect(Console())
        assert (answers.headroom, answers.agentmemory) == want, backend


def test_asked_counts_only_what_actually_rendered(monkeypatch):
    """It is what decides whether the review appears: a fully env-driven run has
    nothing to review and must not block on a tty nobody is watching."""
    monkeypatch.setenv("TS_PROFILE", "prompt")
    monkeypatch.setenv("TS_THEME", "dark")
    monkeypatch.setenv("TS_STARSHIP_PRESET", "terminal-stack")
    assert flow.collect(Console()).asked == 0, "every answer came from the environment"

    # ...and with the profile unanswered, it does tally. The prompt question is
    # left pinned: whether it renders depends on starship being installed.
    monkeypatch.delenv("TS_PROFILE", raising=False)
    monkeypatch.delenv("TS_THEME", raising=False)
    assert flow.collect(Console.scripted(["1", "2"])).asked > 0


def test_the_review_lists_the_answers_the_prompt_scope_pinned():
    """A review that silently omits what it decided for you is how "I didn't
    choose that" happens."""
    console = Console.scripted([])
    flow.review(console, flow.Answers(profile="prompt", starship="tokyo-night"))
    text = "\n".join(console.captured)
    assert "Scope            prompt" in text
    assert "Everything else  left alone" in text
    assert "Stack shell" not in text, "off Omarchy there is no shell choice to list"


def test_the_prompt_scope_review_lists_the_pinned_stack_shell_on_omarchy(monkeypatch):
    """The prompt scope never asks the shell question, but on Omarchy the pinned
    answer still adds a block to ~/.bashrc -- so the review has to say so."""
    monkeypatch.setattr(flow.plat, "is_omarchy", lambda: True)
    console = Console.scripted([])
    flow.review(console, flow.Answers(profile="prompt", shell="bash"))
    text = "\n".join(console.captured)
    assert "Stack shell      bash" in text


def test_quitting_the_review_returns_nothing(monkeypatch):
    console = Console.scripted(["q"])
    assert flow.confirm(console, flow.Answers(asked=3), assume_yes=False) is None
    assert any("nothing was installed" in line for line in console.captured)


def test_the_review_is_skipped_when_nothing_was_asked():
    console = Console.scripted([])
    answers = flow.Answers(asked=0)
    assert flow.confirm(console, answers, assume_yes=False) is answers
    assert any("nothing to review" in line for line in console.captured)


# ------------------------------------------------------------------ the emit


def _answers() -> flow.Answers:
    return flow.Answers(profile="full", apps=["eza", "fzf"], terminals=["wezterm-nightly"], asked=4)


def test_every_shell_variable_is_emitted_even_when_empty():
    """The callers read some of them unguarded, and `set -u` aborts on a missing
    one."""
    body = emit.to_sh(flow.Answers())
    for name, _field in emit.SHELL_NAMES:
        assert f"export {name}=" in body, name


def test_the_emitted_file_is_sourceable_under_strict_bash(tmp_path):
    from tests.shell_support import BASH

    if not BASH:
        pytest.skip("compatible bash is unavailable")
    path = tmp_path / "answers.sh"
    emit.write(path, emit.to_sh(_answers()))
    got = subprocess.run(
        [BASH, "-c", f'set -euo pipefail; . "{path}"; echo "$TS_WIZ_APPS|$TS_WIZ_PROFILE"'],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        start_new_session=True,
    )
    assert got.returncode == 0, got.stderr
    assert got.stdout.strip() == "eza fzf|full"


def test_the_emitted_variables_are_exported_not_merely_assigned():
    """`ts_agents_apply_wizard` reads them from the ENVIRONMENT of a child
    process; a bare assignment would silently turn the agent wiring off."""
    for line in emit.to_sh(_answers()).splitlines():
        if line.startswith("#"):
            continue
        assert line.startswith("export "), line


def test_a_value_that_cannot_be_emitted_safely_is_refused():
    """Better to fail than to write a file the caller will source."""
    with pytest.raises(ValueError):
        emit.to_sh(flow.Answers(leader="ctrl-—"))
    with pytest.raises(ValueError):
        emit.to_sh(flow.Answers(leader="a\nrm -rf /"))


def test_the_json_keys_are_the_ones_powershell_already_used():
    """So every `$w.X` call site in windows-bootstrap.ps1 is unchanged."""
    payload = json.loads(emit.to_json(_answers()))
    for key in ("Leader", "Theme", "Apps", "CcTts", "MemoryBackend", "StarshipPreset", "Asked"):
        assert key in payload, key
    assert isinstance(payload["Apps"], list), "an array on that side, a string in the shell one"


def test_the_emit_is_written_whole_then_renamed(tmp_path):
    """A crashed wizard cannot leave a partial file for the caller to source."""
    body = (ROOT / "tstack/wizard/emit.py").read_text(encoding="utf-8")
    assert ".replace(path)" in body
    path = tmp_path / "out.sh"
    emit.write(path, "export X=1\n")
    assert path.read_text(encoding="utf-8") == "export X=1\n"
    assert not list(tmp_path.glob("*.tmp")), "no leftover temp file"


# ------------------------------------------------------------ the invariants


def test_the_wizard_never_writes_anything():
    """It collects; the four bootstraps persist. That ordering is what keeps the
    documented invariant that answers are saved before anything that can fail."""
    for path in sorted((ROOT / "tstack/wizard").glob("*.py")):
        # CODE only. The module docstrings say "no store.set" in prose, and a
        # grep that cannot tell a rule from its statement is not a gate.
        code = [
            line
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        body = "\n".join(code)
        # The last needle is split on purpose: written whole it is matched by
        # test_every_subprocess_call_in_the_suite_has_a_timeout, which scans the
        # suite for that literal and would flag this string as a call.
        for writer in ("store.set(", "store.save(", "chezmoi_init(", "subprocess" + ".run("):
            assert writer not in body, f"{path.name} calls {writer}"


def test_the_shell_wizard_is_a_shim_now():
    """944 lines of bash and ~800 of PowerShell became one implementation. What
    is left is the hand-off, because the bootstraps are shell."""
    sh = (ROOT / "bootstrap/_wizard.sh").read_text(encoding="utf-8")
    assert len(sh.splitlines()) < 80, "the questions moved; only the hand-off stays"
    assert "main.py" in sh and "--emit sh" in sh
    # The QUESTIONS moved. The prompt primitives did not -- see
    # test_shell_symbols.py; deleting those broke six non-wizard callers.
    assert "ts_prompt_multi" not in sh and "ts_prompt_leader" not in sh

    ps = (ROOT / "bootstrap/_config.ps1").read_text(encoding="utf-8")
    for gone in ("function Read-TsMulti", "function Read-TsWizard", "function Read-TsTheme"):
        assert gone not in ps, gone


def test_the_wizard_is_in_the_registry_on_both_platforms():
    from tstack import registry

    row = registry.get("wizard")
    assert row is not None
    assert row.posix == "python" and row.windows == "python"


# ------------------------------------------------------- the app picker paths


def test_the_app_picker_offers_keeping_what_is_already_chosen(monkeypatch):
    """Defaulting to `recommended` on a re-run shrank a larger saved list,
    silently, on Enter. An existing selection has to be offered AND be the
    default."""
    monkeypatch.setattr(store, "chezmoi_data", lambda: {"apps": "eza fzf bat"})
    store.clear_cache()
    monkeypatch.setenv("TS_PROFILE", "shell")
    monkeypatch.setenv("TS_STARSHIP_PRESET", "terminal-stack")
    monkeypatch.setenv("TS_THEME", "dark")
    monkeypatch.setenv("TS_LEADER", "ctrl-space")
    monkeypatch.setenv("TS_ATUIN", "off")
    monkeypatch.setenv("TS_WEZ_MUX", "off")
    monkeypatch.setenv("TS_WEZ_RESTORE", "off")
    console = Console.scripted([""])  # Enter takes the default: keep
    answers = flow.collect(console)
    assert answers.apps == ["eza", "fzf", "bat"]
    assert any("keep this machine's current selection" in line for line in console.captured)


def test_the_app_picker_whole_set_answers(monkeypatch):
    from tstack import apps as catalog

    monkeypatch.setenv("TS_PROFILE", "shell")
    ask = flow.Asker(Console.scripted(["all"]))
    everything = flow._apps(ask, catalog.DEVELOPER)
    assert len(everything) > 40

    ask = flow.Asker(Console.scripted(["none"]))
    assert flow._apps(ask, catalog.DEVELOPER) == []

    ask = flow.Asker(Console.scripted(["recommended"]))
    assert set(flow._apps(ask, catalog.SYSADMIN)) == {
        a
        for a in catalog.sysadmin()
        if catalog.installable(a, __import__("tstack.platform", fromlist=["kind"]).kind())
    }


def test_choosing_groups_selects_their_members():
    from tstack import apps as catalog

    # "groups", then tick only `search`, then Enter.
    groups = [g for g in catalog.groups() if catalog.in_group(g)]
    index = groups.index("search") + 1
    ask = flow.Asker(Console.scripted(["groups", "n", str(index), ""]))
    chosen = flow._apps(ask, catalog.DEVELOPER)
    assert set(chosen) == {a.id for a in catalog.in_group("search")}


def test_choosing_individual_tools_walks_group_by_group():
    """Thirty consecutive Y/n prompts is a lot to sit through; the walk is a
    tick-list per group instead."""
    from tstack import apps as catalog

    # "customize", then clear and accept each group in turn.
    script = ["customize"] + ["n", ""] * (len(catalog.groups()) + 2)
    ask = flow.Asker(Console.scripted(script))
    assert flow._apps(ask, catalog.DEVELOPER) == []


def test_an_empty_catalog_says_so_rather_than_silently_offering_nothing(monkeypatch):
    """ "recommended installed nothing" is the silently-dropped-tool failure this
    repo keeps being bitten by."""
    from tstack import apps as catalog

    monkeypatch.setattr(catalog, "catalog", lambda: ())
    console = Console.scripted([])
    assert flow._apps(flow.Asker(console), catalog.DEVELOPER) == []
    assert any("catalog is empty" in line for line in console.captured)


# --------------------------------------------------------------- voice, agents


def test_a_custom_chord_typed_as_a_symbol_is_stored_by_name():
    r"""`ctrl-\` is the natural way to answer, and unstorable as typed.

    chezmoi.toml is written `key = "<value>"` unescaped, so a backslash corrupts
    it; .wezterm.lua emits `key = '<value>'`, where a backslash escapes the
    closing quote and WezTerm dies at startup with `'}' expected near 'CTRL'`.
    Windows hit the second -- its store is JSON, so the chord saved fine and only
    the terminal broke, pointing at a line nobody wrote.
    """
    assert flow._chord(Console.scripted([]), "ctrl-\\") == "ctrl-backslash"
    assert flow._chord(Console.scripted([]), "ctrl-\\") == "ctrl-backslash"
    assert flow._chord(Console.scripted([]), "alt- ") == "alt-space"
    # Already-safe answers are passed through untouched.
    for chord in ("ctrl-x", "alt-space", "ctrl-backslash", "super-k"):
        assert flow._chord(Console.scripted([]), chord) == chord


def test_an_unstorable_chord_is_re_asked_not_silently_kept():
    # A single quote closes the Lua string exactly as a backslash does, and has
    # no phys: name to be spelled with -- so it is refused rather than mangled.
    console = Console.scripted(["ctrl-a"])
    assert flow._chord(console, "ctrl-'") == "ctrl-a"
    assert any("quote" in line for line in console.captured)

    # A double quote is what the store itself refuses; same treatment.
    console = Console.scripted(["ctrl-b"])
    assert flow._chord(console, 'ctrl-"') == "ctrl-b"

    # Nobody there to re-ask, or an empty answer: the documented default.
    assert flow._chord(Console.scripted([]), "ctrl-'") == "ctrl-backslash"
    assert flow._chord(Console.scripted([]), "") == "ctrl-backslash"


def test_the_voice_follow_ups_only_appear_once_voice_is_on(monkeypatch):
    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "no")
    monkeypatch.setenv("TS_APPS", "none")
    monkeypatch.setenv("TS_CC_TTS", "off")
    assert flow.collect(Console()).cc_tts_message == "template"

    monkeypatch.setenv("TS_CC_TTS", "on")
    monkeypatch.setenv("TS_CC_TTS_MESSAGE", "hook")
    answers = flow.collect(Console())
    assert answers.cc_tts == "on" and answers.cc_tts_message == "hook"


def test_the_tray_daemon_is_asked_wherever_there_is_a_windows_side(monkeypatch):
    """The port asked this on WSL only.

    A native Windows install therefore pinned ccTtsDaemon off without ever
    showing the question, and windows-bootstrap installed the built EXE with
    -NoStart -NoAutostart: the user answered "yes" to agent voice and got no
    tray icon, no autostart, and nothing in the review to explain why.
    """
    from tstack import platform as tsplat

    # Every other question pinned, so the scripted answer can only be consumed
    # by the one under test.
    for name, value in {
        "TS_PROFILE": "full",
        "TS_DEVELOPMENT": "no",
        "TS_APPS": "none",
        "TS_THEME": "dark",
        "TS_LEADER": "ctrl-space",
        "TS_TMUX": "ctrl-b",
        "TS_STARSHIP_PRESET": "terminal-stack",
        "TS_TERMINALS": "none",
        "TS_WEZ_MUX": "off",
        "TS_WEZ_RESTORE": "off",
        "TS_ATUIN": "off",
        "TS_HERDR": "off",
        "TS_SSH_SERVER": "off",
        "TS_MEMORY_BACKEND": "none",
        "TS_CAVEMAN": "off",
        "TS_CC_TTS": "on",
        "TS_CC_TTS_MESSAGE": "self",
    }.items():
        monkeypatch.setenv(name, value)

    for kind in (tsplat.WSL, tsplat.WINDOWS):
        monkeypatch.setattr(tsplat, "kind", lambda k=kind: k)
        console = Console.scripted(["2"])
        assert flow.collect(console).cc_tts_daemon == "on", f"{kind} has a tray"
        assert any("tray daemon" in line for line in console.captured)

    # macOS and native Linux cannot run it -- the daemon is a Windows EXE.
    for kind in (tsplat.MACOS, tsplat.LINUX):
        monkeypatch.setattr(tsplat, "kind", lambda k=kind: k)
        console = Console.scripted([])
        assert flow.collect(console).cc_tts_daemon == "off", f"{kind} has no tray"
        assert not any("tray daemon" in line for line in console.captured)


# --------------------------------------------------------------- the services
# This question is the only one in the wizard that pulls gigabytes and starts
# long-lived processes, so most of these are about when it must NOT fire.


def _full_run(monkeypatch, **over):
    """Every other question pinned, so a scripted answer can only be consumed by
    the one under test."""
    pinned = {
        "TS_PROFILE": "full",
        "TS_DEVELOPMENT": "yes",
        "TS_APPS": "none",
        "TS_THEME": "dark",
        "TS_LEADER": "ctrl-space",
        "TS_TMUX": "ctrl-b",
        "TS_STARSHIP_PRESET": "terminal-stack",
        "TS_TERMINALS": "none",
        "TS_WEZ_MUX": "off",
        "TS_WEZ_RESTORE": "off",
        "TS_ATUIN": "off",
        "TS_HERDR": "off",
        "TS_SSH_SERVER": "off",
        "TS_CC_TTS": "off",
        "TS_CAVEMAN": "off",
        "TS_HEADROOM_CURSOR": "mcp",
        "TS_MEMORY_BACKEND": "agentmemory",
        "TS_STACK_DOCKER_PROBE": "native",
        "TS_STACK_ENGINE_UP": "1",
    }
    pinned.update(over)
    for name, value in pinned.items():
        monkeypatch.setenv(name, value)


def test_starting_the_services_defaults_to_no(monkeypatch):
    """1-2 GB and twenty minutes is not something to take by pressing Enter."""
    _full_run(monkeypatch)
    console = Console.scripted([""])
    assert flow.collect(console).services == "off"
    assert any("Start the local services" in line for line in console.captured)


def test_the_services_answer_is_off_with_nobody_to_ask(monkeypatch):
    """The single most important test here.

    `prompts.choice` takes the default when the console is not interactive, so
    the default IS what a CI box and a parity container get. This is what stands
    between `tests/parity/run.sh bootstrap` and a multi-gigabyte pull.
    """
    _full_run(monkeypatch)
    assert flow.collect(Console()).services == "off"


def test_assume_yes_is_not_consent_to_pull_images(monkeypatch):
    """TS_ASSUME_YES means "take every default", and the default here is off.

    It is also passed to every parity container by tests/parity/run.sh, so
    reading it as consent would have an unattended install reach the network and
    start containers in CI. Same rule, and the same reason, as the Textual
    install offer in tstack/commands/ui.py.
    """
    _full_run(monkeypatch)
    monkeypatch.setenv("TS_ASSUME_YES", "1")
    assert flow.collect(Console()).services == "off"


def test_ts_services_skips_the_question(monkeypatch):
    _full_run(monkeypatch, TS_SERVICES="on")
    console = Console.scripted([])
    answers = flow.collect(console)
    assert answers.services == "on"
    assert not any("Start the local services" in line for line in console.captured)


def test_the_services_question_is_skipped_when_no_stack_is_enabled(monkeypatch):
    """ "Neither" turns off both the proxy and the memory, so there is nothing to
    start and nothing to ask about."""
    _full_run(monkeypatch, TS_MEMORY_BACKEND="off")
    console = Console.scripted([])
    answers = flow.collect(console)
    assert answers.headroom == "off" and answers.agentmemory == "off"
    assert answers.services == "off"
    assert not any("Start the local services" in line for line in console.captured)


def test_compression_only_is_still_asked(monkeypatch):
    """The gate is "is any stack enabled", NOT "was a backend chosen".

    "Headroom compresses only" is backend `none` with headroomEnabled=on, and
    there is a real container to start -- gating on the backend would leave a
    compression-only user's proxy permanently down.
    """
    _full_run(monkeypatch, TS_MEMORY_BACKEND="none")
    console = Console.scripted(["2"])
    answers = flow.collect(console)
    assert answers.memory_backend == "none" and answers.headroom == "on"
    assert answers.services == "on", "there is a proxy to start"


def test_a_headless_host_is_never_asked_about_the_services(monkeypatch):
    _full_run(monkeypatch)
    monkeypatch.setenv("TS_HEADLESS_RESOLVED", "1")
    console = Console.scripted([])
    assert flow.collect(console).services == "off"
    assert not any("Start the local services" in line for line in console.captured)


def test_the_services_question_reports_the_engine_it_probed(monkeypatch):
    """Probed, not guessed -- but note the deviation this one makes on purpose:
    the probe changes the REPORT and never the DEFAULT. A healthy engine does not
    make a 1-2 GB download cheaper."""
    from tstack import engine

    _full_run(monkeypatch, TS_STACK_DOCKER_PROBE=engine.ABSENT)
    monkeypatch.delenv("TS_STACK_ENGINE_UP", raising=False)
    console = Console.scripted([""])
    assert flow.collect(console).services == "off"
    assert any("no container engine found" in line for line in console.captured)

    # And when it IS healthy, the default is still off.
    _full_run(monkeypatch)
    console = Console.scripted([""])
    assert flow.collect(console).services == "off"
    assert any("docker: reachable" in line for line in console.captured)


def test_a_denied_engine_is_reported_through_the_one_advice_function(monkeypatch):
    """Omarchy declines the docker group deliberately, so the wizard must not
    tell an Omarchy user to `usermod`. Routing through engine_advice rather than
    growing a second copy is what makes that true here for free."""
    from tstack import engine
    from tstack import platform as tsplat

    _full_run(monkeypatch, TS_STACK_DOCKER_PROBE=engine.DENIED)
    monkeypatch.setattr(tsplat, "is_omarchy", lambda: True)
    console = Console.scripted([""])
    flow.collect(console)
    rendered = "\n".join(console.captured)
    assert "omarchy-setup-security-sudoless-docker" in rendered
    assert "usermod" not in rendered


def test_the_cursor_mode_is_only_asked_when_headroom_is_on(monkeypatch):
    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "yes")
    monkeypatch.setenv("TS_APPS", "none")
    monkeypatch.setenv("TS_CC_TTS", "off")
    monkeypatch.setenv("TS_MEMORY_BACKEND", "off")
    monkeypatch.setenv("TS_CAVEMAN", "off")
    answers = flow.collect(Console())
    assert answers.headroom == "off"
    assert answers.headroom_cursor == "mcp", "the default, unasked"


def test_the_full_review_lists_every_answer():
    console = Console.scripted([])
    flow.review(console, flow.Answers(profile="full", apps=["eza"], terminals=["ghostty"]))
    text = "\n".join(console.captured)
    for label in (
        "For development",
        "Leader",
        "Theme",
        "Terminals",
        "WezTerm mux",
        "Session restore",
        "atuin",
        "tmux prefix",
        "Apps",
        "Agent voice",
        "Headroom",
        "Caveman",
        "Memory backend",
    ):
        assert label in text, label


def test_editing_at_the_review_asks_again():
    """`e` must re-run the questions, not fall through to the install. In the
    PowerShell version a `switch` made `continue` bind to the switch rather than
    the loop, which did exactly that."""
    console = Console.scripted(["e", "1", "2", ""])
    answers = flow.confirm(console, flow.Answers(asked=1, profile="full"), assume_yes=False)
    assert answers is not None
    assert answers.profile == "prompt", "the second pass replaced the first"


def test_an_unrecognised_review_answer_re_asks_rather_than_proceeding():
    console = Console.scripted(["maybe", ""])
    answers = flow.confirm(console, flow.Answers(asked=1), assume_yes=False)
    assert answers is not None
    assert any("is not one of the choices" in line for line in console.captured)


# ------------------------------------------------------------------- headless


def test_headless_detection(monkeypatch):
    from tstack import platform as tsplat

    monkeypatch.delenv("TS_HEADLESS_RESOLVED", raising=False)
    for kind in (tsplat.WSL, tsplat.WINDOWS, tsplat.MACOS):
        monkeypatch.setattr(tsplat, "kind", lambda k=kind: k)
        assert not flow.headless(), f"{kind} drives a GUI"

    monkeypatch.setattr(tsplat, "kind", lambda: tsplat.LINUX)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("SSH_CONNECTION", "1.2.3.4 22 5.6.7.8 22")
    assert flow.headless(), "an SSH session has no local display"

    monkeypatch.setenv("DISPLAY", ":0")
    assert not flow.headless(), "an explicit display wins"


def test_the_suite_does_not_inherit_the_developers_ssh_session(monkeypatch):
    """The regression this fixture exists for.

    `flow.headless()` returns True for any ssh session, `bare` follows it, and
    `_agents` short-circuits to unattended defaults -- so running the suite over
    ssh changed four answers with nothing in the failure to say why. CI and the
    parity containers never see it, which is the worst shape for this kind of
    bug: green everywhere it is watched.
    """
    import os

    for name in AMBIENT:
        assert name not in os.environ, f"{name} leaked into the suite"
    assert not flow.headless(), "the suite must start from a non-headless machine"


def test_an_explicitly_resolved_headless_answer_wins(monkeypatch):
    """The caller may have ASKED. Recomputing here made an explicit override
    silently ineffective, which is the kind that looks like it worked."""
    monkeypatch.setenv("TS_HEADLESS_RESOLVED", "1")
    assert flow.headless()
    monkeypatch.setenv("TS_HEADLESS_RESOLVED", "0")
    assert not flow.headless()


def test_the_console_survives_a_terminal_it_cannot_open(monkeypatch):
    """A container, a CI runner and `curl | bash` all land here."""
    import builtins

    real = builtins.open

    def refuse(path, *a, **k):
        if str(path) in ("/dev/tty", "CONIN$", "CONOUT$"):
            raise OSError("no controlling terminal")
        return real(path, *a, **k)

    monkeypatch.setattr(builtins, "open", refuse)
    console = Console._unguarded_open()  # conftest guards Console.open itself
    assert not console.interactive
    console.close()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX ptys only")
def test_the_console_opens_a_real_terminal_and_is_interactive():
    """A tty is not seekable. Opening it `r+` in text mode raised
    UnsupportedOperation (an OSError), so every POSIX install fell through to
    the silent non-interactive console: no menu, no questions, all defaults."""
    import os

    master, slave = os.openpty()
    try:
        console = Console.open(os.ttyname(slave))
        assert console.interactive
        os.write(master, b"2\n")
        assert console.ask("q: ") == "2"
        console.say("menu line")
        seen = b""
        while b"menu line" not in seen:  # the pty echoes the prompt and the answer first
            seen += os.read(master, 1024)
        console.close()
    finally:
        os.close(master)
        os.close(slave)


def test_a_console_write_that_fails_does_not_take_the_wizard_down(tmp_path):
    """A terminal can go away mid-run. Losing the menu is survivable; a
    traceback out of an installer is not."""
    handle = (tmp_path / "tty").open("w")
    console = Console(reader=None, writer=handle)
    handle.close()
    # A CLOSED handle raises ValueError, not OSError -- which is why suppressing
    # only OSError was not enough and this test exists.
    console.say("into the void")
    assert console.ask("q: ") is None
    console.close()


# ------------------------------------------------------------- the entry point


def _no_terminal(monkeypatch, cmd):
    """Never the real terminal. On Windows Console.open() gets CONIN$ whenever a
    console is attached, which turns on the arrow-key review: a quit stub on
    `confirm` is never reached and an unstubbed review waits for a key forever.
    A CI runner has no console, so only a local run saw it."""
    monkeypatch.setattr(cmd.Console, "open", classmethod(lambda cls, tty="/dev/tty": cls()))


def _cmd(argv, monkeypatch, answers=None, quit_it=False):
    """Run the command with the questions stubbed out."""
    from tstack.commands import wizard as cmd

    _no_terminal(monkeypatch, cmd)
    monkeypatch.setattr(
        cmd.flow,
        "collect",
        lambda console, ask_terminals=False, ask=None: answers or flow.Answers(),
    )
    monkeypatch.setattr(
        cmd.flow, "collect_apps", lambda console, ask=None: answers or flow.Answers()
    )
    monkeypatch.setattr(cmd.flow, "review", lambda console, a: None)
    monkeypatch.setattr(
        cmd.flow, "confirm", lambda console, a, assume_yes, **kw: None if quit_it else a
    )
    return cmd.main(argv)


def test_the_command_rejects_bad_arguments(monkeypatch, capsys):
    assert _cmd(["--emit"], monkeypatch) == 2
    assert "takes sh or json" in capsys.readouterr().err
    assert _cmd(["--emit", "toml"], monkeypatch) == 2
    assert _cmd(["--out"], monkeypatch) == 2
    assert "needs a path" in capsys.readouterr().err
    assert _cmd(["--only", "leader"], monkeypatch) == 2
    assert _cmd(["--nonsense"], monkeypatch) == 2
    assert "unknown option" in capsys.readouterr().err


def test_emitting_without_a_destination_is_a_usage_error(monkeypatch, capsys):
    """Silently discarding the answers would look like it worked."""
    assert _cmd(["--emit", "sh"], monkeypatch) == 2
    assert "needs --out" in capsys.readouterr().err


def test_quitting_at_the_review_exits_three(monkeypatch, tmp_path):
    """Each caller already handles 3 as cancelled, and it has to be
    distinguishable from a failure."""
    out = tmp_path / "a.sh"
    assert _cmd(["--emit", "sh", "--out", str(out)], monkeypatch, quit_it=True) == 3
    assert not out.exists(), "a quit writes nothing"


def test_help_and_a_plain_run(monkeypatch, capsys):
    from tstack.commands import wizard as cmd

    assert cmd.main(["-h"]) == 0
    assert "tstack wizard -" in capsys.readouterr().out
    # No --emit is a dry run: it collects, reviews and writes nothing.
    assert _cmd([], monkeypatch) == 0


def test_only_apps_skips_the_review_entirely(monkeypatch, tmp_path):
    """The caller asked for the picker, not the questionnaire."""
    from tstack.commands import wizard as cmd

    reviewed: list[int] = []
    _no_terminal(monkeypatch, cmd)
    monkeypatch.setattr(
        cmd.flow, "collect_apps", lambda console, ask=None: flow.Answers(apps=["eza"])
    )
    monkeypatch.setattr(cmd.flow, "confirm", lambda *a, **k: reviewed.append(1))
    out = tmp_path / "a.sh"
    assert cmd.main(["--only", "apps", "--emit", "sh", "--out", str(out)]) == 0
    assert reviewed == [], "no review for a single question"
    assert "export TS_WIZ_APPS=eza\n" in out.read_text(encoding="utf-8")


def test_an_unwritable_destination_is_reported_not_swallowed(monkeypatch, tmp_path, capsys):
    assert _cmd(["--emit", "sh", "--out", str(tmp_path / "no" / "such" / "a.sh")], monkeypatch) == 1
    assert "could not write" in capsys.readouterr().err


def test_no_review_skips_the_confirm_loop(monkeypatch, tmp_path):
    from tstack.commands import wizard as cmd

    _no_terminal(monkeypatch, cmd)
    confirmed: list[int] = []
    monkeypatch.setattr(
        cmd.flow, "collect", lambda c, ask_terminals=False, ask=None: flow.Answers()
    )
    monkeypatch.setattr(cmd.flow, "review", lambda c, a: None)
    monkeypatch.setattr(cmd.flow, "confirm", lambda *a, **k: confirmed.append(1))
    assert cmd.main(["--no-review"]) == 0
    assert confirmed == []


def test_every_variable_the_bootstraps_read_is_emitted():
    """The contract between the wizard and its four callers, checked rather than
    remembered.

    The callers read several of these UNGUARDED, and every bootstrap runs
    `set -euo pipefail` -- so a name they read and the wizard stopped emitting is
    not a wrong answer, it is an aborted install. This is the whole reason
    `to_sh` emits all of them unconditionally, empty where there is no value.
    """
    import re

    read: set[str] = set()
    for path in sorted((ROOT / "bootstrap").glob("*.sh")):
        read |= set(re.findall(r"TS_WIZ_[A-Z_]+", path.read_text(encoding="utf-8")))
    emitted = {name for name, _field in emit.SHELL_NAMES}
    # Set by the shim to ask FOR the terminal question; never an answer.
    read.discard("TS_WIZ_ASK_TERMINALS")

    missing = sorted(read - emitted)
    assert not missing, f"read by a bootstrap but never emitted: {missing}"


def test_the_powershell_bootstrap_reads_only_keys_the_json_carries():
    """Same contract on the other side. A `$w.X` that is not in the payload is
    `$null`, which PowerShell will happily pass to a setter."""
    import re

    body = (ROOT / "bootstrap/windows-bootstrap.ps1").read_text(encoding="utf-8")
    used = set(re.findall(r"\$w(?:izard)?\.([A-Za-z]+)", body))
    carried = {name for name, _field in emit.JSON_NAMES}
    missing = sorted(used - carried)
    assert not missing, f"windows-bootstrap.ps1 reads {missing}, which the JSON does not carry"


# ------------------------------------------------------------- probe, do not guess


def test_the_voice_question_defaults_from_what_can_actually_speak(monkeypatch):
    """Offering voice where nothing can speak promises silence; defaulting it
    off on a Mac ignores that `say` is a floor which cannot be missing. The bash
    wizard probed and printed a report, and dropping that in the port was a
    regression, not a simplification.
    """
    from tstack.wizard import probes

    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "yes")
    monkeypatch.setenv("TS_APPS", "none")
    monkeypatch.setenv("TS_MEMORY_BACKEND", "none")
    monkeypatch.setenv("TS_CAVEMAN", "off")
    monkeypatch.setenv("TS_HEADROOM_CURSOR", "mcp")

    monkeypatch.setattr(probes, "voice", lambda: ("off", ["    kokoro: not reachable"]))
    console = Console.scripted([""])
    assert flow.collect(console).cc_tts == "off"
    assert any("not reachable" in line for line in console.captured), "the report is shown"

    monkeypatch.setattr(probes, "voice", lambda: ("on", ["    say: always available on macOS"]))
    console = Console.scripted([""])
    assert flow.collect(console).cc_tts == "on", "Enter takes the PROBED default"


def test_the_memory_question_reports_what_is_running(monkeypatch):
    """A blind on/off question happily wired a machine to a service that was not
    running, and the failure showed up much later as an agent that silently
    retrieved nothing."""
    from tstack.wizard import probes

    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "yes")
    monkeypatch.setenv("TS_APPS", "none")
    monkeypatch.setenv("TS_CC_TTS", "off")
    monkeypatch.setenv("TS_CAVEMAN", "off")
    monkeypatch.setenv("TS_HEADROOM_CURSOR", "mcp")
    monkeypatch.setattr(probes, "agentmemory", lambda: (False, "  AgentMemory: not reachable"))
    monkeypatch.setattr(probes, "headroom", lambda: (True, "  Headroom: ready"))

    console = Console.scripted([""])
    flow.collect(console)
    rendered = "\n".join(console.captured)
    assert "AgentMemory: not reachable" in rendered
    assert "Headroom: ready" in rendered


def test_the_pre_merge_booleans_are_honoured_not_ignored(monkeypatch):
    """An unattended install written before the two toggles became one question
    only knew TS_AGENTMEMORY/TS_HEADROOM. Ignoring them would land it on a
    combination this menu will not offer."""
    monkeypatch.setenv("TS_PROFILE", "full")
    monkeypatch.setenv("TS_DEVELOPMENT", "yes")
    monkeypatch.setenv("TS_APPS", "none")
    monkeypatch.setenv("TS_CC_TTS", "off")
    monkeypatch.setenv("TS_CAVEMAN", "off")
    monkeypatch.setenv("TS_HEADROOM_CURSOR", "mcp")

    monkeypatch.setenv("TS_AGENTMEMORY", "on")
    assert flow.collect(Console()).memory_backend == "agentmemory"

    monkeypatch.setenv("TS_AGENTMEMORY", "off")
    assert flow.collect(Console()).memory_backend == "none"


def test_answering_is_the_test_never_a_2xx():
    """AgentMemory returns 404 on `/` and 401 on its health endpoint; both prove
    a server is listening. `curl -fsS` treats either as failure, which is why it
    once reported the service down while it was up and serving."""
    body = (ROOT / "tstack/wizard/probes.py").read_text(encoding="utf-8")
    # An HTTP error IS an answer: status() returns its code, and answers() is
    # "status != 0". (The old text gate looked for `return True` in an except.)
    assert "except urllib.error.HTTPError as exc:\n        return int(exc.code)" in body
    assert "return status(url, timeout, headers) != 0" in body
    # ...and the STRICT form is used only where the endpoint is a real readiness
    # check, which is Headroom's /readyz.
    strict = body[body.index("def headroom(") :]
    assert "/readyz" in strict and "200 <= response.status" in strict


def test_a_probe_that_cannot_reach_anything_is_not_an_error(monkeypatch):
    from tstack.wizard import probes

    def refuse(*a, **k):
        raise probes.urllib.error.URLError("refused")

    monkeypatch.setattr(probes.urllib.request, "urlopen", refuse)
    assert probes.agentmemory()[0] is False
    assert probes.headroom()[0] is False
    best, lines = probes.voice()
    assert best in ("on", "off") and lines


def test_ts_assume_yes_works_on_the_direct_path_too(monkeypatch, tmp_path):
    """Documented as "takes every default without prompting". The shim passes
    --assume-yes when it is set, so reading it only there made the variable work
    on the one path nobody types."""
    from tstack.commands import wizard as cmd

    seen: list[bool] = []
    _no_terminal(monkeypatch, cmd)
    monkeypatch.setattr(
        cmd.flow, "collect", lambda c, ask_terminals=False, ask=None: flow.Answers(asked=3)
    )
    monkeypatch.setattr(
        cmd.flow, "confirm", lambda c, a, assume_yes, **kw: (seen.append(assume_yes), a)[1]
    )
    monkeypatch.delenv("TS_ASSUME_YES", raising=False)
    cmd.main([])
    assert seen == [False]

    seen.clear()
    monkeypatch.setenv("TS_ASSUME_YES", "1")
    cmd.main([])
    assert seen == [True]

    # An explicit falsey value must not turn it on.
    seen.clear()
    monkeypatch.setenv("TS_ASSUME_YES", "0")
    cmd.main([])
    assert seen == [False]


def test_config_agents_repair_reaches_the_command_that_does_it(monkeypatch):
    """`repair` and `uninstall` used to answer "not ported yet; use the shell" --
    a dead end the moment `config` stopped being the shell on POSIX."""
    from tstack.commands import agents as agents_cmd
    from tstack.commands import config as config_cmd

    calls: list[list[str]] = []
    monkeypatch.setattr(agents_cmd, "main", lambda argv: (calls.append(argv), 0)[1])
    # `on` now SAVES after the wiring succeeds; this test is about the routing,
    # and on a Windows runner the save would want a %LOCALAPPDATA% mirror.
    monkeypatch.setattr(config_cmd.store, "set", lambda key, value: None)
    monkeypatch.setattr(config_cmd, "_apply", lambda out, dry: 0)
    assert config_cmd.main(["agents", "headroom", "repair"]) == 0
    assert calls == [["headroom", "repair"]]

    calls.clear()
    assert config_cmd.main(["agents", "headroom", "on", "byok"]) == 0
    assert calls == [["headroom", "on", "byok"]], "the Cursor mode is a third argument"


# ------------------------------------------------------------- stack shell


class _ShellAsker:
    """Records the one question `_shell` may ask, and answers with its default."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def choose(self, title, options, default, intro=""):
        self.asked.append(title)
        return default


def test_the_shell_question_is_asked_on_omarchy_and_defaults_to_bash(monkeypatch):
    monkeypatch.setattr(flow.plat, "is_omarchy", lambda: True)
    ask = _ShellAsker()
    assert flow._shell(ask) == "bash"
    assert len(ask.asked) == 1


def test_the_shell_question_is_never_asked_off_omarchy(monkeypatch):
    """Everywhere else the stack is zsh and there is nothing to choose."""
    monkeypatch.setattr(flow.plat, "is_omarchy", lambda: False)
    monkeypatch.setenv("TS_SHELL", "bash")
    ask = _ShellAsker()
    assert flow._shell(ask) == "zsh"
    assert ask.asked == []


def test_a_saved_shell_survives_a_re_run(monkeypatch):
    """Same trap as the tmux prefix: a re-run must default to what was chosen."""
    monkeypatch.setattr(flow.plat, "is_omarchy", lambda: True)
    monkeypatch.setattr(store, "chezmoi_data", lambda: {"stackShell": "zsh"})
    store.clear_cache()
    assert flow._shell(_ShellAsker()) == "zsh"


def test_ts_shell_skips_the_question(monkeypatch):
    monkeypatch.setattr(flow.plat, "is_omarchy", lambda: True)
    monkeypatch.setenv("TS_SHELL", "zsh")
    ask = _ShellAsker()
    assert flow._shell(ask) == "zsh"
    assert ask.asked == []


def test_the_shell_answer_is_emitted(tmp_path):
    names = dict(emit.SHELL_NAMES)
    assert names["TS_WIZ_SHELL"] == "shell"
    assert dict(emit.JSON_NAMES)["StackShell"] == "shell"


class _TickSpy:
    """Records what a tick question pre-ticks and answers with exactly that."""

    def __init__(self) -> None:
        self.preticked: list[str] = []

    def tick(self, title, options, preticked, intro="", exclusive=(), presets=None):
        self.preticked = list(preticked)
        return list(preticked)


@pytest.mark.parametrize(
    ("arch", "installed", "default"),
    [
        (False, "none", ["wezterm-nightly"]),
        # Arch packages only stable; nightly is an AUR source build.
        (True, "none", ["wezterm-stable"]),
        (True, "stable", ["wezterm-stable"]),
        # extra/wezterm conflicts with wezterm-git: never default onto it.
        (True, "nightly", ["wezterm-nightly"]),
    ],
)
def test_the_terminal_default_follows_arch_and_an_installed_wezterm_git(
    monkeypatch, arch, installed, default
):
    from tstack.commands import wezterm as wez

    monkeypatch.delenv("TS_TERMINALS", raising=False)
    monkeypatch.delenv("TS_WEZTERM", raising=False)
    monkeypatch.setattr(flow.plat, "is_arch", lambda: arch)
    monkeypatch.setattr(flow.plat, "kind", lambda: flow.plat.LINUX)
    monkeypatch.setattr(wez, "channel", lambda: installed)
    spy = _TickSpy()
    assert flow._terminals(spy) == default  # type: ignore[arg-type]
    assert spy.preticked == default
