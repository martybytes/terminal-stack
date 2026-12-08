"""A Kokoro voice per project: pinned, hashed from the pool, or the default."""

from ttsd.registry import Registry, parse_project_voices, stable_index

POOL = ["am_adam", "am_michael", "af_heart", "bm_george"]


def test_default_off_keeps_the_engine_voice():
    reg = Registry(voice_pool=POOL)
    sess = reg.touch("s1", "claude", "doc_soc2")
    assert reg.voice_for(sess, "am_adam") == "am_adam"


def test_pinned_voice_wins_and_is_case_insensitive():
    reg = Registry(voice_pool=POOL, by_project=True,
                   project_voices=parse_project_voices("Doc_SOC2=bf_emma"))
    sess = reg.touch("s1", "claude", "doc_soc2")
    assert reg.voice_for(sess, "am_adam") == "bf_emma"


def test_by_project_is_stable_across_processes():
    a = Registry(voice_pool=POOL, by_project=True)
    b = Registry(voice_pool=POOL, by_project=True)
    va = a.voice_for(a.touch("s1", "claude", "helix-cloud"), "am_adam")
    vb = b.voice_for(b.touch("s9", "codex", "helix-cloud"), "am_adam")
    assert va == vb == POOL[stable_index("helix-cloud", len(POOL))]


def test_by_project_spreads_projects_over_the_pool():
    reg = Registry(voice_pool=POOL, by_project=True)
    names = ["terminal-stack", "doc_soc2", "helix-cloud", "locus", "ai-tv", "netsuite"]
    voices = {reg.voice_for(reg.touch(n, "claude", n), "x") for n in names}
    assert len(voices) > 1


def test_per_session_starts_from_the_project_voice():
    reg = Registry(voice_pool=POOL, per_session_voice=True,
                   project_voices={"locus": "af_heart"})
    one = reg.touch("s1", "claude", "locus")
    two = reg.touch("s2", "claude", "locus")
    assert reg.voice_for(one, "am_adam") == "af_heart"
    assert reg.voice_for(two, "am_adam") not in ("af_heart", "")


def test_bad_entries_are_ignored():
    assert parse_project_voices("a=v1, =v2,b=,c,d = v4 ") == {"a": "v1", "d": "v4"}
    assert parse_project_voices("") == {}
    assert parse_project_voices({"X": "v"}) == {"x": "v"}


# ── live reconfiguration: the dashboard changes voices without a restart ──────

def test_reconfigure_applies_a_pin_to_a_live_session():
    reg = Registry(voice_pool=POOL, by_project=True)
    sess = reg.touch("s1", "claude", "doc_soc2")
    assert reg.voice_source("doc_soc2") == "pool"
    changed = reg.reconfigure(POOL, False, {"doc_soc2": "bf_emma"}, True)
    assert changed is True
    assert reg.voice_for(sess, "am_adam") == "bf_emma"
    assert reg.voice_source("DOC_SOC2") == "pinned"


def test_reconfigure_reports_no_change_when_nothing_differs():
    reg = Registry(voice_pool=POOL, by_project=True)
    assert reg.reconfigure(POOL, False, {}, True) is False


def test_reconfigure_revoices_per_session_voices():
    """perSession stores the voice on the session, so a pin must rewrite it too."""
    reg = Registry(voice_pool=POOL, per_session_voice=True)
    first = reg.touch("s1", "claude", "alpha")
    second = reg.touch("s2", "claude", "alpha")
    reg.reconfigure(POOL, True, {"alpha": "bf_lily"}, False)
    assert reg.voice_for(first, "am_adam") == "bf_lily"
    assert reg.voice_for(second, "am_adam") in POOL, "the second session still differs"


def test_turning_by_project_off_falls_back_to_the_default():
    reg = Registry(voice_pool=POOL, by_project=True)
    sess = reg.touch("s1", "claude", "helix-cloud")
    reg.reconfigure(POOL, False, {}, False)
    assert reg.voice_for(sess, "am_adam") == "am_adam"
    assert reg.voice_source("helix-cloud") == "default"
