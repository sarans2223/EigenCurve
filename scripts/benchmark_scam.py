"""Compare faster-whisper small and base on the supplied scam clips."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

import av
import numpy as np
from scipy.signal import resample_poly

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from models.scam import MODEL_DIRS, transcribe_and_score


def load_audio(path: Path) -> np.ndarray:
    chunks = []
    sample_rate = None
    with av.open(str(path)) as container:
        stream = next((item for item in container.streams if item.type == "audio"), None)
        if stream is None:
            raise ValueError(f"No audio stream in {path}")
        sample_rate = stream.codec_context.sample_rate
        for frame in container.decode(stream):
            samples = frame.to_ndarray()
            if np.issubdtype(samples.dtype, np.integer):
                samples = samples.astype(np.float32) / max(
                    abs(np.iinfo(samples.dtype).min), np.iinfo(samples.dtype).max
                )
            else:
                samples = samples.astype(np.float32)
            if samples.ndim == 2:
                samples = samples.mean(axis=0, dtype=np.float32)
            chunks.append(samples.reshape(-1))
    if not chunks:
        return np.empty(0, dtype=np.float32)
    audio = np.concatenate(chunks).astype(np.float32, copy=False)
    if sample_rate != 16000:
        from math import gcd

        divisor = gcd(int(sample_rate), 16000)
        audio = resample_poly(audio, 16000 // divisor, int(sample_rate) // divisor).astype(np.float32)
    return np.ascontiguousarray(audio, dtype=np.float32)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--clips", type=Path, nargs="*",
        default=[Path("demo/otp_english.wav.ogg"), Path("demo/otp_tamil.wav.ogg")],
    )
    parser.add_argument("--beam-size", type=int, default=1)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="cpu")
    args = parser.parse_args()
    os.environ["EIGENCURVE_WHISPER_DEVICE"] = args.device

    missing = [size for size, path in MODEL_DIRS.items() if not (path / "model.bin").is_file()]
    if missing:
        parser.error(
            "missing model weights for " + ", ".join(missing)
            + "; download base with scripts/download_models.py --only whisper-base"
        )

    audio_by_clip = {}
    for input_path in args.clips:
        path = input_path if input_path.is_absolute() else ROOT / input_path
        audio_by_clip[path.name] = load_audio(path)

    totals = {"small": 0.0, "base": 0.0}
    detections = {"small": True, "base": True}
    for size in ("small", "base"):
        print(f"MODEL {size} beam_size={args.beam_size} device={args.device}", flush=True)
        for clip_name, audio in audio_by_clip.items():
            score, transcript, load_seconds, transcription_seconds = transcribe_and_score(
                audio, model_size=size, beam_size=args.beam_size
            )
            totals[size] += load_seconds + transcription_seconds
            detected = score >= 0.5
            detections[size] = detections[size] and detected
            print(
                f"{clip_name}: load={load_seconds:.3f}s "
                f"transcription={transcription_seconds:.3f}s "
                f"score={score:.3f} detected={detected} transcript={transcript!r}",
                flush=True,
            )
        print(f"{size} total load + transcription: {totals[size]:.3f}s", flush=True)

    passing = [size for size in ("small", "base") if detections[size]]
    if not passing:
        print("RESULT: neither model detected both clips; keep the current small model and investigate phrases.")
        return 1
    fastest = min(passing, key=lambda size: totals[size])
    print(f"RESULT: keep {fastest}; it detected both clips and had the lower combined load + transcription time.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
