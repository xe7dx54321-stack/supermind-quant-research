"""Independent 2,000-path diagnostic reproduction, using the prespecified seed."""

import json
from importlib.metadata import version
import platform

import numpy as np
from scipy.stats import binomtest, norm
from statsmodels.api import OLS
from statsmodels.stats.sandwich_covariance import cov_hac

from tests.fixtures.phase04.synthetic import autoregressive


def replicate():
    n, rho, alpha, seed, trials = 240, 0.65, 0.05, 20371203, 2000
    lags = (4, 8, 16, 24)
    true_se = np.sqrt(
        sum(rho ** abs(i - j) for i in range(n) for j in range(n))
        / ((1 - rho**2) * n * n)
    )
    values = np.array(
        [autoregressive(n, seed=seed + i, rho=rho) for i in range(trials)]
    )
    means = values.mean(axis=1)
    fit = [OLS(sample, np.ones((n, 1))).fit() for sample in values]
    estimates = {"known_ar1": np.full(trials, true_se)}
    estimates.update(
        {
            f"hac_{lag}": np.sqrt([cov_hac(model, nlags=lag)[0, 0] for model in fit])
            for lag in lags
        }
    )
    results = {}
    for name, se in estimates.items():
        count = int(np.count_nonzero(np.abs(means) / se > norm.isf(alpha / 2)))
        wilson = binomtest(count, trials).proportion_ci(0.95, method="wilson")
        results[name] = {
            "rejects": count,
            "trials": trials,
            "rate": count / trials,
            "wilson95": [wilson.low, wilson.high],
            "mean_se_over_true": float(se.mean() / true_se),
            "relative_se_bias": float(se.mean() / true_se - 1),
        }
    return {
        "seed": seed,
        "time_n": n,
        "trials": trials,
        "rho": rho,
        "alpha": alpha,
        "true_se": float(true_se),
        "prespecified_bandwidths": lags,
        "results": results,
        "status": "NUMERIC_ONLY",
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            **{p: version(p) for p in ("numpy", "scipy", "statsmodels", "pandas")},
        },
    }


if __name__ == "__main__":
    print(json.dumps(replicate(), indent=2, allow_nan=False))
