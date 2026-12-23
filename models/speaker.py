"""ECAPA speaker embeddings and enrollment management."""

from __future__ import annotations

import base64
import os
from pathlib import Path
import threading
from typing import Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models_cache" / "speechbrain--spkrec-ecapa-voxceleb"
EMBEDDINGS_DIR = ROOT / "models" / "embeddings"
_classifier = None
_model_lock = threading.Lock()


def _encoded_name(name: str) -> str:
    return base64.urlsafe_b64encode(name.encode("utf-8")).decode("ascii").rstrip("=")


def _decoded_name(encoded: str) -> str:
    padding = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode(encoded + padding).decode("utf-8")


def _load_model():
    global _classifier
    if _classifier is None:
        with _model_lock:
            if _classifier is None:
                if not MODEL_DIR.is_dir():
                    raise RuntimeError(f"Speaker model is not downloaded: {MODEL_DIR}")
                from speechbrain.inference.speaker import EncoderClassifier
                from speechbrain.utils.fetching import LocalStrategy

                device = "cuda" if _cuda_available() else "cpu"
                _classifier = EncoderClassifier.from_hparams(
                    source=str(MODEL_DIR),
                    savedir=str(ROOT / "models_cache" / "speechbrain_runtime"),
                    local_strategy=LocalStrategy.COPY,
                    run_opts={"device": device},
                )
    return _classifier


def _cuda_available() -> bool:
    try:
        import torch

        return torch.cuda.is_available()
    except Exception:
        return False


def _embedding(audio: np.ndarray) -> np.ndarray:
    signal = np.asarray(audio, dtype=np.float32)
    if signal.ndim != 1:
        raise ValueError("audio must be a one-dimensional 16 kHz mono array")
    if not np.isfinite(signal).all():
        raise ValueError("audio contains NaN or infinite values")
    if signal.size == 0:
        raise ValueError("audio is empty")

    import torch

    classifier = _load_model()
    waveform = torch.from_numpy(np.ascontiguousarray(signal)).unsqueeze(0)
    with torch.inference_mode():
        result = classifier.encode_batch(waveform)
    vector = result.detach().cpu().numpy().reshape(-1).astype(np.float32)
    norm = float(np.linalg.norm(vector))
    if norm == 0.0 or not np.isfinite(norm):
        raise RuntimeError("Speaker model returned an invalid embedding")
    return vector / norm


def enroll_speaker(audio: np.ndarray, name: str) -> Path:
    """Save only a normalized voice embedding for a named speaker."""
    cleaned = name.strip()
    if not cleaned or cleaned.casefold() == "unknown":
        raise ValueError("Provide a non-empty speaker name other than 'Unknown'")
    vector = _embedding(audio)
    EMBEDDINGS_DIR.mkdir(parents=True, exist_ok=True)
    destination = EMBEDDINGS_DIR / f"{_encoded_name(cleaned)}.npy"
    temporary = destination.with_suffix(".npy.tmp")
    with temporary.open("wb") as handle:
        np.save(handle, vector, allow_pickle=False)
    os.replace(temporary, destination)
    return destination


def mismatch_score(audio: np.ndarray, name: str) -> Optional[float]:
    """Return cosine mismatch in [0, 1], or None if the name is not enrolled."""
    if not isinstance(name, str) or not name.strip() or name.strip().casefold() == "unknown":
        return None
    path = EMBEDDINGS_DIR / f"{_encoded_name(name.strip())}.npy"
    if not path.is_file():
        return None
    reference = np.load(path, allow_pickle=False).astype(np.float32).reshape(-1)
    observed = _embedding(audio)
    if reference.shape != observed.shape:
        raise RuntimeError("Enrolled embedding has an incompatible shape")
    denom = float(np.linalg.norm(reference) * np.linalg.norm(observed))
    if denom == 0.0 or not np.isfinite(denom):
        raise RuntimeError("Enrolled embedding is invalid")
    similarity = float(np.dot(reference, observed) / denom)
    return float(np.clip(1.0 - similarity, 0.0, 1.0))


def list_speakers() -> list[str]:
    """Return names corresponding to stored speaker embeddings."""
    if not EMBEDDINGS_DIR.is_dir():
        return []
    names = []
    for path in EMBEDDINGS_DIR.glob("*.npy"):
        try:
            names.append(_decoded_name(path.stem))
        except (ValueError, UnicodeDecodeError):
            continue
    return sorted(names, key=str.casefold)
