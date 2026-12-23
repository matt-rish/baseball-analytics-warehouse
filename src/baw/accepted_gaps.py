"""Finished games that differ from MLB's line score for a reason that a person has reviewed.

A game is accepted only with exactly the difference given here. Any other gap still blocks it.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AcceptedGap:
    gaps: str
    reason: str


BALK = "the winning run scored on a balk, which Savant does not list"
SWING_OFF = "the tied All-Star Game was decided by a home run swing-off"

ACCEPTED_GAPS = {
    663053: AcceptedGap("score 1-1 instead of 1-2", BALK),  # 2022-07-08
    717170: AcceptedGap("score 6-6 instead of 6-7", BALK),  # 2023-08-01
    716704: AcceptedGap("score 6-6 instead of 6-7", BALK),  # 2023-09-05
    778566: AcceptedGap("score 6-6 instead of 6-7", SWING_OFF),  # 2025-07-15
}
