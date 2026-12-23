"""Fake/AI-generated voice detection model interface (Member 4)."""

from __future__ import annotations

import argparse
from functools import lru_cache
from pathlib import Path

import numpy as np

MODEL_ID = "abhishtagatya/wav2vec2-base-960h-asv19-deepfake"
SAMPLE_RATE = 16_000

_FAKE_LABELS = {"fake", "deepfake", "spoof", "synthetic"}
_REAL_LABELS = {"real", "genuine", "bonafide", "bona fide"}


@lru_cache(maxsize=1)
def _load_model():
    import torch
    from transformers import AutoFeatureExtractor, AutoModelForAudioClassification

    extractor = AutoFeatureExtractor.from_pretrained(MODEL_ID)
    model = AutoModelForAudioClassification.from_pretrained(MODEL_ID)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    model.eval()
    return extractor, model, device


def _fake_label_index(id2label: dict[int | str, str]) -> int:
    labels = {
        int(index): str(label).strip().casefold().replace("_", " ")
        for index, label in id2label.items()
    }
    fake_indices = [
        index for index, label in labels.items() if label in _FAKE_LABELS
    ]
    real_indices = [
        index for index, label in labels.items() if label in _REAL_LABELS
    ]
    if len(labels) != 2 or len(fake_indices) != 1 or len(real_indices) != 1:
        raise RuntimeError(
            "The model's id2label does not unambiguously identify fake and real "
            f"classes: {id2label!r}"
        )
    return fake_indices[0]


def fake_score(audio: np.ndarray) -> float:
    """Return fake-voice probability in [0, 1] for 16 kHz mono float32 audio."""
    waveform = np.asarray(audio, dtype=np.float32)
    if waveform.ndim != 1 or waveform.size == 0:
        raise ValueError("audio must be a non-empty mono waveform")
    if not np.isfinite(waveform).all():
        raise ValueError("audio must contain only finite samples")

    import torch

    extractor, model, device = _load_model()
    fake_index = _fake_label_index(model.config.id2label)
    inputs = extractor(
        waveform,
        sampling_rate=SAMPLE_RATE,
        return_tensors="pt",
    )
    inputs = {key: value.to(device) for key, value in inputs.items()}
    with torch.inference_mode():
        logits = model(**inputs).logits
        if logits.ndim != 2 or logits.shape[0] != 1:
            raise RuntimeError(f"Unexpected model logits shape: {tuple(logits.shape)}")
        probabilities = torch.softmax(logits, dim=-1)
        if fake_index >= probabilities.shape[-1]:
            raise RuntimeError(
                f"Fake class index {fake_index} is outside model output "
                f"with {probabilities.shape[-1]} classes"
            )
        return float(probabilities[0, fake_index].item())


def _load_cli_audio(path: Path) -> np.ndarray:
    import soundfile as sf
    from scipy.signal import resample_poly

    audio, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    if audio.shape[0] == 0:
        raise ValueError(f"No audio samples found in {path}")
    audio = audio.mean(axis=1, dtype=np.float32)
    if sample_rate != SAMPLE_RATE:
        divisor = np.gcd(sample_rate, SAMPLE_RATE)
        audio = resample_poly(
            audio,
            SAMPLE_RATE // divisor,
            sample_rate // divisor,
        )
    return np.asarray(audio, dtype=np.float32)


def main() -> None:
    parser = argparse.ArgumentParser(description="Score a clip for fake speech.")
    parser.add_argument("clip", type=Path, help="Audio file (WAV, MP3, OGG, or M4A)")
    args = parser.parse_args()

    audio = _load_cli_audio(args.clip)[: SAMPLE_RATE * 6]
    score = fake_score(audio)
    verdict = "FAKE" if score >= 0.5 else "REAL"
    print(f"Score: {score:.6f} | Result: {verdict}")


if __name__ == "__main__":
    main()
