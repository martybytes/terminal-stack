"""The dashboard page is a constant, so the things it depends on can be asserted cheaply."""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ttsd.webui import PAGE


def test_the_page_is_self_contained():
    """No CDN, no external font, no remote anything: the daemon serves this offline."""
    remote = re.findall(r"""(?:src|href)\s*=\s*["']https?://[^"']+""", PAGE)
    assert remote == [], remote
    assert "cdn" not in PAGE.lower()


def test_every_element_the_script_touches_exists():
    """A renamed id would fail silently in the browser; catch it here instead."""
    referenced = set(re.findall(r"""\$\(['"]([\w-]+)['"]\)""", PAGE))
    declared = set(re.findall(r'''id="([\w-]+)"''', PAGE))
    missing = sorted(referenced - declared)
    assert missing == [], missing


def test_it_talks_only_to_routes_the_server_serves():
    from ttsd import server

    source = Path(server.__file__).read_text(encoding="utf-8")
    for path in sorted(set(re.findall(r"""['"](/v1/[\w/]+)""", PAGE))):
        assert path in source, f"the page calls {path} but the server never mentions it"


def test_the_empty_timeline_does_not_claim_all_is_well():
    """history fails open and returns [], so an empty result is ambiguous by design."""
    assert "history database is unreadable" in PAGE


def test_every_tab_is_present():
    for tab in ("status", "voices", "projects", "timeline", "log", "settings"):
        assert f'data-tab="{tab}"' in PAGE


def test_audition_plays_in_the_page_not_through_the_daemon_queue():
    """/v1/speak answers before the audio ends, so a run of samples through it would talk
    over itself. The page fetches audio and waits for each sample's `ended`."""
    assert "/v1/voices/sample" in PAGE and "onended" in PAGE


def test_the_page_has_no_triple_quote_and_parses_as_one_literal():
    import ast

    from ttsd import webui

    tree = ast.parse(Path(webui.__file__).read_text(encoding="utf-8"))
    assigns = [n for n in tree.body if isinstance(n, ast.Assign)
               and getattr(n.targets[0], "id", "") == "PAGE"]
    assert len(assigns) == 1 and PAGE.rstrip().endswith("</html>")
