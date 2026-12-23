"""FastAPI backend server for VoiceShield."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from models import fake as fake_model
from models import scam as scam_model
from models import speaker as speaker_model
from server import buffer, config, fusion

logger = logging.getLogger("voiceshield.server")

app = FastAPI(title="VoiceShield Backend", version="0.1.0")

# Dedicated executors so slow scam transcription never blocks fake/speaker checks
_fake_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vs-fake")
_scam_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vs-scam")
_scam_check_lock = threading.Lock()


@dataclass
class _PendingWindow:
    time: float
    speech_seconds: float
    audio: np.ndarray
    speaker_name: Optional[str]


def _run_fake_sync(audio: np.ndarray) -> Tuple[Optional[float], bool, Optional[str]]:
    """Run fake_score synchronously.

    Returns (score, simulated, error_message).
    NotImplementedError -> dummy score with simulated=True.
    Any other error -> (None, False, str(exc)).
    """
    try:
        score = float(fake_model.fake_score(audio))
        return max(0.0, min(1.0, score)), False, None
    except NotImplementedError:
        return config.SIMULATED_FAKE_SCORE, True, None
    except Exception as exc:
        logger.exception("fake_score failed")
        return None, False, str(exc) or exc.__class__.__name__


def _run_mismatch_sync(
    audio: np.ndarray, speaker_name: Optional[str]
) -> Tuple[Optional[float], bool]:
    """Run speaker.mismatch_score synchronously when a speaker name is selected."""
    if not speaker_name:
        return None, False
    try:
        score = speaker_model.mismatch_score(audio, speaker_name)
        if score is None:
            return None, False
        return max(0.0, min(1.0, float(score))), False
    except Exception:
        logger.exception("mismatch_score failed for speaker=%s", speaker_name)
        return None, True


def _run_scam_sync(audio: np.ndarray) -> Tuple[Optional[float], str, bool]:
    """Run scam.scam_score synchronously.

    Returns (score, text, unavailable).
    """
    t0 = time.perf_counter()
    try:
        with _scam_check_lock:
            score, text = scam_model.scam_score(audio)
        score = max(0.0, min(1.0, float(score)))
        heard_text = str(text or "")
        elapsed = time.perf_counter() - t0
        print(
            f"scam_audio_s={audio.size / config.SAMPLE_RATE:.2f} "
            f"scam_score={score:.4f} heard={heard_text!r}",
            flush=True,
        )
        logger.info(
            "scam_check audio_s=%.2f took_s=%.2f score=%.4f heard=%r",
            audio.size / config.SAMPLE_RATE,
            elapsed,
            score,
            heard_text,
        )
        return score, heard_text, False
    except Exception:
        elapsed = time.perf_counter() - t0
        logger.exception(
            "scam_check_failed audio_s=%.2f took_s=%.2f",
            audio.size / config.SAMPLE_RATE,
            elapsed,
        )
        return None, "", True


def _list_speakers_sync() -> List[str]:
    """Fetch enrolled speakers synchronously; empty list while stubbed."""
    try:
        names = speaker_model.list_speakers()
        return [str(n) for n in names]
    except NotImplementedError:
        return []


@app.get("/speakers")
async def get_speakers() -> List[str]:
    """Return JSON list of enrolled speaker names."""
    loop = asyncio.get_running_loop()
    try:
        return await loop.run_in_executor(_fake_executor, _list_speakers_sync)
    except Exception as exc:
        logger.exception("Failed to list speakers")
        raise HTTPException(status_code=500, detail=f"Failed to list speakers: {exc}") from exc


@app.post("/analyze")
async def analyze_clip(
    file: UploadFile = File(...),
    name: Optional[str] = Form(default=None),
) -> JSONResponse:
    """Analyze an uploaded wav, mp3, ogg, or m4a clip as 16 kHz mono audio."""
    filename = file.filename or ""
    speaker_name = name.strip() if name and name.strip() else None

    data = await file.read()
    loop = asyncio.get_running_loop()

    try:
        audio = await loop.run_in_executor(
            _fake_executor, buffer.load_audio_bytes, data, filename
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Audio decoding failed for %s", filename)
        raise HTTPException(status_code=400, detail=f"Could not decode audio: {exc}") from exc

    duration = audio.size / config.SAMPLE_RATE
    windows = buffer.slice_speech_windows(audio)

    if not windows:
        reply = fusion.evaluate_uploaded_clip(
            duration=duration,
            fake_scores=[],
        )
        return JSONResponse(content=reply)

    def _run_clip_checks() -> Dict[str, Any]:
        fake_scores: List[float] = []
        simulated_any = False
        fake_error: Optional[str] = None
        mismatch_scores: List[float] = []
        mismatch_unavailable = False

        for win in windows:
            f_score, is_sim, f_err = _run_fake_sync(win)
            if f_err is not None:
                fake_error = f_err
                break
            assert f_score is not None
            fake_scores.append(f_score)
            simulated_any = simulated_any or is_sim

            if speaker_name:
                m_score, m_unavail = _run_mismatch_sync(win, speaker_name)
                if m_unavail:
                    mismatch_unavailable = True
                elif m_score is not None:
                    mismatch_scores.append(m_score)

        # Run scam check once on the non-silent speech audio of the clip
        speech_audio = audio if len(windows) == 1 else np.concatenate(windows)
        scam_val, heard_text, scam_unavail = _run_scam_sync(speech_audio)

        peak_mismatch = max(mismatch_scores) if mismatch_scores else None
        return fusion.evaluate_uploaded_clip(
            duration=duration,
            fake_scores=fake_scores,
            fake_error=fake_error,
            mismatch=peak_mismatch,
            mismatch_unavailable=mismatch_unavailable,
            scam=scam_val,
            scam_unavailable=scam_unavail,
            text=heard_text,
            simulated=simulated_any,
        )

    reply = await loop.run_in_executor(_fake_executor, _run_clip_checks)
    return JSONResponse(content=reply)


@app.websocket("/ws")
async def websocket_stream(websocket: WebSocket) -> None:
    """Handle live 16 kHz mono 16-bit LE PCM audio stream over WebSocket."""
    await websocket.accept()

    audio_buf = buffer.AudioBuffer()
    state = fusion.LiveFusionState()
    speaker_name: Optional[str] = None

    latest_pending: Optional[_PendingWindow] = None
    pending_event = asyncio.Event()
    send_lock = asyncio.Lock()
    stop_event = asyncio.Event()

    # Shared latest scam state updated by an independent worker.
    scam_state: Dict[str, Any] = {
        "score": None,
        "text": "",
        "unavailable": False,
        "warning_until": 0.0,
        "warning_score": None,
        "warning_text": "",
    }
    last_fake_result: Optional[Dict[str, Any]] = None
    last_scam_speech_samples = 0

    async def _send_json(payload: Dict[str, Any]) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    async def _fake_worker() -> None:
        nonlocal latest_pending, last_fake_result
        loop = asyncio.get_running_loop()

        while not stop_event.is_set():
            await pending_event.wait()
            if stop_event.is_set():
                break
            pending_event.clear()

            item = latest_pending
            latest_pending = None
            if item is None:
                continue

            f_score, is_sim, f_err = await loop.run_in_executor(
                _fake_executor, _run_fake_sync, item.audio
            )
            if stop_event.is_set():
                break

            m_score, m_unavail = await loop.run_in_executor(
                _fake_executor, _run_mismatch_sync, item.audio, item.speaker_name
            )
            if stop_event.is_set():
                break

            last_fake_result = {
                "fake": f_score,
                "fake_error": f_err,
                "simulated": is_sim,
                "mismatch": m_score,
                "mismatch_unavailable": m_unavail,
            }

            reply = state.evaluate(
                time=item.time,
                speech_seconds=item.speech_seconds,
                fake=f_score,
                fake_error=f_err,
                mismatch=m_score,
                mismatch_unavailable=m_unavail,
                scam=scam_state["score"],
                scam_unavailable=scam_state["unavailable"],
                text=scam_state["text"],
                simulated=is_sim,
                record_fake_check=True,
            )
            try:
                await _send_json(reply)
            except Exception:
                stop_event.set()
                break

    async def _scam_worker() -> None:
        nonlocal last_scam_speech_samples
        loop = asyncio.get_running_loop()

        while not stop_event.is_set():
            if (
                scam_state["warning_score"] is not None
                and loop.time() >= float(scam_state["warning_until"])
            ):
                scam_state["warning_score"] = None
                scam_state["warning_until"] = 0.0
                scam_state["score"] = None
                scam_state["text"] = ""
                if last_fake_result is not None:
                    reply = state.evaluate(
                        time=audio_buf.elapsed_seconds,
                        speech_seconds=audio_buf.speech_seconds,
                        fake=last_fake_result["fake"],
                        fake_error=last_fake_result["fake_error"],
                        mismatch=last_fake_result["mismatch"],
                        mismatch_unavailable=last_fake_result["mismatch_unavailable"],
                        scam=None,
                        text="",
                        simulated=last_fake_result["simulated"],
                        record_fake_check=False,
                    )
                    try:
                        await _send_json(reply)
                    except Exception:
                        stop_event.set()
                        break

            if audio_buf.speech_seconds < config.MIN_SPEECH_SECONDS:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.2)
                    break
                except asyncio.TimeoutError:
                    continue

            if audio_buf.speech_samples == last_scam_speech_samples:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.05)
                    break
                except asyncio.TimeoutError:
                    continue

            scam_audio = audio_buf.get_window(config.SCAM_WINDOW_SECONDS)
            if scam_audio.size == 0 or buffer.is_silent(scam_audio):
                last_scam_speech_samples = audio_buf.speech_samples
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=0.05)
                    break
                except asyncio.TimeoutError:
                    continue

            last_scam_speech_samples = audio_buf.speech_samples
            scam_val, heard_text, scam_unavail = await loop.run_in_executor(
                _scam_executor, _run_scam_sync, scam_audio
            )
            if stop_event.is_set():
                break

            now = loop.time()
            if (not scam_unavail) and scam_val is not None and scam_val >= config.SCAM_THRESHOLD:
                scam_state["warning_until"] = now + config.SCAM_WARNING_HOLD_SECONDS
                scam_state["warning_score"] = scam_val
                scam_state["warning_text"] = heard_text

            use_held_warning = (
                (scam_val is None or scam_val < config.SCAM_THRESHOLD)
                and now < float(scam_state["warning_until"])
            )
            effective_score = scam_state["warning_score"] if use_held_warning else scam_val
            effective_text = scam_state["warning_text"] if use_held_warning else heard_text

            scam_state["score"] = effective_score
            scam_state["text"] = effective_text
            scam_state["unavailable"] = scam_unavail

            if last_fake_result is not None:
                reply = state.evaluate(
                    time=audio_buf.elapsed_seconds,
                    speech_seconds=audio_buf.speech_seconds,
                    fake=last_fake_result["fake"],
                    fake_error=last_fake_result["fake_error"],
                    mismatch=last_fake_result["mismatch"],
                    mismatch_unavailable=last_fake_result["mismatch_unavailable"],
                    scam=effective_score,
                    scam_unavailable=scam_unavail,
                    text=effective_text,
                    simulated=last_fake_result["simulated"],
                    record_fake_check=False,
                )
                try:
                    await _send_json(reply)
                except Exception:
                    stop_event.set()
                    break

    fake_task = asyncio.create_task(_fake_worker())
    scam_task = asyncio.create_task(_scam_worker())

    try:
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                break

            if message.get("text") is not None:
                try:
                    payload = json.loads(message["text"])
                    if isinstance(payload, dict) and "name" in payload:
                        raw_name = payload.get("name")
                        speaker_name = (
                            str(raw_name).strip()
                            if raw_name is not None and str(raw_name).strip()
                            else None
                        )
                except json.JSONDecodeError:
                    logger.warning("Ignoring invalid JSON control message on /ws")
                continue

            pcm_bytes = message.get("bytes")
            if not pcm_bytes:
                continue

            chunk_has_speech = audio_buf.append_pcm(pcm_bytes)

            if audio_buf.speech_seconds < config.MIN_SPEECH_SECONDS:
                reply = state.evaluate(
                    time=audio_buf.elapsed_seconds,
                    speech_seconds=audio_buf.speech_seconds,
                    scam=scam_state["score"],
                    scam_unavailable=scam_state["unavailable"],
                    text=scam_state["text"],
                    record_fake_check=False,
                )
                await _send_json(reply)
                continue

            # Skip silent windows by volume
            if not chunk_has_speech:
                continue

            window_audio = audio_buf.get_window(config.WINDOW_SECONDS)
            if window_audio.size == 0 or buffer.is_silent(window_audio):
                continue

            # Overwrite any queued unstarted window so slow models drop old windows
            latest_pending = _PendingWindow(
                time=audio_buf.elapsed_seconds,
                speech_seconds=audio_buf.speech_seconds,
                audio=window_audio,
                speaker_name=speaker_name,
            )
            pending_event.set()
    except WebSocketDisconnect:
        pass
    finally:
        stop_event.set()
        pending_event.set()
        state.reset()
        for task in (fake_task, scam_task):
            task.cancel()
        await asyncio.gather(fake_task, scam_task, return_exceptions=True)


if config.WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(config.WEB_DIR), html=True), name="web")
