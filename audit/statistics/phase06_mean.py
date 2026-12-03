"""One-sample Student t diagnostic for an explicitly limited mean-return claim."""

import math

import numpy as np
from scipy import stats

from control.canonical import ControlError

METHOD_ID = "phase06-iid-mean-t"
METHOD_VERSION = "iid-gaussian-period-mean-v2"


def critical_values(n, pass_alpha, fail_alpha, family_size):
    # Bonferroni simultaneous bounds. Holm separately adjusts the marginal p-values.
    return (
        stats.t.isf(pass_alpha / family_size, n - 1),
        stats.t.isf(fail_alpha / family_size, n - 1) if fail_alpha else None,
    )


def measure(values, boundary, *, pass_alpha, fail_alpha, family_size, min_observed):
    if (
        any(type(x) not in {int, float} or not math.isfinite(x) for x in values)
        or type(boundary) not in {int, float}
        or not math.isfinite(boundary)
        or family_size not in {1, 3}
        or not 0 < pass_alpha <= 0.05
        or not 0 <= fail_alpha <= 0.05 - pass_alpha + 1e-12
        or not 2 <= min_observed <= len(values)
        or len(values) not in {128, 256}
    ):
        raise ControlError(
            "INCONCLUSIVE: unsupported or insufficient observations for mean t inference"
        )
    data = np.asarray(values, dtype=float)
    n = len(data)
    estimate = float(data.mean())
    se = float(data.std(ddof=1) / math.sqrt(n))
    if np.ptp(data) == 0 or not math.isfinite(se) or not se > 0:
        raise ControlError("INCONCLUSIVE: a positive finite standard error is required")
    t = (estimate - boundary) / se
    lower, upper = critical_values(n, pass_alpha, fail_alpha, family_size)
    return {
        "estimate": estimate,
        "n_observed": n,
        "standard_error": se,
        "statistic": float(t),
        "boundary": boundary,
        "interval": {
            "lower": float(estimate - lower * se),
            "upper": float(estimate + upper * se) if upper is not None else None,
        },
        "pass_raw_p": float(stats.t.sf(t, n - 1)),
        "fail_raw_p": float(stats.t.cdf(t, n - 1)) if fail_alpha else None,
    }


def design_power(n, standardized_gap, tail_alpha, family_size):
    quantile = stats.t.isf(tail_alpha / family_size, n - 1)
    return float(stats.nct.sf(quantile, n - 1, math.sqrt(n) * standardized_gap))


def bootstrap_precision(tail_probability, absolute_mcse):
    """Planning formula only; it does not establish confidence-interval coverage."""
    if not 0 < tail_probability < 1 or not 0 < absolute_mcse < tail_probability:
        raise ControlError("tail probability and MCSE tolerance are out of range")
    return max(
        math.ceil(1 / tail_probability) - 1,
        math.ceil(tail_probability * (1 - tail_probability) / absolute_mcse**2),
    )
