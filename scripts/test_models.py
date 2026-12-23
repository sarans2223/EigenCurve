"""Command-line smoke tests for voice matching and scam phrase scoring."""

from __future__ import annotations

import argparse
import base64
from pathlib import Path
import sys
import time

import numpy as np
import av
from scipy.signal import resample_poly

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from models.scam import scam_score
from models.speaker import EMBEDDINGS_DIR, enroll_speaker, list_speakers, mismatch_score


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


def resolve(value: Path) -> Path:
    return value if value.is_absolute() else ROOT / value


def timed_mismatch(audio: np.ndarray, name: str) -> tuple[float | None, float]:
    start = time.perf_counter()
    score = mismatch_score(audio, name)
    return score, time.perf_counter() - start


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="Pratiba", help="enrolled speaker name to compare")
    parser.add_argument("--enroll", type=Path, default=Path("demo/pratiba_enroll.wav.ogg"))
    parser.add_argument("--same", type=Path, default=Path("demo/pratiba_test.wav.ogg"))
    parser.add_argument("--different", type=Path, default=Path("demo/asmita_test.wav.ogg"))
    parser.add_argument("--scam", type=Path, nargs="*", default=[
        Path("demo/otp_english.wav.ogg"), Path("demo/otp_tamil.wav.ogg")
    ])
    args = parser.parse_args()

    encoded_name = base64.urlsafe_b64encode(args.name.strip().encode("utf-8")).decode("ascii").rstrip("=")
    embedding_file = EMBEDDINGS_DIR / f"{encoded_name}.npy"
    failed = False
    try:
        if args.name.casefold() not in {speaker.casefold() for speaker in list_speakers()}:
            start = time.perf_counter()
            enroll_speaker(load_audio(resolve(args.enroll)), args.name)
            print(f"enrolled {args.name!r} from {args.enroll}; time={time.perf_counter() - start:.3f}s")
        else:
            print(f"using existing enrollment for {args.name!r}")
    except Exception as exc:
        failed = True
        print(f"VOICE ENROLLMENT FAILED: {type(exc).__name__}: {exc}")
    else:
        results = {}
        for label, path in (("same-person", args.same), ("different-person", args.different)):
            try:
                audio = load_audio(resolve(path))
                score, elapsed = timed_mismatch(audio, args.name)
                results[label] = score
                print(f"{label} mismatch={score if score is not None else 'None'} time={elapsed:.3f}s (model already loaded)")
            except Exception as exc:
                failed = True
                print(f"VOICE MATCH FAILED ({label}): {type(exc).__name__}: {exc}")
        print("current threshold=0.7")
        same_score = results.get("same-person")
        different_score = results.get("different-person")
        if same_score is not None and different_score is not None:
            if same_score < different_score:
                threshold = 0.7
                same_flag = same_score >= threshold
                different_flag = different_score >= threshold
                print(f"at 0.7: same-person flagged={same_flag}; different-person flagged={different_flag}")
                if same_score < threshold <= different_score:
                    print("threshold guidance: 0.7 separates this pair; more speakers are needed to recommend a cutoff")
                else:
                    provisional = (same_score + different_score) / 2.0
                    print(
                        "threshold guidance: 0.7 does not separate this pair; "
                        f"provisional midpoint={provisional:.3f} (one pair only; validate before use)"
                    )
            else:
                print("threshold guidance: sample pair does not support a reliable cutoff")

    scam_model_loaded = False
    for scam_path in args.scam:
        try:
            audio = load_audio(resolve(scam_path))
            start = time.perf_counter()
            score, heard = scam_score(audio)
            elapsed = time.perf_counter() - start
            timing = "model load + inference" if not scam_model_loaded else "inference (model loaded)"
            scam_model_loaded = True
            print(f"scam {scam_path}: score={score:.3f} time={elapsed:.3f}s ({timing}) text={heard!r}")
        except Exception as exc:
            failed = True
            print(f"SCAM FAILED {scam_path}: {type(exc).__name__}: {exc}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
