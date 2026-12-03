"""Development-only contiguous group t diagnostic for a daily mean claim."""

import numpy as np
from scipy import stats

from control.canonical import ControlError

GROUPS = 8
SIZES = {1008, 2520}
TAIL_ALPHA = 0.025


def group_statistics(data):
    """Use equal contiguous blocks and the variation of their arithmetic means."""
    groups = np.asarray(data, dtype=float)
    n = groups.shape[-1]
    if n not in SIZES or not np.isfinite(groups).all():
        raise ControlError("INCONCLUSIVE: require a complete finite locked daily window")
    means = groups.reshape(*groups.shape[:-1], GROUPS, n // GROUPS).mean(axis=-1)
    estimate = means.mean(axis=-1)
    se = means.std(axis=-1, ddof=1) / np.sqrt(GROUPS)
    if not np.isfinite(estimate).all() or not np.isfinite(se).all() or np.any(
        (se <= 0) | (np.ptp(means, axis=-1) == 0)
    ):
        raise ControlError("INCONCLUSIVE: group variation must be positive and finite")
    return means, estimate, se


def diagnostic(values, boundary, family_size):
    data = np.asarray(values, dtype=float)
    if data.ndim != 1 or not np.isfinite(boundary) or family_size not in {1, 3}:
        raise ControlError("expected one series, finite boundary and locked family size")
    groups, estimate, se = group_statistics(data)
    critical = stats.t.isf(TAIL_ALPHA / family_size, GROUPS - 1)
    statistic = (estimate - boundary) / se
    return {
        "use": "DIAGNOSTIC_CANDIDATE_UNAPPROVED",
        "n_observed": len(data),
        "group_means": groups.tolist(),
        "estimate": float(estimate),
        "standard_error": float(se),
        "statistic": float(statistic),
        "interval": [float(estimate - critical * se), float(estimate + critical * se)],
        "pass_raw_p": float(stats.t.sf(statistic, GROUPS - 1)),
        "fail_raw_p": float(stats.t.cdf(statistic, GROUPS - 1)),
    }
