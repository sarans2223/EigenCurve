"""Configuration constants for the VoiceShield backend server."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"

# Server settings
HOST = "127.0.0.1"
PORT = 8000

# Audio stream settings (16 kHz mono 16-bit little-endian PCM)
SAMPLE_RATE = 16000
SAMPLE_WIDTH_BYTES = 2
CHUNK_SECONDS = 1.0
CHUNK_SAMPLES = int(SAMPLE_RATE * CHUNK_SECONDS)
CHUNK_BYTES = CHUNK_SAMPLES * SAMPLE_WIDTH_BYTES

# Windowing and timing
MIN_SPEECH_SECONDS = 4.0
WINDOW_SECONDS = 4.0
WINDOW_SAMPLES = int(SAMPLE_RATE * WINDOW_SECONDS)
SCAM_INTERVAL_SECONDS = 6.0
SCAM_WINDOW_SECONDS = 10.0
SCAM_WARNING_HOLD_SECONDS = 15.0
MAX_BUFFER_SECONDS = 10.0
ANALYZE_HOP_SECONDS = 1.0

# Silence gate (RMS over float32 audio in [-1, 1])
SILENCE_RMS_THRESHOLD = 0.005

# Classification thresholds and state rules (from rules.md)
THRESHOLD = 0.5
MISMATCH_THRESHOLD = 0.7
SCAM_THRESHOLD = 0.5
RED_CONSECUTIVE_HIGH = 3
RED_CONSECUTIVE_LOW = 3

# Dummy score returned only while models.fake.fake_score raises NotImplementedError
SIMULATED_FAKE_SCORE = 0.15

# Supported upload formats for /analyze
SUPPORTED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".ogg", ".m4a"}
