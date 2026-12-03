"""ARCH time-series resampling and candidate-family comparison."""

from numbers import Real

import numpy as np
import pandas as pd
from arch.bootstrap import CircularBlockBootstrap, MovingBlockBootstrap, SPA, StationaryBootstrap, StepM, optimal_block_length

from audit.adapters.evidence import EvidenceError
from audit.statistics.base import check_probability, matrix, vector

BOOTSTRAPS = {"stationary": StationaryBootstrap, "circular": CircularBlockBootstrap,
              "moving": MovingBlockBootstrap}


def aligned_family(candidate_returns, benchmark, family, minimum):
    if not isinstance(candidate_returns, pd.DataFrame) or not isinstance(benchmark, pd.Series):
        raise EvidenceError("pass labelled aligned arrays from the evidence adapter")
    if (list(candidate_returns.columns) != list(family) or not candidate_returns.columns.is_unique
            or not candidate_returns.index.equals(benchmark.index)):
        raise EvidenceError("candidate family and benchmark must use the same recorded dates")
    if not candidate_returns.index.is_unique or not candidate_returns.index.is_monotonic_increasing:
        raise EvidenceError("common time keys must be unique and ordered")
    y = matrix(candidate_returns, "candidate return panel", minimum)
    b = vector(benchmark, "paired benchmark", minimum)
    return y, b


def recommended_blocks(data, *, frequency):
    x = matrix(data, "block length estimation data", 12)
    if np.any(x.std(axis=0) == 0):
        raise EvidenceError("block-length estimator is undefined on constant columns")
    result = optimal_block_length(x)
    if not np.isfinite(result.to_numpy()).all():
        raise EvidenceError("block-length estimate not finite")
    labels = list(data.columns) if isinstance(data, pd.DataFrame) else list(range(x.shape[1]))
    return {
        "method": "arch.optimal_block_length", "frequency": frequency, "n": len(x),
        "dependence": "column-wise long-run dependence; plan must justify one joint block length",
        "applicability": "DIAGNOSTIC", "lengths": dict(zip(labels, result.to_dict(orient="records"))),
    }


def check_resampling(n, *, block_size, reps, seed, method, min_blocks, stationarity_justified):
    if not stationarity_justified:
        raise EvidenceError("a stationary/weakly dependent window must be justified before block resampling")
    if method not in BOOTSTRAPS or any(type(x) is not int for x in (block_size, reps, seed, min_blocks)):
        raise EvidenceError("declare a known block method and integer block length, reps and seed")
    if not 1 <= block_size < n or min_blocks < 2 or n / block_size < min_blocks or reps < 100 or seed < 0:
        raise EvidenceError("insufficient block support, repetitions or invalid seed")


def bootstrap_returns(returns, benchmark, risk_free, *, frequency, periods_per_year, block_size,
                      reps, seed, method, min_blocks, stationarity_justified, alpha):
    """Percentile intervals. Use a common resampled time index for all three columns."""
    if any(not isinstance(series, pd.Series) for series in (returns, benchmark, risk_free)):
        raise EvidenceError("returns, benchmark and cash returns must have explicit time keys")
    if not returns.index.equals(benchmark.index) or not returns.index.equals(risk_free.index):
        raise EvidenceError("paired series dates differ")
    if not returns.index.is_unique or not returns.index.is_monotonic_increasing:
        raise EvidenceError("paired dates must be ordered and unique")
    x = vector(returns, "strategy returns", 4)
    b = vector(benchmark, "benchmark returns", len(x))
    rf = vector(risk_free, "cash returns", len(x))
    if (x <= -1).any() or (b <= -1).any() or not periods_per_year > 0:
        raise EvidenceError("log compounding and annualization require valid returns")
    check_probability(alpha, "alpha")
    check_resampling(len(x), block_size=block_size, reps=reps, seed=seed, method=method,
                     min_blocks=min_blocks, stationarity_justified=stationarity_justified)

    def measures(sample):
        actual, reference, cash = sample.T
        cash_excess = actual - cash
        sd = cash_excess.std(ddof=1)
        logs = np.log1p(actual)
        levels = np.exp(np.r_[0.0, logs.cumsum()])
        drawdown = (levels / np.maximum.accumulate(levels) - 1).min()
        return np.array([(actual - reference).mean(),
                         cash_excess.mean() / sd * np.sqrt(periods_per_year) if sd else np.nan,
                         np.expm1(logs.sum()), np.expm1(logs.mean() * periods_per_year), drawdown])

    data = np.column_stack([x, b, rf])
    samples = BOOTSTRAPS[method](block_size, data, seed=seed).apply(measures, reps=reps)
    point = measures(data)
    names = ("paired_active_mean", "conventional_sharpe", "cumulative_return",
             "periods_based_annual_return", "maximum_drawdown")
    results = {}
    for i, name in enumerate(names):
        values = samples[:, i]
        valid = np.isfinite(values)
        interval = np.quantile(values, [alpha / 2, 1 - alpha / 2]).tolist() if valid.all() else None
        results[name] = {"estimate": float(point[i]) if np.isfinite(point[i]) else None, "interval": interval,
                         "valid_resamples": int(valid.sum()),
                         "reason": None if valid.all() else "undefined on some resamples; no conditional selection"}
    return {
        "method": f"arch.{method}.percentile", "verification_scope": "NUMERIC_ONLY", "frequency": frequency, "n": len(x),
        "applicability": "CONDITIONAL", "dependence": "synchronized block sampling over common dates",
        "parameters": {"block_size": block_size, "reps": reps, "seed": seed, "alpha": alpha,
                       "periods_per_year": periods_per_year, "min_blocks": min_blocks},
        "effective_blocks_heuristic": len(x) / block_size, "metrics": results,
    }


def spa_claim_from_v11(claim, *, frequency):
    """Translate only the V1.1 mean-period net-excess superiority estimand."""
    from audit.contracts_v11 import check_record
    from control.canonical import ControlError, digest
    try:
        check_record(claim, "statistical_claim_v11")
    except ControlError as exc:
        raise EvidenceError("invalid V1.1 economic claim") from exc
    if (claim["claim_type"] != "SUPERIORITY" or claim["estimand"] != "MEAN_PERIOD_NET_EXCESS"
            or claim["unit"] != "period_return" or claim["effect_boundary"]["upper"] is not None):
        raise EvidenceError("unsupported V1.1 SPA estimand or return unit")
    return {"claim_type":claim["claim_type"],"estimand":claim["estimand"],"unit":claim["unit"],
            "benchmark_id":claim["benchmark"],"frequency":frequency,"lower":claim["effect_boundary"]["lower"],
            "claim_sha256":digest(claim)}


def family_comparison(returns, benchmark, *, family, family_ref, frequency, loss_rule,
                      block_size, reps, seed, method, fwer, spa_primary, min_blocks,
                      stationarity_justified, run_stepm=True, economic_claim=None, benchmark_id=None):
    """ARCH SPA and StepM, two related views of the same, unchanged family."""
    x, b = aligned_family(returns, benchmark, family, 4)
    if len(family) < 2 or not family_ref or loss_rule not in {"negative_net_return", "supplied_loss"}:
        raise EvidenceError("SPA/StepM need a recorded multi-candidate family and loss definition")
    if spa_primary not in {"lower", "consistent", "upper"}:
        raise EvidenceError("register the SPA p-value before evaluation")
    check_probability(fwer, "FWER")
    check_resampling(len(x), block_size=block_size, reps=reps, seed=seed, method=method,
                     min_blocks=min_blocks, stationarity_justified=stationarity_justified)
    delta = 0.0
    if economic_claim is not None:
        if economic_claim.get("kind") == "statistical_claim_v11":
            economic_claim = spa_claim_from_v11(economic_claim, frequency=frequency)
        boundary = economic_claim.get("lower")
        if (economic_claim.get("claim_type") != "SUPERIORITY"
                or economic_claim.get("estimand") != "MEAN_PERIOD_NET_EXCESS"
                or economic_claim.get("unit") != "period_return"
                or economic_claim.get("frequency") != frequency
                or not economic_claim.get("benchmark_id")
                or (benchmark_id is not None and economic_claim["benchmark_id"] != benchmark_id)
                or not isinstance(boundary, Real) or isinstance(boundary, bool) or not np.isfinite(boundary)
                or loss_rule != "negative_net_return"):
            raise EvidenceError("unsupported SPA economic claim, loss definition or period units")
        delta = float(economic_claim["lower"])
    losses = -x + delta if loss_rule == "negative_net_return" else x
    base = -b if loss_rule == "negative_net_return" else b
    differences = base[:, None] - losses
    if any(np.ptp(differences, axis=0) < np.finfo(float).eps):
        raise EvidenceError("benchmark-identical/constant differentials cannot be reliably studentized")
    options = dict(block_size=block_size, reps=reps, bootstrap="mbb" if method == "moving" else method, studentize=True, seed=seed)
    loss_table = pd.DataFrame(losses, columns=family, index=returns.index)
    spa = SPA(base, loss_table, **options)
    spa.compute()
    p_values = {str(name): float(value) for name, value in spa.pvalues.items()}
    if not np.isfinite(list(p_values.values())).all():
        raise EvidenceError("SPA produced nonfinite probabilities")
    superior = None
    if run_stepm:
        step = StepM(base, loss_table, size=fwer, **options)
        step.compute()
        superior = [str(item) for item in step.superior_models]
    return {
        "method": "arch.SPA + StepM" if run_stepm else "arch.SPA",
        "frequency": frequency, "n": len(x), "family": list(family), "family_ref": family_ref,
        "applicability": "CONDITIONAL", "dependence": "joint time-block resampling; StepM is not independent confirmation",
        "parameters": {**options, "fwer": fwer, "loss_rule": loss_rule, "min_blocks": min_blocks},
        "mean_loss_improvement": dict(zip(family, differences.mean(axis=0).tolist())),
        "p_values": p_values, "primary_p_value": spa_primary,
        "family_rejects_null": p_values[spa_primary] < fwer, "stepm_superior_models": superior,
        "economic_claim": economic_claim, "economic_shift": delta,
        "confirmation_status": "NOT_APPROVED",
        "perfect_duplicate_columns": [[family[i], family[j]] for i in range(x.shape[1])
                                      for j in range(i) if np.array_equal(x[:, i], x[:, j])],
    }
