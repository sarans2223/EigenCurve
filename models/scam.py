"""Scam phrase detection model interface (Member 5)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Tuple

if TYPE_CHECKING:
    import numpy as np


def scam_score(audio: np.ndarray) -> Tuple[float, str]:
    """Return (scam_score in [0, 1], transcribed text) for 16 kHz mono float32 audio."""
    raise NotImplementedError("models.scam.scam_score is not implemented yet")
