"""In-memory audio buffering, PCM decoding, silence detection, and clip loading."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import List

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from server import config


def pcm16le_to_float32(pcm_bytes: bytes) -> np.ndarray:
    """Convert 16-bit little-endian PCM bytes to float32 samples in [-1.0, 1.0]."""
    usable_len = len(pcm_bytes) - (len(pcm_bytes) % config.SAMPLE_WIDTH_BYTES)
    if usable_len <= 0:
        return np.empty(0, dtype=np.float32)
    samples = np.frombuffer(pcm_bytes[:usable_len], dtype="<i2").astype(np.float32)
    samples /= 32768.0
    np.clip(samples, -1.0, 1.0, out=samples)
    return samples


def compute_rms(audio: np.ndarray) -> float:
    """Return the root-mean-square amplitude of a float32 audio array."""
    if audio.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def is_silent(audio: np.ndarray, threshold: float = config.SILENCE_RMS_THRESHOLD) -> bool:
    """Return True if the audio segment is below the volume threshold."""
    return compute_rms(audio) < threshold


def _to_mono_float32(samples: np.ndarray) -> np.ndarray:
    """Ensure audio array is 1D mono float32 clipped to [-1.0, 1.0]."""
    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim > 1:
        arr = np.mean(arr, axis=1, dtype=np.float32)
    if arr.size > 0:
        np.clip(arr, -1.0, 1.0, out=arr)
    return np.ascontiguousarray(arr, dtype=np.float32)


def _resample_to_target(audio: np.ndarray, orig_sr: int, target_sr: int = config.SAMPLE_RATE) -> np.ndarray:
    """Resample 1D float32 audio to target_sr."""
    if audio.size == 0 or orig_sr == target_sr:
        return audio
    gcd = int(np.gcd(orig_sr, target_sr))
    up = target_sr // gcd
    down = orig_sr // gcd
    resampled = resample_poly(audio, up, down).astype(np.float32)
    np.clip(resampled, -1.0, 1.0, out=resampled)
    return np.ascontiguousarray(resampled, dtype=np.float32)


def _decode_with_ffmpeg(data: bytes, ext: str) -> np.ndarray:
    """Decode audio bytes using ffmpeg into 16 kHz mono float32 PCM."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg is required to decode this audio format but was not found on PATH")

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name

        cmd = [
            ffmpeg_bin,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            tmp_path,
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(config.SAMPLE_RATE),
            "-f",
            "f32le",
            "pipe:1",
        ]
        proc = subprocess.run(cmd, capture_output=True, check=False)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise ValueError(f"ffmpeg failed to decode {ext} audio: {err or 'unknown error'}")

        audio = np.frombuffer(proc.stdout, dtype="<f4").copy()
        if audio.size > 0:
            np.clip(audio, -1.0, 1.0, out=audio)
        return np.ascontiguousarray(audio, dtype=np.float32)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def load_audio_bytes(data: bytes, filename: str) -> np.ndarray:
    """Load wav, mp3, ogg, or m4a bytes into 16 kHz mono float32 audio in [-1, 1]."""
    ext = Path(filename or "").suffix.lower()
    if ext not in config.SUPPORTED_AUDIO_EXTENSIONS:
        supported = ", ".join(sorted(config.SUPPORTED_AUDIO_EXTENSIONS))
        raise ValueError(f"Unsupported audio format '{ext or 'unknown'}'. Supported: {supported}")

    if not data:
        raise ValueError("Uploaded audio file is empty")

    if ext in {".wav", ".ogg"}:
        try:
            samples, orig_sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
            mono = _to_mono_float32(samples)
            return _resample_to_target(mono, int(orig_sr), config.SAMPLE_RATE)
        except Exception:
            # Fall back to ffmpeg for compressed or non-standard wav/ogg containers
            pass

    return _decode_with_ffmpeg(data, ext)


def slice_speech_windows(
    audio: np.ndarray,
    sample_rate: int = config.SAMPLE_RATE,
    window_seconds: float = config.WINDOW_SECONDS,
    hop_seconds: float = config.ANALYZE_HOP_SECONDS,
    silence_threshold: float = config.SILENCE_RMS_THRESHOLD,
) -> List[np.ndarray]:
    """Slice an audio clip into non-silent analysis windows."""
    if audio.size == 0:
        return []

    win_samples = int(round(window_seconds * sample_rate))
    hop_samples = max(1, int(round(hop_seconds * sample_rate)))

    if audio.size <= win_samples:
        if is_silent(audio, silence_threshold):
            return []
        return [np.ascontiguousarray(audio, dtype=np.float32)]

    windows: List[np.ndarray] = []
    start = 0
    while start + win_samples <= audio.size:
        seg = audio[start : start + win_samples]
        if not is_silent(seg, silence_threshold):
            windows.append(np.ascontiguousarray(seg, dtype=np.float32))
        start += hop_samples

    # Include tail segment if significant remainder wasn't covered as a full window
    last_covered_end = start - hop_samples + win_samples
    if last_covered_end < audio.size:
        tail = audio[audio.size - win_samples :]
        if not is_silent(tail, silence_threshold):
            windows.append(np.ascontiguousarray(tail, dtype=np.float32))

    return windows


class AudioBuffer:
    """Rolling in-memory audio buffer for live WebSocket PCM streams."""

    def __init__(
        self,
        sample_rate: int = config.SAMPLE_RATE,
        max_seconds: float = config.MAX_BUFFER_SECONDS,
        silence_threshold: float = config.SILENCE_RMS_THRESHOLD,
    ) -> None:
        self.sample_rate = sample_rate
        self.max_samples = int(round(max_seconds * sample_rate))
        self.silence_threshold = silence_threshold
        self._pcm_residue = b""
        self._ring = np.empty(0, dtype=np.float32)
        self.total_samples = 0
        self.speech_samples = 0

    @property
    def elapsed_seconds(self) -> float:
        """Total audio stream duration received so far in seconds."""
        return self.total_samples / self.sample_rate

    @property
    def speech_seconds(self) -> float:
        """Accumulated non-silent speech duration received so far in seconds."""
        return self.speech_samples / self.sample_rate

    def append_pcm(self, pcm_bytes: bytes) -> bool:
        """Append raw 16-bit LE PCM bytes and return True if the chunk contains speech."""
        combined = self._pcm_residue + pcm_bytes
        usable_len = len(combined) - (len(combined) % config.SAMPLE_WIDTH_BYTES)
        self._pcm_residue = combined[usable_len:]
        if usable_len <= 0:
            return False

        chunk = pcm16le_to_float32(combined[:usable_len])
        self.total_samples += chunk.size

        chunk_has_speech = not is_silent(chunk, self.silence_threshold)
        if chunk_has_speech:
            self.speech_samples += chunk.size

        if self._ring.size == 0:
            self._ring = chunk
        else:
            self._ring = np.concatenate((self._ring, chunk))

        if self._ring.size > self.max_samples:
            self._ring = self._ring[-self.max_samples :]

        return chunk_has_speech

    def get_window(self, seconds: float) -> np.ndarray:
        """Return up to the latest `seconds` of buffered float32 audio."""
        n_samples = int(round(seconds * self.sample_rate))
        if n_samples <= 0 or self._ring.size == 0:
            return np.empty(0, dtype=np.float32)
        if self._ring.size <= n_samples:
            return np.ascontiguousarray(self._ring, dtype=np.float32)
        return np.ascontiguousarray(self._ring[-n_samples:], dtype=np.float32)
