"""Speaker verification model interface (Member 5)."""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:
    import numpy as np


def mismatch_score(audio: np.ndarray, name: str) -> Optional[float]:
    """Return mismatch score in [0, 1] for 16 kHz mono float32 audio against enrolled name, or None."""
    raise NotImplementedError("models.speaker.mismatch_score is not implemented yet")


def list_speakers() -> List[str]:
    """Return the list of enrolled speaker names."""
    raise NotImplementedError("models.speaker.list_speakers is not implemented yet")
