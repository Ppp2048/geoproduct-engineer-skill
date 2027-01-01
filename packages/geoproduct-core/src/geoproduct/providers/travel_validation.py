"""Compare a route estimate with matched, operator-reviewed elapsed trips."""

import math
from statistics import fmean


def timing_errors(estimate_s: float, observations_s: list[float]) -> dict[str, float]:
    """Positive bias means an overestimate. Inputs must refer to the same route."""
    if not 1 <= len(observations_s) <= 10000:
        raise ValueError("Provide 1 to 10000 matched trip durations.")
    for seconds in (estimate_s, *observations_s):
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not 0 < seconds <= 604800
            or not math.isfinite(seconds)
        ):
            raise ValueError("Expected positive, finite trip seconds up to one week.")
    differences = [estimate_s - actual for actual in observations_s]
    return {
        "trips": len(differences),
        "estimate_s": estimate_s,
        "bias_s": fmean(differences),
        "mae_s": fmean(abs(delta) for delta in differences),
        "max_error_s": max(abs(delta) for delta in differences),
    }
