"""Small reproducible size/power smoke, with binomial Monte Carlo uncertainty."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from audit.statistics import base, resampling
from tests.fixtures.phase04.synthetic import SEED, autoregressive


def calibration(trials):
    alpha = 0.05
    n = 240
    rng = np.random.default_rng(SEED)
    metrics = dict.fromkeys(("holm_null_iid", "hac_null_ar1", "stationary_ci_excludes_null_ar1",
                            "spa_null_correlated", "spa_known_positive_thick_tails"), 0)
    for repetition in range(trials):
        seed = SEED + repetition
        under_null = rng.normal(size=(n, 4))
        raw = stats.ttest_1samp(under_null, 0.0, axis=0, alternative="greater").pvalue
        family = [{"id":str(i), "hypothesis":f"mean {i} <= 0", "direction":"greater", "p_value":float(p)}
                  for i,p in enumerate(raw)]
        rejection = base.holm(family,family_id="4 exact nulls",alpha=alpha,frequency="DAILY")
        metrics["holm_null_iid"] += any(row["reject"] for row in rejection["results"])
        ar = pd.Series(autoregressive(n, seed=seed) / 100)
        hac = base.hac_regression(ar, frequency="DAILY", maxlags=8, overlap=1, alpha=alpha,
                                  alternative="two-sided", dependence_justified=True)
        metrics["hac_null_ar1"] += hac["p_value"] < alpha
        bootstrap = resampling.bootstrap_returns(ar,ar*0,ar*0,frequency="DAILY",periods_per_year=252,
            block_size=12,reps=199,seed=seed,method="stationary",min_blocks=4,stationarity_justified=True,alpha=alpha)
        lower,upper=bootstrap["metrics"]["paired_active_mean"]["interval"]
        metrics["stationary_ci_excludes_null_ar1"] += lower>0 or upper<0

        common = autoregressive(n, seed=seed + 5000, thick_tails=True) / 100
        benchmark = pd.Series(rng.normal(0, 0.002, n))
        candidates = pd.DataFrame({f"candidate-{i}": benchmark + 0.6*common + rng.normal(0,0.004,n) for i in range(4)})
        plan = dict(family=list(candidates),family_ref="fixed null simulation",frequency="DAILY",
                    loss_rule="negative_net_return",block_size=12,reps=199,seed=seed,method="stationary",
                    fwer=alpha,spa_primary="consistent",min_blocks=4,stationarity_justified=True,run_stepm=False)
        size = resampling.family_comparison(candidates, benchmark, **plan)
        metrics["spa_null_correlated"] += size["family_rejects_null"]
        candidates["candidate-0"] += 0.005
        power = resampling.family_comparison(candidates, benchmark, **{**plan,"family_ref":"fixed positive simulation"})
        metrics["spa_known_positive_thick_tails"] += power["family_rejects_null"]
    estimates = {}
    for label, rejected in metrics.items():
        interval = stats.binomtest(rejected,trials).proportion_ci(confidence_level=0.95,method="wilson")
        estimates[label] = {"rejected":rejected, "trials":trials,"rate":rejected/trials,
                            "wilson95":[interval.low,interval.high]}
    return {
        "seed":SEED,"n":n,"block_length":12,"bootstrap_reps":199,"ar_rho":0.65,"nominal_alpha":alpha,
        "scope":"small simulation; intervals express Monte Carlo uncertainty, no universal error-rate guarantee",
        "scenarios":estimates,
    }


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=80)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("positive number of repetitions required")
    with args.output.open("x", encoding="utf-8") as target:
        json.dump(calibration(args.trials),target,indent=2,allow_nan=False)
        target.write("\n")
