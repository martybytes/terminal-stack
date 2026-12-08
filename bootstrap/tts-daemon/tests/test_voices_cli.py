"""`terminal-stack-tts.exe voices`: Kokoro's English voices, listed and resolved."""

import pytest
from ttsd import voices

LIVE = ["af_heart", "af_v0bella", "am_adam", "bf_emma", "bm_george", "bm_v0lewis",
        "ef_dora", "jf_alpha", "zf_xiaobei"]


def test_english_is_american_and_british_without_v0():
    assert voices.english(LIVE) == ["af_heart", "am_adam", "bf_emma", "bm_george"]


def test_describe():
    assert voices.describe("bf_emma") == "British female"
    assert voices.describe("am_adam") == "American male"


def test_resolve(monkeypatch):
    monkeypatch.setattr(voices, "kokoro_voices", lambda cfg, timeout=5: LIVE)
    assert voices.resolve(None, "english") == ["af_heart", "am_adam", "bf_emma", "bm_george"]
    assert voices.resolve(None, "all") == LIVE
    assert voices.resolve(None, "bf_emma, am_adam") == ["bf_emma", "am_adam"]
    with pytest.raises(ValueError, match="nope"):
        voices.resolve(None, "am_adam,nope")
