"""Tests for VoiceShield colour and state fusion rules (rules.md)."""

from server import config
from server.fusion import LiveFusionState, evaluate_uploaded_clip


def test_priority_unavailable_beats_listening_and_red():
    state = LiveFusionState()
    # Build up red state
    for t in (4.0, 5.0, 6.0):
        res = state.evaluate(time=t, speech_seconds=t, fake=0.9)
    assert res["state"] == "red"

    # Fake model error overrides red
    res = state.evaluate(
        time=7.0,
        speech_seconds=7.0,
        fake=None,
        fake_error="model crashed",
    )
    assert res["state"] == "unavailable"
    assert res["fake"] is None
    assert res["simulated"] is False
    assert "unavailable" in res["reason"].lower()

    # Fake model error even during listening period overrides listening
    state2 = LiveFusionState()
    res2 = state2.evaluate(
        time=2.0,
        speech_seconds=2.0,
        fake=None,
        fake_error="load error",
    )
    assert res2["state"] == "unavailable"


def test_listening_below_four_seconds_of_speech():
    state = LiveFusionState()
    for sec in (1.0, 2.0, 3.5):
        res = state.evaluate(time=sec, speech_seconds=sec)
        assert res["state"] == "listening"
        assert res["fake"] is None


def test_red_requires_three_high_and_three_consecutive_low_to_clear():
    state = LiveFusionState()

    # 1st and 2nd high -> yellow
    r1 = state.evaluate(time=4.0, speech_seconds=4.0, fake=config.THRESHOLD)
    assert r1["state"] == "yellow"
    r2 = state.evaluate(time=5.0, speech_seconds=5.0, fake=0.8)
    assert r2["state"] == "yellow"

    # 3rd high -> red
    r3 = state.evaluate(time=6.0, speech_seconds=6.0, fake=0.6)
    assert r3["state"] == "red"

    # 2 low checks -> stays red
    r4 = state.evaluate(time=7.0, speech_seconds=7.0, fake=0.1)
    assert r4["state"] == "red"
    r5 = state.evaluate(time=8.0, speech_seconds=8.0, fake=0.2)
    assert r5["state"] == "red"

    # A high check resets consecutive-low counter -> stays red
    r6 = state.evaluate(time=9.0, speech_seconds=9.0, fake=0.7)
    assert r6["state"] == "red"

    # Need 3 low checks in a row after the high check
    assert state.evaluate(time=10.0, speech_seconds=10.0, fake=0.1)["state"] == "red"
    assert state.evaluate(time=11.0, speech_seconds=11.0, fake=0.2)["state"] == "red"
    r12 = state.evaluate(time=12.0, speech_seconds=12.0, fake=0.1)
    assert r12["state"] == "green"


def test_non_consecutive_highs_do_not_trigger_red():
    state = LiveFusionState()
    assert state.evaluate(time=4.0, speech_seconds=4.0, fake=0.8)["state"] == "yellow"
    assert state.evaluate(time=5.0, speech_seconds=5.0, fake=0.8)["state"] == "yellow"
    assert state.evaluate(time=6.0, speech_seconds=6.0, fake=0.1)["state"] == "green"
    assert state.evaluate(time=7.0, speech_seconds=7.0, fake=0.8)["state"] == "yellow"
    assert state.evaluate(time=8.0, speech_seconds=8.0, fake=0.8)["state"] == "yellow"
    # 3rd consecutive high now triggers red
    assert state.evaluate(time=9.0, speech_seconds=9.0, fake=0.8)["state"] == "red"


def test_reset_clears_red_state():
    state = LiveFusionState()
    for t in (4.0, 5.0, 6.0):
        state.evaluate(time=t, speech_seconds=t, fake=0.9)
    assert state.in_red is True
    state.reset()
    res = state.evaluate(time=4.0, speech_seconds=4.0, fake=0.1)
    assert res["state"] == "green"


def test_yellow_on_mismatch_or_scam_high():
    state = LiveFusionState()

    r_mismatch = state.evaluate(
        time=4.0,
        speech_seconds=4.0,
        fake=0.1,
        mismatch=config.MISMATCH_THRESHOLD,
    )
    assert r_mismatch["state"] == "yellow"

    r_scam = state.evaluate(
        time=6.0,
        speech_seconds=6.0,
        fake=0.1,
        mismatch=0.2,
        scam=config.SCAM_THRESHOLD,
        text="share your otp now",
    )
    assert r_scam["state"] == "yellow"
    assert r_scam["text"] == "share your otp now"


def test_never_green_on_speaker_or_scam_error():
    state = LiveFusionState()

    r1 = state.evaluate(
        time=4.0,
        speech_seconds=4.0,
        fake=0.1,
        mismatch=None,
        mismatch_unavailable=True,
    )
    assert r1["state"] != "green"
    assert r1["state"] == "yellow"
    assert r1["mismatch"] is None
    assert "unavailable" in r1["reason"].lower()

    r2 = state.evaluate(
        time=6.0,
        speech_seconds=6.0,
        fake=0.1,
        scam=None,
        scam_unavailable=True,
    )
    assert r2["state"] != "green"
    assert r2["state"] == "yellow"
    assert r2["scam"] is None
    assert "unavailable" in r2["reason"].lower()


def test_green_and_simulated_flag():
    state = LiveFusionState()
    res = state.evaluate(
        time=4.0,
        speech_seconds=4.0,
        fake=0.15,
        simulated=True,
    )
    assert res["state"] == "green"
    assert res["simulated"] is True


def test_scam_update_does_not_alter_fake_red_latch():
    state = LiveFusionState()
    for t in (4.0, 5.0, 6.0):
        state.evaluate(time=t, speech_seconds=t, fake=0.9)
    assert state.in_red is True

    # Low fake repeated in scam-only updates must NOT count as 3 low fake checks
    for _ in range(4):
        res = state.evaluate(
            time=6.5,
            speech_seconds=6.5,
            fake=0.1,
            scam=0.2,
            record_fake_check=False,
        )
        assert res["state"] == "red"
    assert state.in_red is True


def test_uploaded_clip_rules():
    # Fewer than 3 windows: all high -> red
    assert (
        evaluate_uploaded_clip(duration=2.0, fake_scores=[0.8])["state"] == "red"
    )
    assert (
        evaluate_uploaded_clip(duration=4.5, fake_scores=[0.6, 0.7])["state"] == "red"
    )
    # Fewer than 3 windows: 1 high, 1 low -> yellow
    assert (
        evaluate_uploaded_clip(duration=4.5, fake_scores=[0.6, 0.2])["state"]
        == "yellow"
    )

    # 3+ windows: 3 in a row high -> red
    assert (
        evaluate_uploaded_clip(
            duration=7.0, fake_scores=[0.1, 0.6, 0.7, 0.8, 0.1]
        )["state"]
        == "red"
    )
    # 3+ windows: highs broken by a low -> yellow
    assert (
        evaluate_uploaded_clip(
            duration=7.0, fake_scores=[0.8, 0.8, 0.2, 0.8, 0.8]
        )["state"]
        == "yellow"
    )

    # Silent clip (no windows) -> listening
    assert (
        evaluate_uploaded_clip(duration=5.0, fake_scores=[])["state"] == "listening"
    )

    # Fake error -> unavailable
    assert (
        evaluate_uploaded_clip(
            duration=5.0, fake_scores=[], fake_error="broken"
        )["state"]
        == "unavailable"
    )

    # Scam or mismatch error -> never green
    res_err = evaluate_uploaded_clip(
        duration=5.0,
        fake_scores=[0.1, 0.1, 0.1],
        scam=None,
        scam_unavailable=True,
    )
    assert res_err["state"] == "yellow"
    assert "unavailable" in res_err["reason"].lower()

    # All low, no errors -> green
    res_ok = evaluate_uploaded_clip(
        duration=5.0,
        fake_scores=[0.1, 0.2, 0.1],
        mismatch=0.2,
        scam=0.1,
        text="hello there",
    )
    assert res_ok["state"] == "green"
