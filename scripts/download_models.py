"""Download the project models independently, reporting every result."""

from __future__ import annotations

import os
import argparse
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models_cache"


def _status(name: str, action) -> None:
    try:
        location = action()
        print(f"OK: {name} -> {location}")
    except Exception as exc:  # Keep later model downloads independent.
        print(f"FAILED: {name}: {type(exc).__name__}: {exc}", file=sys.stderr)


def _download_hf(repo_id: str) -> Path:
    from huggingface_hub import snapshot_download

    destination = MODEL_DIR / repo_id.replace("/", "--")
    destination.mkdir(parents=True, exist_ok=True)
    snapshot_download(repo_id=repo_id, local_dir=str(destination))
    return destination


def _download_whisper(size: str = "small") -> Path:
    from huggingface_hub import snapshot_download
    from faster_whisper import WhisperModel

    if size not in {"small", "base"}:
        raise ValueError(f"Unsupported Whisper size: {size}")
    destination = MODEL_DIR / f"faster-whisper-{size}"
    destination.mkdir(parents=True, exist_ok=True)
    # local_dir materializes ordinary files (including on Windows), not cache symlinks.
    snapshot_download(repo_id=f"Systran/faster-whisper-{size}", local_dir=str(destination))
    # Load once to verify that the downloaded model files are usable.
    WhisperModel(str(destination), device="cpu", compute_type="int8")
    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        choices=("fake", "speaker", "whisper", "whisper-base", "whisper-small"),
        help="download only this model (default: download all three)",
    )
    args = parser.parse_args()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    # Prefer copies on Windows: turn off HF's symlink-based cache strategy.
    if os.name == "nt":
        os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        cache_dir = MODEL_DIR / "hf_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(cache_dir)
        os.environ["HF_HUB_CACHE"] = str(cache_dir / "hub")

    downloads = {
        "fake":
            lambda: _download_hf("abhishtagatya/wav2vec2-base-960h-asv19-deepfake"),
        "speaker":
            lambda: _download_hf("speechbrain/spkrec-ecapa-voxceleb"),
        "whisper": lambda: _download_whisper("base"),
        "whisper-base": lambda: _download_whisper("base"),
        "whisper-small": lambda: _download_whisper("small"),
    }
    if args.only:
        downloads = {args.only: downloads[args.only]}
    failed = False
    with ThreadPoolExecutor(max_workers=len(downloads)) as executor:
        futures = {executor.submit(action): name for name, action in downloads.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                print(f"OK: {name} -> {future.result()}", flush=True)
            except Exception as exc:
                failed = True
                print(f"FAILED: {name}: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
