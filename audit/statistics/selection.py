"""Minimal published-formula adapters for PSR/DSR and CSCV (no vendor code copied)."""

from itertools import combinations
from math import comb

import numpy as np
import pandas as pd
from scipy import integrate, special, stats

from audit.adapters.evidence import EvidenceError
from audit.statistics.base import vector

SELECTION_FLOOR_VERSION = "normal-maximum-survival-v1"
LEGACY_APPROXIMATION = "paper-asymptotic-v1"
EULER_MASCHERONI = 0.5772156649015329


def psr_from_moments(sr, n, skew, kurtosis_pearson, threshold, *,
                     sharpe_basis="PER_PERIOD", kurtosis_convention="PEARSON"):
    if sharpe_basis != "PER_PERIOD" or kurtosis_convention != "PEARSON":
        raise EvidenceError("PSR requires per-period Sharpe and ordinary Pearson kurtosis")
    # Bailey and López de Prado, DSR paper Eq. (2), replacing the floor for PSR.
    if type(n) is not int or n < 4 or not np.isfinite([sr, skew, kurtosis_pearson, threshold]).all():
        raise EvidenceError("finite per-period Sharpe and moments with at least four samples required")
    if kurtosis_pearson < skew**2 + 1 - 1e-10:
        raise EvidenceError("incoherent skew/ordinary kurtosis or excess kurtosis input")
    variance = 1 - skew * sr + (kurtosis_pearson - 1) * sr**2 / 4
    if not np.isfinite(variance) or variance <= 0:
        raise EvidenceError("published Sharpe sampling variance is not positive")
    z = (sr - threshold) * np.sqrt((n - 1) / variance)
    return float(stats.norm.cdf(z))


def expected_max_sharpe(variance, trials, *, version=SELECTION_FLOOR_VERSION):
    """Expected zero-centered normal maximum, with explicitly versioned historical approximation."""
    if not np.isfinite([variance, trials]).all() or variance < 0 or trials < 1:
        raise EvidenceError("invalid trial variance or effective trial count")
    if version not in {SELECTION_FLOOR_VERSION, LEGACY_APPROXIMATION}:
        raise EvidenceError("unknown DSR selection-floor version")
    if trials == 1 or variance == 0:
        return 0.0  # E[one centered normal draw], or a degenerate centered distribution.
    if version == LEGACY_APPROXIMATION:
        if trials != int(trials) or trials < 2:
            raise EvidenceError("historical asymptotic approximation is restricted to integer reference trials")
        return float(np.sqrt(variance) * (
            (1 - EULER_MASCHERONI) * stats.norm.isf(1 / trials)
            + EULER_MASCHERONI * stats.norm.isf(1 / (trials * np.e))
        ))

    # E[X] = integral_0^inf {1-F(x)-F(-x)} dx, F(x)=Phi(x)^m.
    # Re-express relative to m=1 to avoid tail cancellation close to one.
    def survival_difference(x):
        a, b = special.log_ndtr(x), special.log_ndtr(-x)
        return -np.exp(a)*np.expm1((trials-1)*a) - np.exp(b)*np.expm1((trials-1)*b)

    expectation, error = integrate.quad(survival_difference, 0, np.inf, epsabs=1e-12, epsrel=1e-11)
    threshold = float(np.sqrt(variance) * expectation)
    if not np.isfinite(threshold) or threshold < 0 or error > max(1e-10, 1e-9 * expectation):
        raise EvidenceError("normal-maximum quadrature did not reliably estimate the selection floor")
    return threshold


def sharpe_selection(returns, *, selected, family, family_ref, frequency, minimum_sharpe,
                     effective_trials, dependence_basis, trials_basis, min_observations,
                     sharpe_basis="PER_PERIOD", family_experiments=None):
    if sharpe_basis != "PER_PERIOD" or not isinstance(frequency, str) or not frequency.strip():
        raise EvidenceError("declare the actual per-period Sharpe frequency")
    if family_experiments is not None and (
        set(family_experiments) != set(family) or any(not ids for ids in family_experiments.values())
    ):
        raise EvidenceError("candidate experiment history is incomplete")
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
    trial_counts = sorted(set(trial_counts))
    values = {}
    sharpe_each = dict.fromkeys(family)
    unavailable = {}
    for name in family:
        try:
            sample = vector(returns[name], name, min_observations)
            sd = sample.std(ddof=1)
            score = sample.mean() / sd if sd > 0 and np.ptp(sample) > 0 else np.nan
            if not np.isfinite(score):
                raise EvidenceError("constant or numerically invalid variance")
        except EvidenceError as exc:
            unavailable[name] = str(exc)
        else:
            values[name] = sample
            sharpe_each[name] = float(score)
    selected_values = values.get(selected)
    psr = skew = kurtosis = None
    if selected_values is not None:
        skew = float(stats.skew(selected_values, bias=True))
        kurtosis = float(stats.kurtosis(selected_values, fisher=False, bias=True))
        psr = psr_from_moments(sharpe_each[selected], len(returns), skew, kurtosis, minimum_sharpe)
    variance = None if unavailable else float(np.var(list(sharpe_each.values()), ddof=1)) if len(family)>1 else 0.0
    sensitivity = []
    reason = None
    if unavailable:
        reason = "INCOMPLETE_ESTIMABLE_FAMILY"
    elif len(family) > 1 and (not np.isfinite(variance) or variance <= 0):
        reason = "NO_ESTIMABLE_ACROSS_CANDIDATE_VARIANCE"
    else:
        for count in trial_counts:
            threshold = expected_max_sharpe(variance, count)
            sensitivity.append({"effective_trials": float(count), "selection_threshold": threshold,
                                "trial_interpretation": "ONE_CENTERED_DRAW" if count == 1 else
                                    "INDEPENDENT_NORMAL_REFERENCE" if count == int(count) else "FRACTIONAL_CDF_EXTENSION",
                                "dsr_zero_null": psr_from_moments(sharpe_each[selected], len(returns), skew, kurtosis, threshold),
                                "psr_at_max_of_economic_and_selection_floor": psr_from_moments(
                                    sharpe_each[selected], len(returns), skew, kurtosis, max(threshold, minimum_sharpe)),
                                })
    correlation = pd.DataFrame(values).corr().reindex(index=family, columns=family)
    return {
        "method": "PSR Eq. (2) + normal-maximum integral", "algorithm_version": SELECTION_FLOOR_VERSION,
        "frequency": frequency, "n": len(returns), "applicability": "DIAGNOSTIC",
        "selection_status": "INCONCLUSIVE" if reason else "AVAILABLE",
        "selection_limitation": reason, "dependence": dependence_basis, "trials_basis": trials_basis,
        "model_limit": "independent centered Gaussian reference; fractional CDF extension and effective counts are sensitivity models, not a correlated-search law",
        "psr_limit": "unadjusted period observation count; serial dependence is not corrected",
        "family_ref": family_ref, "family": list(family), "family_experiments": family_experiments,
        "selected": selected, "actual_candidates": len(family),
        "sharpe_unit": "per-period cash-excess simple returns, sample SD",
        "sharpe_each": sharpe_each, "unavailable_candidates": unavailable,
        "across_candidate_sharpe_variance": variance,
        "correlation": correlation.astype(object).where(correlation.notna(), None).to_dict(),
        "skew_central_moment": skew, "pearson_kurtosis": kurtosis,
        "minimum_sharpe": minimum_sharpe, "psr_economic_floor": psr, "sensitivity": sensitivity,
    }


def cscv(returns, *, family, family_ref, frequency, slices, metric, upstream_exposure, max_partitions,
         tie_rule="CANONICAL_ID_AVERAGE_RANK", zero_logit_rule="COUNT_AS_OVERFIT"):
    if tie_rule != "CANONICAL_ID_AVERAGE_RANK" or zero_logit_rule != "COUNT_AS_OVERFIT":
        raise EvidenceError("unsupported preregistered CSCV tie or zero-logit rule")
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
            raise EvidenceError("undefined slice Sharpe; retain candidates: " + ", ".join(name for name, sigma in zip(family, sd) if sigma <= 0))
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
        "slices": slices, "score": metric, "ties": tie_rule, "zero_logit_rule": zero_logit_rule,
        "independent_final_validation": False,
        "pbo": sum(result["logit"] <= 0 for result in results) / n,
        "mean_degradation_oos_minus_is": float(np.mean([result["oos_performance"] - result["is_performance"] for result in results])),
        "oos_negative_performance_fraction": sum(result["oos_performance"] < 0 for result in results) / n,
        "partitions": results,
    }
