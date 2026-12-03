"""Minimal published-formula adapters for PSR/DSR and CSCV (no vendor code copied)."""

from itertools import combinations
from math import comb

import numpy as np
import pandas as pd
from scipy import stats

from audit.adapters.evidence import EvidenceError
from audit.statistics.base import vector

EULER_MASCHERONI = 0.5772156649015329


def psr_from_moments(sr, n, skew, kurtosis_pearson, threshold):
    # Bailey and López de Prado, DSR paper Eq. (2), replacing the floor for PSR.
    if type(n) is not int or n < 4 or not np.isfinite([sr, skew, kurtosis_pearson, threshold]).all():
        raise EvidenceError("finite per-period Sharpe and moments with at least four samples required")
    if kurtosis_pearson < skew**2 + 1 - 1e-10:
        raise EvidenceError("incoherent skew/ordinary kurtosis or excess kurtosis input")
    variance = 1 - skew * sr + (kurtosis_pearson - 1) * sr**2 / 4
    if variance <= 0:
        raise EvidenceError("published Sharpe sampling variance is not positive")
    z = (sr - threshold) * np.sqrt((n - 1) / variance)
    return float(stats.norm.cdf(z))


def expected_max_sharpe(variance, trials):
    # DSR paper Eq. (1), zero-centered null across the independent-equivalent trials.
    if not np.isfinite([variance, trials]).all() or variance < 0 or trials < 1:
        raise EvidenceError("invalid trial variance or effective trial count")
    if trials == 1:   # limiting single draw under zero-centered null
        return 0.0
    return float(np.sqrt(variance) * (
        (1 - EULER_MASCHERONI) * stats.norm.isf(1 / trials)
        + EULER_MASCHERONI * stats.norm.isf(1 / (trials * np.e))
    ))


def sharpe_selection(returns, *, selected, family, family_ref, frequency, minimum_sharpe,
                     effective_trials, dependence_basis, trials_basis, min_observations):
    if not isinstance(returns, pd.DataFrame) or list(returns.columns) != list(family):
        raise EvidenceError("full aligned candidate frame with the pre-registered column order required")
    if not returns.index.is_unique or not returns.index.is_monotonic_increasing:
        raise EvidenceError("candidate dates must be ordered and unique")
    if len(set(family)) != len(family) or selected not in family or not family_ref or not trials_basis:
        raise EvidenceError("complete candidate search provenance required")
    if not dependence_basis or type(min_observations) is not int or min_observations < 4:
        raise EvidenceError("declare dependence applicability and minimum observations")
    trial_counts = vector(effective_trials, "registered effective trial sensitivity")
    if (trial_counts < 1).any() or (trial_counts > len(family)).any():
        raise EvidenceError("effective trials must be supported by the full family")
    if len(family) > 1 and len(set(trial_counts)) < 2:
        raise EvidenceError("multi-candidate selection requires a justified sensitivity range")
    if len(family) > 1 and min(trial_counts) == max(trial_counts) == 1:
        raise EvidenceError("cannot silently assume one independent trial")
    x = np.column_stack([vector(returns[col], col, min_observations) for col in family])
    sd = x.std(axis=0, ddof=1)
    if (sd <= 0).any():
        raise EvidenceError("zero variance candidate cannot be silently removed")
    sr = x.mean(axis=0) / sd
    variance = float(sr.var(ddof=1)) if len(family) > 1 else 0.0
    i = family.index(selected)
    skew = float(stats.skew(x[:, i], bias=True))
    kurtosis = float(stats.kurtosis(x[:, i], fisher=False, bias=True))
    correlation = returns.corr()
    psr = psr_from_moments(float(sr[i]), len(x), skew, kurtosis, minimum_sharpe)
    sensitivity = []
    for n_trials in sorted(set(trial_counts)):
        threshold = expected_max_sharpe(variance, n_trials)
        sensitivity.append({"effective_trials": float(n_trials), "selection_threshold": threshold,
                            "dsr_zero_null": psr_from_moments(float(sr[i]), len(x), skew, kurtosis, threshold),
                            "psr_at_max_of_economic_and_selection_floor":
                                psr_from_moments(float(sr[i]), len(x), skew, kurtosis, max(threshold, minimum_sharpe))})
    return {
        "method": "Bailey–López de Prado Eq. (1)–(2)", "frequency": frequency, "n": len(x),
        "applicability": "DIAGNOSTIC", "dependence": dependence_basis, "trials_basis": trials_basis,
        "family_ref": family_ref, "selected": selected, "actual_candidates": len(family),
        "sharpe_unit": "per-period cash-excess simple returns, sample SD",
        "sharpe_each": dict(zip(family, sr.tolist())), "across_candidate_sharpe_variance": variance,
        "correlation": correlation.to_dict(), "skew_central_moment": skew, "pearson_kurtosis": kurtosis,
        "minimum_sharpe": minimum_sharpe, "psr_economic_floor": psr, "sensitivity": sensitivity,
    }


def cscv(returns, *, family, family_ref, frequency, slices, metric, upstream_exposure, max_partitions):
    # Bailey et al., Algorithm 2.3: even equal blocks, complement, r/(N+1), logit.
    if not isinstance(returns, pd.DataFrame) or list(returns.columns) != list(family):
        raise EvidenceError("CSCV requires aligned, complete candidate columns")
    if len(family) < 2 or len(set(family)) != len(family) or not family_ref:
        raise EvidenceError("CSCV requires a complete search family, not only the winner")
    if not returns.index.is_unique or not returns.index.is_monotonic_increasing:
        raise EvidenceError("CSCV timestamps must be ordered and unique")
    if upstream_exposure not in {"PREDEFINED", "TRAINED_PER_FOLD", "FULL_SAMPLE", "UNKNOWN"}:
        raise EvidenceError("declare whether candidate design was exposed to the complete sample")
    if upstream_exposure == "TRAINED_PER_FOLD":
        raise EvidenceError("a single precomputed T×N matrix cannot represent split-specific retraining")
    x = np.column_stack([vector(returns[col], col, 4) for col in family])
    if (type(slices) is not int or slices < 2 or slices % 2 or len(x) % slices
            or len(x) // slices < 2):
        raise EvidenceError("use an even count of equal contiguous blocks with at least two periods each")
    if type(max_partitions) is not int or comb(slices, slices // 2) > max_partitions:
        raise EvidenceError("registered CSCV combination budget exceeded")
    if metric not in {"mean_return", "sharpe_per_period"}:
        raise EvidenceError("CSCV needs a registered, additive-order-insensitive slice metric")

    def measure(rows):
        mean = rows.mean(axis=0)
        if metric == "mean_return":
            return mean
        sd = rows.std(axis=0, ddof=1)
        if (sd <= 0).any():
            raise EvidenceError("undefined slice Sharpe; candidate/partition cannot be removed")
        return mean / sd

    blocks = np.split(x, slices)
    results = []
    for indices in combinations(range(slices), slices // 2):
        complement = tuple(i for i in range(slices) if i not in indices)
        insample = measure(np.concatenate([blocks[i] for i in indices]))
        outsample = measure(np.concatenate([blocks[i] for i in complement]))
        ties = [i for i, score in enumerate(insample) if score == insample.max()]
        winner = min(ties, key=lambda i: family[i])
        rank = float(stats.rankdata(outsample, method="average")[winner])
        logit = float(np.log(rank / (len(family) + 1 - rank)))
        results.append({"is_blocks": list(indices), "oos_blocks": list(complement), "winner": family[winner],
                        "is_ties": len(ties), "oos_rank": rank, "logit": logit,
                        "is_performance": float(insample[winner]), "oos_performance": float(outsample[winner])})
    n = len(results)
    return {
        "method": "CSCV Algorithm 2.3", "frequency": frequency, "n": len(x),
        "applicability": "DIAGNOSTIC" if upstream_exposure == "PREDEFINED" else "LIMITED_UPSTREAM_EXPOSURE",
        "dependence": "overlapping partitions share observations; no iid partition p-value",
        "upstream_exposure": upstream_exposure, "family": list(family), "family_ref": family_ref,
        "slices": slices, "score": metric, "ties": "canonical ID in IS; average exact ranks in OOS",
        "pbo": sum(result["logit"] <= 0 for result in results) / n,
        "mean_degradation_oos_minus_is": float(np.mean([result["oos_performance"] - result["is_performance"] for result in results])),
        "oos_negative_performance_fraction": sum(result["oos_performance"] < 0 for result in results) / n,
        "partitions": results,
    }
