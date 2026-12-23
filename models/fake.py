"""Fake/AI-generated voice detection model interface (Member 4)."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


def fake_score(audio: np.ndarray) -> float:
    """Return fake-voice probability in [0, 1] for 16 kHz mono float32 audio."""
    raise NotImplementedError("models.fake.fake_score is not implemented yet")
