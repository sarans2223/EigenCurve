"""Transcribe speech and score known scam language in English and Tamil."""

from __future__ import annotations

from pathlib import Path
import os
import re
import threading
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIRS = {
    "small": ROOT / "models_cache" / "faster-whisper-small",
    "base": ROOT / "models_cache" / "faster-whisper-base",
}
PHRASES_FILE = Path(__file__).with_name("scam_phrases.txt")
DEFAULT_MODEL_SIZE = "base"
_models: dict[str, object] = {}
_model_devices: dict[str, str] = {}
_model_lock = threading.Lock()
_phrase_cache: Optional[dict[str, set[str]]] = None


def _create_model(model_size: str):
    from faster_whisper import WhisperModel

    if model_size not in MODEL_DIRS:
        raise ValueError(f"Unsupported Whisper model size: {model_size}")
    model_dir = MODEL_DIRS[model_size]
    if not model_dir.is_dir() or not (model_dir / "model.bin").is_file():
        raise RuntimeError(f"faster-whisper {model_size} is not downloaded: {model_dir}")
    requested_device = os.environ.get("EIGENCURVE_WHISPER_DEVICE", "auto").casefold()
    if requested_device not in {"auto", "cpu", "cuda"}:
        raise ValueError("EIGENCURVE_WHISPER_DEVICE must be auto, cpu, or cuda")
    if requested_device == "auto":
        try:
            import ctranslate2

            has_gpu = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            has_gpu = False
    else:
        has_gpu = requested_device == "cuda"
    device = "cuda" if has_gpu else "cpu"
    compute_type = "float16" if has_gpu else "int8"
    try:
        model = WhisperModel(str(model_dir), device=device, compute_type=compute_type)
    except Exception:
        if device != "cuda":
            raise
        # CUDA can be discoverable even when the CUDA runtime DLLs are missing.
        model = WhisperModel(str(model_dir), device="cpu", compute_type="int8")
        device = "cpu"
    return model, device


def _load_model(model_size: str = DEFAULT_MODEL_SIZE):
    if model_size not in MODEL_DIRS:
        raise ValueError(f"Unsupported Whisper model size: {model_size}")
    with _model_lock:
        if model_size not in _models:
            model, device = _create_model(model_size)
            _models[model_size] = model
            _model_devices[model_size] = device
    return _models[model_size]


def _phrases() -> dict[str, set[str]]:
    global _phrase_cache
    if _phrase_cache is None:
        groups: dict[str, set[str]] = {}
        with PHRASES_FILE.open(encoding="utf-8") as phrase_file:
            for raw_line in phrase_file:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                category, phrase = line.split("|", 1)
                groups.setdefault(category.strip(), set()).add(_normalize(phrase))
        _phrase_cache = groups
    return _phrase_cache


def _normalize(text: str) -> str:
    text = text.casefold()
    # Collapse spelled-out credentials while their word boundaries still exist.
    text = re.sub(r"\bo[\s._-]*t[\s._-]*p\b", "otp", text)
    text = re.sub(r"\bo[\s._-]*d[\s._-]*p\b", "otp", text)
    text = re.sub(r"\bp[\s._-]*i[\s._-]*n\b", "pin", text)
    text = re.sub(r"ஓட்டிப்[\s._-]*பி", "ஓட்டிப்பி", text)
    text = re.sub(r"ஒட்டிப்[\s._-]*பி", "ஒட்டிப்பி", text)
    text = re.sub(r"[^\w\u0B80-\u0BFF]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _score_text(text: str) -> float:
    if _contains_otp(text):
        return 1.0

    normalized = f" {_normalize(text)} "
    weights = {
        "credentials": 0.62,
        "money": 0.58,
        "secrecy": 0.58,
        "bank_threat": 0.64,
        "police_threat": 0.68,
    }
    matched = 0.0
    for category, phrases in _phrases().items():
        if any(f" {phrase} " in normalized for phrase in phrases):
            matched += weights.get(category, 0.55)
    return float(min(1.0, matched))


def _contains_otp(text: str) -> bool:
    """Recognize common English and Tamil-script transcriptions of OTP."""
    english = text.casefold()
    if re.search(r"(?<![a-z])o[\W_]*t[\W_]*p(?![a-z])", english):
        return True
    if re.search(r"(?<![a-z])o[\W_]*d[\W_]*p(?![a-z])", english):
        return True

    # Whisper may spell the letters phonetically in Tamil or split the final syllable.
    tamil_compact = re.sub(r"[^\u0B80-\u0BFF]", "", text.casefold())
    return any(
        spelling in tamil_compact
        for spelling in (
            "ஓட்டிப்பி", "ஒட்டிப்பி", "ஓட்டிபி", "ஒட்டிபி",
            "ஓடிபி", "ஒடிபி", "ஓடீபீ", "ஒடீபீ",
        )
    )


def transcribe_and_score(
    audio: np.ndarray,
    model_size: str = DEFAULT_MODEL_SIZE,
    beam_size: int = 1,
) -> tuple[float, str, float, float]:
    """Return score, transcript, model-load seconds, and transcription seconds."""
    import time

    signal = np.asarray(audio, dtype=np.float32)
    if signal.ndim != 1:
        raise ValueError("audio must be a one-dimensional 16 kHz mono array")
    if not np.isfinite(signal).all():
        raise ValueError("audio contains NaN or infinite values")
    if signal.size == 0 or float(np.sqrt(np.mean(np.square(signal, dtype=np.float64)))) < 1e-4:
        return 0.0, "", 0.0, 0.0
    if beam_size < 1:
        raise ValueError("beam_size must be at least 1")
    if model_size not in MODEL_DIRS:
        raise ValueError(f"Unsupported Whisper model size: {model_size}")

    load_seconds = 0.0
    if model_size not in _models:
        started = time.perf_counter()
        model = _load_model(model_size)
        load_seconds = time.perf_counter() - started
    else:
        model = _load_model(model_size)

    started = time.perf_counter()
    try:
        segments, _info = model.transcribe(
            np.ascontiguousarray(signal),
            beam_size=beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        heard_text = " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:
        message = str(exc).casefold()
        if _model_devices.get(model_size) != "cuda" or not any(
            token in message for token in ("cublas", "cuda", "cudnn")
        ):
            raise
        from faster_whisper import WhisperModel

        fallback_started = time.perf_counter()
        with _model_lock:
            model = WhisperModel(
                str(MODEL_DIRS[model_size]), device="cpu", compute_type="int8"
            )
            _models[model_size] = model
            _model_devices[model_size] = "cpu"
        load_seconds += time.perf_counter() - fallback_started
        segments, _info = model.transcribe(
            np.ascontiguousarray(signal),
            beam_size=beam_size,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        heard_text = " ".join(segment.text.strip() for segment in segments).strip()
    transcription_seconds = time.perf_counter() - started
    return _score_text(heard_text), heard_text, load_seconds, transcription_seconds


def scam_score(audio: np.ndarray) -> tuple[float, str]:
    """Return a bounded scam-language score and the actual recognized transcript."""
    score, heard_text, _load_seconds, _transcription_seconds = transcribe_and_score(audio)
    return score, heard_text
