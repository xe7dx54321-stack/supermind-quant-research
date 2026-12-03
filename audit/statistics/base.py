"""Statsmodels and SciPy adapters with explicit estimation assumptions."""

import math

import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.api as sm
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.power import TTestPower

from audit.adapters.evidence import EvidenceError, finite


def vector(values, name, minimum=1):
    result = finite(values, name, minimum)
    if result.ndim != 1:
        raise EvidenceError(f"{name}: expected a one-dimensional series")
    return result


def matrix(values, name, minimum=1):
    result = finite(values, name, minimum)
    if result.ndim != 2 or result.shape[1] == 0:
        raise EvidenceError(f"{name}: expected one or more aligned columns")
    return result


def check_probability(value, name):
    if not 0 < value < 1:
        raise EvidenceError(f"{name} must be in (0,1)")


def describe(values, *, frequency, unit="period_return", ac_lags=5):
    x = vector(values, "returns", 4)
    if type(ac_lags) is not int or not 0 <= ac_lags < len(x):
        raise EvidenceError("diagnostic autocorrelation lags must be within sample length")
    sd = float(x.std(ddof=1))
    return {
        "method": "sample_moments", "frequency": frequency, "n": len(x), "unit": unit,
        "applicability": "DESCRIPTIVE", "dependence": "autocorrelation uses observed ordered periods",
        "mean": float(x.mean()), "median": float(np.median(x)), "std": sd,
        "skew": float(stats.skew(x, bias=False)) if sd else None,
        "kurtosis_pearson": float(stats.kurtosis(x, fisher=False, bias=False)) if sd else None,
        "autocorrelation": [
            float(pd.Series(x).autocorr(lag)) if sd and len(x) - lag >= 2
            and x[:-lag].std() and x[lag:].std() else None for lag in range(1, ac_lags + 1)
        ],
    }


def hac_regression(y, regressors=None, *, frequency, maxlags, overlap, alpha, alternative,
                   null_effect=0.0, kernel="bartlett", small_sample=True, use_t=False,
                   dependence_justified=False):
    """OLS intercept or factor regression. Test the intercept versus the registered effect."""
    labelled_outcome = isinstance(y, pd.Series)
    if labelled_outcome and (not y.index.is_unique or not y.index.is_monotonic_increasing):
        raise EvidenceError("return indices must be ordered and unique")
    if regressors is not None:
        labelled_regressors = isinstance(regressors, pd.DataFrame)
        if labelled_outcome != labelled_regressors:
            raise EvidenceError("mixed labelled and positional regression inputs cannot establish date alignment")
        if labelled_outcome and not y.index.equals(regressors.index):
            raise EvidenceError("return and regressor indices differ")
    y = vector(y, "outcome", 4)
    n = len(y)
    check_probability(alpha, "alpha")
    if any(type(value) is not int for value in (overlap, maxlags)):
        raise EvidenceError("HAC lags and overlap must be integer session counts")
    if not (1 <= overlap <= maxlags + 1 < n) or kernel not in {"bartlett", "uniform"}:
        raise EvidenceError("HAC bandwidth must cover label overlap and leave observations")
    if alternative not in {"greater", "less", "two-sided"}:
        raise EvidenceError("invalid test direction")
    if not dependence_justified or not np.isfinite(null_effect):
        raise EvidenceError("document dependence assumptions and finite effect before HAC")
    if np.ptp(y) == 0:
        raise EvidenceError("constant outcome has no estimable variance")
    x = np.ones((n, 1))
    names = ["intercept"]
    if regressors is not None:
        extra = matrix(regressors, "regressors", n)
        if len(extra) != n:
            raise EvidenceError("regressors and returns must match")
        x = np.column_stack([x, extra])
        names.extend(map(str, regressors.columns) if isinstance(regressors, pd.DataFrame)
                     else (f"x{i}" for i in range(extra.shape[1])))
    if len(set(names)) != len(names) or n <= x.shape[1] or np.linalg.matrix_rank(x) != x.shape[1]:
        raise EvidenceError("singular or underidentified regression")
    fit = sm.OLS(y, x).fit(
        cov_type="HAC", use_t=use_t,
        cov_kwds={"maxlags": maxlags, "kernel": kernel, "use_correction": small_sample},
    )
    if not np.isfinite(fit.bse).all() or (fit.bse <= 0).any() or np.std(fit.resid) < 1e-13 * np.std(y):
        raise EvidenceError("invalid or degenerate robust covariance")
    statistic = float((fit.params[0] - null_effect) / fit.bse[0])
    distribution = stats.t(df=fit.df_resid) if use_t else stats.norm
    direction = alternative
    if direction == "two-sided":
        p_value = 2 * distribution.sf(abs(statistic))
        margin = distribution.ppf(1 - alpha / 2) * fit.bse[0]
        interval = [fit.params[0] - margin, fit.params[0] + margin]
    elif direction == "greater":
        p_value = distribution.sf(statistic)
        interval = [fit.params[0] - distribution.ppf(1 - alpha) * fit.bse[0], None]
    else:
        p_value = distribution.cdf(statistic)
        interval = [None, fit.params[0] + distribution.ppf(1 - alpha) * fit.bse[0]]
    return {
        "method": "statsmodels.OLS-HAC", "verification_scope": "NUMERIC_ONLY", "applicability": "CONDITIONAL", "frequency": frequency, "n": n,
        "dependence": "equal sampling intervals and weak dependence must be supported by the evidence",
        "parameters": {"maxlags": maxlags, "overlap": overlap, "kernel": kernel,
                       "small_sample": small_sample, "use_t": use_t, "alternative": direction,
                       "alpha": alpha, "null_effect": null_effect},
        "coefficients": dict(zip(names, fit.params.tolist())),
        "standard_errors": dict(zip(names, fit.bse.tolist())),
        "input_alignment": "LABELLED" if labelled_outcome else "POSITIONAL_NUMERIC_ONLY",
        "covariance": {name: dict(zip(names, line)) for name, line in zip(names, fit.cov_params().tolist())},
        "coefficient_p_two_sided": dict(zip(names, fit.pvalues.tolist())),
        "coefficient_intervals_two_sided": dict(zip(names, fit.conf_int(alpha=alpha).tolist())),
        "statistic": statistic, "p_value": float(p_value),
        "intercept_interval": [None if value is None else float(value) for value in interval],
    }


def ic_hac(ic_series, **design):
    """One observation per period, independent of the number of securities."""
    return hac_regression(ic_series, **design)


def holm(rows, *, family_id, alpha, frequency):
    check_probability(alpha, "FWER")
    if not family_id or not rows:
        raise EvidenceError("a nonempty confirmatory family must be registered")
    ids = [row["id"] for row in rows]
    if len(set(ids)) != len(ids) or any(
        not row["hypothesis"] or row["direction"] not in {"greater", "less", "two-sided"} for row in rows
    ):
        raise EvidenceError("hypotheses need unique IDs and registered direction")
    p_values = vector([row["p_value"] for row in rows], "raw p")
    if ((p_values < 0) | (p_values > 1)).any():
        raise EvidenceError("p values outside [0,1]")
    rejected, adjusted, _, _ = multipletests(p_values, alpha=alpha, method="holm")
    return {
        "method": "statsmodels.multipletests.holm", "frequency": frequency, "family_id": family_id,
        "fwer": alpha, "n_hypotheses": len(rows), "applicability": "CONDITIONAL",
        "dependence": "valid marginal p-values required; Holm allows arbitrary dependence",
        "results": [{**row, "p_adjusted": float(p), "reject": bool(rej)}
                    for row, p, rej in zip(rows, adjusted, rejected)],
    }


def prospective_power(*, minimum_effect, design_effect, planning_sd, assumption, alpha,
                      target_power, frequency, alternative, planning_source):
    check_probability(alpha, "alpha")
    check_probability(target_power, "target power")
    if not planning_source or not np.isfinite([minimum_effect, design_effect, planning_sd]).all() or planning_sd <= 0:
        raise EvidenceError("prospective design requires a sourced finite planning SD")
    delta = design_effect - minimum_effect
    if (alternative not in {"greater", "less", "two-sided"} or delta == 0
            or alternative == "greater" and delta < 0 or alternative == "less" and delta > 0):
        raise EvidenceError("design alternative must differ in the registered direction")
    magnitude = abs(delta) / planning_sd
    if assumption == "IID":
        sides = "two-sided" if alternative == "two-sided" else "larger"
        needed = TTestPower().solve_power(magnitude, alpha=alpha, power=target_power, alternative=sides)
        if not np.isfinite(needed) or needed <= 1:
            raise EvidenceError("IID power calculation did not converge")
    elif assumption == "LONG_RUN_SD":
        # Normal planning approximation using a prespecified long-run variance, not naive IID N.
        critical = stats.norm.isf(alpha / 2 if alternative == "two-sided" else alpha)
        if target_power <= alpha:
            raise EvidenceError("target power must exceed the design error rate")
        needed = ((critical + stats.norm.ppf(target_power)) / magnitude) ** 2
    else:
        raise EvidenceError("select IID or LONG_RUN_SD using independent planning evidence")
    return {"method": "prospective_power", "frequency": frequency,
            "dependence": assumption, "n_required": max(2, math.ceil(needed)),
            "applicability": "PLANNING_ONLY", "alpha": alpha, "target_power": target_power,
            "minimum_effect": minimum_effect, "design_effect": design_effect, "alternative": alternative,
            "planning_source": planning_source, "planning_sd": planning_sd}
