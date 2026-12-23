"""Enroll a speaker by storing only an ECAPA voice embedding."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import numpy as np
import av
from scipy.signal import resample_poly

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from models.speaker import enroll_speaker


def load_audio(path: Path) -> np.ndarray:
    chunks = []
    with av.open(str(path)) as container:
        stream = next((item for item in container.streams if item.type == "audio"), None)
        if stream is None:
            raise ValueError(f"No audio stream in {path}")
        sample_rate = stream.codec_context.sample_rate
        for frame in container.decode(stream):
            samples = frame.to_ndarray()
            if np.issubdtype(samples.dtype, np.integer):
                samples = samples.astype(np.float32) / max(abs(np.iinfo(samples.dtype).min), np.iinfo(samples.dtype).max)
            else:
                samples = samples.astype(np.float32)
            if samples.ndim == 2:
                samples = samples.mean(axis=0 if samples.shape[0] <= 8 else 1, dtype=np.float32)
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
    parser.add_argument("name", help="speaker name to enroll")
    parser.add_argument("audio", type=Path, help="source speech audio file")
    args = parser.parse_args()

    audio_path = args.audio if args.audio.is_absolute() else ROOT / args.audio
    try:
        audio = load_audio(audio_path)
        stored_path = enroll_speaker(audio, args.name)
    except Exception as exc:
        parser.exit(1, f"Enrollment failed: {type(exc).__name__}: {exc}\n")
    print(f"Enrolled {args.name.strip()}; embedding saved to {stored_path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
