"""A question is read as its first whole sentence, never cut at maxChars.

Before this, 120 characters minus the "Claude. <project>: I have a question for you."
lead-in left about 70 for the question itself, and the voice stopped mid-thought:
"Where should the Claude org settings tracker live? It's a SOC 2..."
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ttsd import playback
from ttsd.events import P0_INTERACTIVE, Event
from ttsd.registry import Registry
from ttsd.summarize import Summarizer, _first_sentence


class DictCfg:
    def __init__(self, data=None) -> None:
        self.data = data or {}

    def get(self, dotted, default=None):
        node = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


def question(override: str, project: str = "doc_soc2") -> Event:
    return Event(source="claude", event="question", state="question",
                 session_key="claude:q1", project_name=project, text="",
                 override=override)


def spoken(override: str, **cfg) -> str:
    return Summarizer(DictCfg({"maxChars": 120, **cfg})).line_for_batch(
        [question(override)], Registry())


def test_the_question_event_is_interactive():
    assert question("x").priority == P0_INTERACTIVE


def test_a_long_question_is_read_whole_past_max_chars():
    q = ("Where should the Claude org settings tracker live so the SOC 2 auditors "
         "can find it without asking? It's a SOC 2 control record.")
    line = spoken(q)
    assert len(line) > 120
    assert line.endswith("can find it without asking?")
    assert "…" not in line


def test_only_the_first_sentence_is_read():
    line = spoken("Which database should I use? Postgres is already running here.")
    assert line.endswith("Which database should I use?")
    assert "Postgres" not in line


def test_a_sentence_without_an_end_is_capped_by_words_not_characters():
    wall = " ".join(f"word{i}" for i in range(60))
    out = _first_sentence(wall)
    assert out.endswith("…")
    assert len(out.rstrip("…").split()) == 30


def test_a_question_without_text_still_respects_max_chars():
    line = Summarizer(DictCfg({"maxChars": 40})).line_for_batch(
        [question("", project="a-very-long-project-name-that-runs-on")], Registry())
    assert len(line) <= 40


def test_preload_imports_what_play_needs(monkeypatch):
    seen = []
    monkeypatch.setattr("importlib.import_module", lambda name: seen.append(name))
    assert playback.preload() == []
    assert seen == list(playback.PRELOAD)
    assert "winrt.windows.media.playback" in seen


def test_preload_reports_a_missing_module_without_raising(monkeypatch):
    def boom(name):
        raise ModuleNotFoundError(f"No module named {name!r}")

    monkeypatch.setattr("importlib.import_module", boom)
    assert playback.preload() == list(playback.PRELOAD)


def test_preload_never_touches_comtypes():
    # The ducking thread relies on comtypes initializing COM on the thread that
    # imports it first; importing it at daemon start would move that to the main thread.
    assert not any(m.startswith(("comtypes", "pycaw")) for m in playback.PRELOAD)
