"""Integration tests for FastAPI endpoints (/speakers, /analyze, /ws) and audio loading."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import time
import wave

import numpy as np
import pytest
from fastapi.testclient import TestClient

from models import fake as fake_model
from models import scam as scam_model
from models import speaker as speaker_model
from server import config
from server.main import app


def _make_sine_float32(seconds: float, sr: int = 16000, amp: float = 0.25) -> np.ndarray:
    t = np.linspace(0.0, seconds, int(round(seconds * sr)), endpoint=False, dtype=np.float32)
    return (amp * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)


def _float32_to_pcm16le(audio: np.ndarray) -> bytes:
    scaled = np.clip(audio, -1.0, 1.0)
    return (scaled * 32767.0).astype("<i2").tobytes()


def _make_wav_bytes(audio: np.ndarray, sr: int = 16000, channels: int = 1) -> bytes:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    if channels == 2:
        pcm = np.column_stack((pcm, pcm)).reshape(-1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def _transcode_wav(wav_bytes: bytes, ext: str) -> bytes:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        pytest.skip("ffmpeg not installed on PATH")
    if ext == ".m4a":
        import os
        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as in_f:
            in_f.write(wav_bytes)
            in_path = in_f.name
        out_path = in_path + ".m4a"
        try:
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-nostdin",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    in_path,
                    "-c:a",
                    "aac",
                    out_path,
                ],
                capture_output=True,
                check=False,
            )
            if proc.returncode != 0:
                pytest.skip(
                    f"ffmpeg could not encode .m4a: {proc.stderr.decode(errors='replace')}"
                )
            with open(out_path, "rb") as f:
                return f.read()
        finally:
            for p in (in_path, out_path):
                if os.path.exists(p):
                    os.unlink(p)

    fmt_map = {".mp3": "mp3", ".ogg": "ogg"}
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "wav",
            "-i",
            "pipe:0",
            "-f",
            fmt_map[ext],
            "pipe:1",
        ],
        input=wav_bytes,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        pytest.skip(f"ffmpeg could not encode {ext}: {proc.stderr.decode(errors='replace')}")
    return proc.stdout


def test_speakers_stub_returns_empty_list():
    client = TestClient(app)
    resp = client.get("/speakers")
    assert resp.status_code == 200
    assert resp.json() == []


def test_speakers_returns_enrolled_names(monkeypatch):
    monkeypatch.setattr(speaker_model, "list_speakers", lambda: ["Priya", "Arjun"])
    client = TestClient(app)
    resp = client.get("/speakers")
    assert resp.status_code == 200
    assert resp.json() == ["Priya", "Arjun"]


def test_analyze_stub_returns_simulated_and_not_green(monkeypatch):
    # Ensure stubs raise NotImplementedError
    def _raise_not_impl(*_args, **_kwargs):
        raise NotImplementedError("stub")

    monkeypatch.setattr(fake_model, "fake_score", _raise_not_impl)
    monkeypatch.setattr(scam_model, "scam_score", _raise_not_impl)

    wav = _make_wav_bytes(_make_sine_float32(5.0))
    client = TestClient(app)
    resp = client.post("/analyze", files={"file": ("test.wav", wav, "audio/wav")})
    assert resp.status_code == 200
    data = resp.json()
    assert data["simulated"] is True
    assert data["fake"] == config.SIMULATED_FAKE_SCORE
    assert data["scam"] is None
    # scam check failed (stub), so never green on an error
    assert data["state"] == "yellow"
    assert "unavailable" in data["reason"].lower()


def test_analyze_fake_runtime_error_returns_unavailable(monkeypatch):
    def _boom(_audio):
        raise RuntimeError("cuda oom")

    monkeypatch.setattr(fake_model, "fake_score", _boom)
    monkeypatch.setattr(scam_model, "scam_score", lambda _a: (0.0, ""))

    wav = _make_wav_bytes(_make_sine_float32(5.0))
    client = TestClient(app)
    resp = client.post("/analyze", files={"file": ("test.wav", wav, "audio/wav")})
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"] == "unavailable"
    assert data["fake"] is None
    assert data["simulated"] is False


def test_analyze_skips_silent_clip(monkeypatch):
    called = False

    def _fake(_audio):
        nonlocal called
        called = True
        return 0.9

    monkeypatch.setattr(fake_model, "fake_score", _fake)
    silent_wav = _make_wav_bytes(np.zeros(16000 * 5, dtype=np.float32))
    client = TestClient(app)
    resp = client.post("/analyze", files={"file": ("silent.wav", silent_wav, "audio/wav")})
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"] == "listening"
    assert called is False


@pytest.mark.parametrize("ext", [".wav", ".mp3", ".ogg", ".m4a"])
def test_analyze_loads_all_formats_as_16khz_mono(monkeypatch, ext):
    seen_shapes = []
    seen_dtypes = []

    def _fake(audio):
        seen_shapes.append(audio.shape)
        seen_dtypes.append(audio.dtype)
        assert audio.ndim == 1
        assert audio.dtype == np.float32
        assert float(np.max(np.abs(audio))) <= 1.0
        return 0.1

    monkeypatch.setattr(fake_model, "fake_score", _fake)
    monkeypatch.setattr(speaker_model, "mismatch_score", lambda _a, _n: 0.1)
    monkeypatch.setattr(scam_model, "scam_score", lambda _a: (0.05, "hello"))

    # Create 44.1 kHz stereo source to verify resampling + downmixing to 16 kHz mono
    raw_44k = _make_sine_float32(5.0, sr=44100)
    wav_44k = _make_wav_bytes(raw_44k, sr=44100, channels=2)
    payload = wav_44k if ext == ".wav" else _transcode_wav(wav_44k, ext)

    client = TestClient(app)
    resp = client.post(
        "/analyze",
        files={"file": (f"clip{ext}", payload, "application/octet-stream")},
        data={"name": "Priya"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["state"] == "green"
    assert data["simulated"] is False
    assert data["text"] == "hello"
    assert seen_shapes and seen_shapes[0][0] == config.WINDOW_SAMPLES
    assert seen_dtypes[0] == np.float32


def test_analyze_rejects_unsupported_extension():
    client = TestClient(app)
    resp = client.post("/analyze", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert resp.status_code == 400


def test_ws_listening_silence_skip_and_green(monkeypatch):
    fake_calls = []

    def _fake(audio):
        fake_calls.append(audio.size)
        return 0.1

    monkeypatch.setattr(fake_model, "fake_score", _fake)
    monkeypatch.setattr(speaker_model, "mismatch_score", lambda _a, _n: 0.2)
    monkeypatch.setattr(scam_model, "scam_score", lambda _a: (0.0, ""))

    speech_1s = _float32_to_pcm16le(_make_sine_float32(1.0))
    silence_1s = _float32_to_pcm16le(np.zeros(16000, dtype=np.float32))

    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({"name": "Priya"}))

        # 1s silence should return listening and NOT count toward speech seconds
        ws.send_bytes(silence_1s)
        r0 = ws.receive_json()
        assert r0["state"] == "listening"

        # First 3s of speech -> listening
        for _ in range(3):
            ws.send_bytes(speech_1s)
            r = ws.receive_json()
            assert r["state"] == "listening"

        # 4th second of speech -> triggers fake check and returns green
        ws.send_bytes(speech_1s)
        r4 = ws.receive_json()
        assert r4["state"] == "green"
        assert r4["fake"] == 0.1
        assert r4["mismatch"] == 0.2
        assert r4["simulated"] is False

        # Trailing silence should be skipped (no new fake call)
        prev_calls = len(fake_calls)
        ws.send_bytes(silence_1s)
        time.sleep(0.15)
        assert len(fake_calls) == prev_calls


def test_ws_drops_old_windows_when_fake_model_is_slow(monkeypatch):
    seen_values = []

    def _slow_fake(audio):
        seen_values.append(float(np.mean(np.abs(audio))))
        time.sleep(0.25)
        return 0.1

    monkeypatch.setattr(fake_model, "fake_score", _slow_fake)
    monkeypatch.setattr(speaker_model, "mismatch_score", lambda _a, _n: 0.1)
    monkeypatch.setattr(scam_model, "scam_score", lambda _a: (0.0, ""))

    speech_1s = _float32_to_pcm16le(_make_sine_float32(1.0, amp=0.2))
    loud_1s = _float32_to_pcm16le(_make_sine_float32(1.0, amp=0.6))

    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        # 3s listening
        for _ in range(3):
            ws.send_bytes(speech_1s)
            assert ws.receive_json()["state"] == "listening"

        # 4th second starts slow inference; immediately push 3 more chunks (5s, 6s, 7s)
        ws.send_bytes(speech_1s)
        time.sleep(0.05)
        ws.send_bytes(loud_1s)
        ws.send_bytes(loud_1s)
        ws.send_bytes(loud_1s)

        r_first = ws.receive_json()
        assert r_first["state"] == "green"
        r_latest = ws.receive_json()
        assert r_latest["state"] == "green"
        # At most 2-3 inferences ran for 4 windows because stale intermediate windows dropped
        assert len(seen_values) < 4


def test_ws_scam_check_runs_independently_every_interval(monkeypatch):
    monkeypatch.setattr(config, "SCAM_INTERVAL_SECONDS", 0.3)

    def _slow_scam(_audio):
        time.sleep(0.25)
        return 0.85, "send otp immediately"

    monkeypatch.setattr(fake_model, "fake_score", lambda _a: 0.1)
    monkeypatch.setattr(scam_model, "scam_score", _slow_scam)

    speech_1s = _float32_to_pcm16le(_make_sine_float32(1.0))

    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        for _ in range(3):
            ws.send_bytes(speech_1s)
            assert ws.receive_json()["state"] == "listening"

        t0 = time.perf_counter()
        ws.send_bytes(speech_1s)
        r_fake = ws.receive_json()
        fake_latency = time.perf_counter() - t0
        # Fake result arrived fast without waiting for slow scam check
        assert r_fake["state"] == "green"
        assert fake_latency < 0.25

        # Wait for the independent scam worker to publish its result
        r_scam = ws.receive_json()
        assert r_scam["state"] == "yellow"
        assert r_scam["scam"] == 0.85
        assert r_scam["text"] == "send otp immediately"


def test_ws_stub_fake_returns_simulated_and_runtime_error_returns_unavailable(monkeypatch):
    def _not_impl(_audio):
        raise NotImplementedError("stub")

    monkeypatch.setattr(fake_model, "fake_score", _not_impl)
    monkeypatch.setattr(scam_model, "scam_score", lambda _a: (0.0, ""))

    speech_1s = _float32_to_pcm16le(_make_sine_float32(1.0))
    client = TestClient(app)
    with client.websocket_connect("/ws") as ws:
        for _ in range(3):
            ws.send_bytes(speech_1s)
            assert ws.receive_json()["state"] == "listening"

        ws.send_bytes(speech_1s)
        r_sim = ws.receive_json()
        assert r_sim["simulated"] is True
        assert r_sim["fake"] == config.SIMULATED_FAKE_SCORE
        assert r_sim["state"] == "green"

        # Now switch fake_score to a real runtime error -> unavailable
        monkeypatch.setattr(
            fake_model, "fake_score", lambda _a: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        ws.send_bytes(speech_1s)
        r_err = ws.receive_json()
        assert r_err["state"] == "unavailable"
        assert r_err["fake"] is None
        assert r_err["simulated"] is False


def test_web_static_mount_exists():
    web_routes = [route for route in app.routes if getattr(route, "name", None) == "web"]
    assert len(web_routes) == 1
    assert getattr(web_routes[0], "path", None) == ""

