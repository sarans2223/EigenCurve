"""Transcribe speech and score known scam language in English and Tamil."""

from __future__ import annotations

from pathlib import Path
import re
import threading
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models_cache" / "faster-whisper-small"
PHRASES_FILE = Path(__file__).with_name("scam_phrases.txt")
_model = None
_model_device: Optional[str] = None
_model_lock = threading.Lock()
_phrase_cache: Optional[dict[str, set[str]]] = None


def _load_model():
    global _model, _model_device
    if _model is None:
        with _model_lock:
            if _model is None:
                from faster_whisper import WhisperModel

                try:
                    import ctranslate2

                    has_gpu = ctranslate2.get_cuda_device_count() > 0
                except Exception:
                    has_gpu = False
                device = "cuda" if has_gpu else "cpu"
                compute_type = "float16" if has_gpu else "int8"
                if not MODEL_DIR.is_dir():
                    raise RuntimeError(f"faster-whisper small is not downloaded: {MODEL_DIR}")
                try:
                    _model = WhisperModel(
                        str(MODEL_DIR), device=device, compute_type=compute_type,
                    )
                    _model_device = device
                except Exception:
                    if device != "cuda":
                        raise
                    # CUDA device discovery can succeed even when CUDA runtime DLLs are absent.
                    _model = WhisperModel(
                        str(MODEL_DIR), device="cpu", compute_type="int8",
                    )
                    _model_device = "cpu"
    return _model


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
    text = re.sub(r"[^\w\u0B80-\u0BFF]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _score_text(text: str) -> float:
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


def scam_score(audio: np.ndarray) -> tuple[float, str]:
    """Return a bounded scam-language score and the actual recognized transcript."""
    global _model, _model_device
    signal = np.asarray(audio, dtype=np.float32)
    if signal.ndim != 1:
        raise ValueError("audio must be a one-dimensional 16 kHz mono array")
    if not np.isfinite(signal).all():
        raise ValueError("audio contains NaN or infinite values")
    if signal.size == 0 or float(np.sqrt(np.mean(np.square(signal, dtype=np.float64)))) < 1e-4:
        return 0.0, ""
    model = _load_model()
    try:
        segments, _info = model.transcribe(
            np.ascontiguousarray(signal),
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        heard_text = " ".join(segment.text.strip() for segment in segments).strip()
    except Exception as exc:
        message = str(exc).casefold()
        if _model_device != "cuda" or not any(token in message for token in ("cublas", "cuda", "cudnn")):
            raise
        from faster_whisper import WhisperModel

        with _model_lock:
            _model = WhisperModel(str(MODEL_DIR), device="cpu", compute_type="int8")
            _model_device = "cpu"
            model = _model
        segments, _info = model.transcribe(
            np.ascontiguousarray(signal),
            beam_size=5,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        heard_text = " ".join(segment.text.strip() for segment in segments).strip()
    return _score_text(heard_text), heard_text
