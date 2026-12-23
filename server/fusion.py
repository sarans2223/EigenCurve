"""Score fusion and colour state rules for VoiceShield."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional, Sequence

from server import config


def _build_reply(
    *,
    time: float,
    fake: Optional[float],
    mismatch: Optional[float],
    scam: Optional[float],
    state: str,
    reason: str,
    text: str,
    simulated: bool,
) -> Dict[str, Any]:
    """Format the standard API/WebSocket JSON payload."""
    return {
        "time": round(float(time), 2),
        "fake": None if fake is None else round(float(fake), 4),
        "mismatch": None if mismatch is None else round(float(mismatch), 4),
        "scam": None if scam is None else round(float(scam), 4),
        "state": state,
        "reason": reason,
        "text": text or "",
        "simulated": bool(simulated),
    }


def _collect_warnings(
    *,
    fake: Optional[float],
    mismatch: Optional[float],
    scam: Optional[float],
    mismatch_unavailable: bool,
    scam_unavailable: bool,
    simulated: bool,
) -> tuple[List[str], List[str]]:
    """Collect high-score warnings and unavailability notes."""
    high_reasons: List[str] = []
    unavail_reasons: List[str] = []

    if fake is not None and fake >= config.THRESHOLD:
        high_reasons.append(f"AI voice score high ({fake:.2f})")
    if mismatch is not None and mismatch >= config.MISMATCH_THRESHOLD:
        high_reasons.append(f"voice mismatch high ({mismatch:.2f})")
    if scam is not None and scam >= config.SCAM_THRESHOLD:
        high_reasons.append(f"scam speech score high ({scam:.2f})")

    if mismatch_unavailable:
        unavail_reasons.append("voice match unavailable")
    if scam_unavailable:
        unavail_reasons.append("scam check unavailable")
    if simulated:
        unavail_reasons.append("fake score simulated")

    return high_reasons, unavail_reasons


@dataclass
class LiveFusionState:
    """Stateful fusion evaluator for live WebSocket calls.

    Priority: unavailable, listening, red, yellow, green.
    """

    recent_fakes: Deque[bool] = field(
        default_factory=lambda: deque(maxlen=config.RED_CONSECUTIVE_HIGH)
    )
    in_red: bool = False
    consecutive_low: int = 0

    def reset(self) -> None:
        """Reset red latch and check history."""
        self.recent_fakes.clear()
        self.in_red = False
        self.consecutive_low = 0

    def evaluate(
        self,
        *,
        time: float,
        speech_seconds: float,
        fake: Optional[float] = None,
        fake_error: Optional[str] = None,
        mismatch: Optional[float] = None,
        mismatch_unavailable: bool = False,
        scam: Optional[float] = None,
        scam_unavailable: bool = False,
        text: str = "",
        simulated: bool = False,
        record_fake_check: bool = True,
    ) -> Dict[str, Any]:
        """Evaluate live call state using priority and hysteresis rules."""
        if scam is not None and scam >= config.SCAM_THRESHOLD:
            if fake is not None and fake_error is None and record_fake_check:
                is_fake_high = fake >= config.THRESHOLD
                self.recent_fakes.append(is_fake_high)
                if self.in_red:
                    if is_fake_high:
                        self.consecutive_low = 0
                    else:
                        self.consecutive_low += 1
                        if self.consecutive_low >= config.RED_CONSECUTIVE_LOW:
                            self.in_red = False
                            self.consecutive_low = 0
                elif (
                    len(self.recent_fakes) == config.RED_CONSECUTIVE_HIGH
                    and all(self.recent_fakes)
                ):
                    self.in_red = True
                    self.consecutive_low = 0
            return _build_reply(
                time=time,
                fake=fake,
                mismatch=mismatch,
                scam=scam,
                state="red",
                reason=f"Possible scam: {text or ''}",
                text=text,
                simulated=simulated,
            )

        # 1. unavailable: fake check cannot run
        if fake_error is not None or (
            speech_seconds >= config.MIN_SPEECH_SECONDS and fake is None
        ):
            reason = f"Fake voice check unavailable: {fake_error or 'model error'}"
            if mismatch_unavailable:
                reason += "; voice match unavailable"
            if scam_unavailable:
                reason += "; scam check unavailable"
            return _build_reply(
                time=time,
                fake=None,
                mismatch=mismatch,
                scam=scam,
                state="unavailable",
                reason=reason,
                text=text,
                simulated=False,
            )

        # 2. listening: less than 4 seconds of speech
        if speech_seconds < config.MIN_SPEECH_SECONDS:
            return _build_reply(
                time=time,
                fake=None,
                mismatch=mismatch,
                scam=scam,
                state="listening",
                reason=(
                    f"Listening for speech "
                    f"({speech_seconds:.1f}s / {config.MIN_SPEECH_SECONDS:.1f}s)"
                ),
                text=text,
                simulated=simulated,
            )

        # Update red latch only when a fresh fake check ran
        assert fake is not None
        is_fake_high = fake >= config.THRESHOLD
        if record_fake_check:
            self.recent_fakes.append(is_fake_high)
            if self.in_red:
                if is_fake_high:
                    self.consecutive_low = 0
                else:
                    self.consecutive_low += 1
                    if self.consecutive_low >= config.RED_CONSECUTIVE_LOW:
                        self.in_red = False
                        self.consecutive_low = 0
            else:
                if (
                    len(self.recent_fakes) == config.RED_CONSECUTIVE_HIGH
                    and all(self.recent_fakes)
                ):
                    self.in_red = True
                    self.consecutive_low = 0

        high_reasons, notes = _collect_warnings(
            fake=fake,
            mismatch=mismatch,
            scam=scam,
            mismatch_unavailable=mismatch_unavailable,
            scam_unavailable=scam_unavailable,
            simulated=simulated,
        )

        # 3. red: fake >= THRESHOLD in last 3 checks; stays until 3 low checks in a row
        if self.in_red:
            if is_fake_high:
                reason_parts = [
                    f"AI voice detected across last {config.RED_CONSECUTIVE_HIGH} checks"
                ]
            else:
                remaining = config.RED_CONSECUTIVE_LOW - self.consecutive_low
                reason_parts = [
                    f"Alert active from prior AI voice checks "
                    f"({self.consecutive_low}/{config.RED_CONSECUTIVE_LOW} low checks, "
                    f"{remaining} more needed to clear)"
                ]
            for extra in high_reasons:
                if not extra.startswith("AI voice score"):
                    reason_parts.append(extra)
            reason_parts.extend(notes)
            return _build_reply(
                time=time,
                fake=fake,
                mismatch=mismatch,
                scam=scam,
                state="red",
                reason="; ".join(reason_parts),
                text=text,
                simulated=simulated,
            )

        # 4. yellow: latest fake high, scam high, mismatch high, or partial check error
        has_error = mismatch_unavailable or scam_unavailable
        if high_reasons or has_error:
            reason_parts = high_reasons + notes
            return _build_reply(
                time=time,
                fake=fake,
                mismatch=mismatch,
                scam=scam,
                state="yellow",
                reason="; ".join(reason_parts) if reason_parts else "Caution advised",
                text=text,
                simulated=simulated,
            )

        # 5. green: otherwise (never green on an error)
        reason = "Voice appears natural"
        if simulated:
            reason = "Voice appears natural (simulated fake score)"
        return _build_reply(
            time=time,
            fake=fake,
            mismatch=mismatch,
            scam=scam,
            state="green",
            reason=reason,
            text=text,
            simulated=simulated,
        )


def evaluate_uploaded_clip(
    *,
    duration: float,
    fake_scores: Sequence[float],
    fake_error: Optional[str] = None,
    mismatch: Optional[float] = None,
    mismatch_unavailable: bool = False,
    scam: Optional[float] = None,
    scam_unavailable: bool = False,
    text: str = "",
    simulated: bool = False,
) -> Dict[str, Any]:
    """Evaluate an uploaded audio clip using rules.md clip rules.

    Uploaded clip: red if 3 windows in a row are high (or all windows if fewer than 3).
    """
    if scam is not None and scam >= config.SCAM_THRESHOLD:
        return _build_reply(
            time=duration,
            fake=max(fake_scores) if fake_scores else None,
            mismatch=mismatch,
            scam=scam,
            state="red",
            reason=f"Possible scam: {text or ''}",
            text=text,
            simulated=simulated,
        )

    # 1. unavailable: fake check cannot run
    if fake_error is not None:
        reason = f"Fake voice check unavailable: {fake_error}"
        if mismatch_unavailable:
            reason += "; voice match unavailable"
        if scam_unavailable:
            reason += "; scam check unavailable"
        return _build_reply(
            time=duration,
            fake=None,
            mismatch=mismatch,
            scam=scam,
            state="unavailable",
            reason=reason,
            text=text,
            simulated=False,
        )

    # 2. listening: no non-silent speech windows
    if not fake_scores:
        return _build_reply(
            time=duration,
            fake=None,
            mismatch=mismatch,
            scam=scam,
            state="listening",
            reason="No speech detected in audio clip",
            text=text,
            simulated=simulated,
        )

    peak_fake = max(fake_scores)
    high_flags = [score >= config.THRESHOLD for score in fake_scores]

    # 3. red: 3 consecutive high windows, or all windows high if fewer than 3
    n_windows = len(high_flags)
    if n_windows < config.RED_CONSECUTIVE_HIGH:
        is_red = all(high_flags)
    else:
        is_red = any(
            all(high_flags[i : i + config.RED_CONSECUTIVE_HIGH])
            for i in range(n_windows - config.RED_CONSECUTIVE_HIGH + 1)
        )

    high_reasons, notes = _collect_warnings(
        fake=peak_fake,
        mismatch=mismatch,
        scam=scam,
        mismatch_unavailable=mismatch_unavailable,
        scam_unavailable=scam_unavailable,
        simulated=simulated,
    )

    if is_red:
        if n_windows < config.RED_CONSECUTIVE_HIGH:
            lead = f"All {n_windows} speech window(s) show high AI voice score"
        else:
            lead = (
                f"{config.RED_CONSECUTIVE_HIGH} consecutive windows show high AI voice score"
            )
        extra = [r for r in high_reasons if not r.startswith("AI voice score")]
        reason_parts = [lead] + extra + notes
        return _build_reply(
            time=duration,
            fake=peak_fake,
            mismatch=mismatch,
            scam=scam,
            state="red",
            reason="; ".join(reason_parts),
            text=text,
            simulated=simulated,
        )

    # 4. yellow: any high score or failed voice match / scam check
    has_error = mismatch_unavailable or scam_unavailable
    if high_reasons or has_error:
        reason_parts = high_reasons + notes
        return _build_reply(
            time=duration,
            fake=peak_fake,
            mismatch=mismatch,
            scam=scam,
            state="yellow",
            reason="; ".join(reason_parts) if reason_parts else "Caution advised",
            text=text,
            simulated=simulated,
        )

    # 5. green: otherwise
    reason = "Voice appears natural"
    if simulated:
        reason = "Voice appears natural (simulated fake score)"
    return _build_reply(
        time=duration,
        fake=peak_fake,
        mismatch=mismatch,
        scam=scam,
        state="green",
        reason=reason,
        text=text,
        simulated=simulated,
    )
