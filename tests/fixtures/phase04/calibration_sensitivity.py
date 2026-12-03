"""Diagnostic calibration on new independent seeds after initial undercoverage."""

import argparse
import json
from pathlib import Path

import numpy as np
from scipy import stats
from statsmodels.stats.sandwich_covariance import cov_hac
import statsmodels.api as sm
from arch.bootstrap import CircularBlockBootstrap, MovingBlockBootstrap, StationaryBootstrap

from tests.fixtures.phase04.synthetic import SEED, autoregressive

N = 240
RHO = 0.65
ALPHA = 0.05
PRESPECIFIED_BANDWIDTHS = (4, 8, 16, 24)
BLOCK_LENGTHS = (6, 12, 24)
BOOTSTRAPS = (StationaryBootstrap, CircularBlockBootstrap, MovingBlockBootstrap)
SHIFTED_SEED = SEED + 100_000


def calibration_sensitivity(trials, bootstrap_trials):
    lags = np.arange(1, N)
    true_variance = (N + 2 * np.sum((N-lags)*RHO**lags)) / ((1-RHO**2)*N**2)
    critical = stats.norm.isf(ALPHA / 2)
    outcomes = dict.fromkeys(["known_ar1"]+[f"hac_{k}" for k in PRESPECIFIED_BANDWIDTHS],0)
    boot_counts = {(kind.__name__, length): 0 for kind in BOOTSTRAPS for length in BLOCK_LENGTHS}
    estimated_se_ratios = {k: [] for k in PRESPECIFIED_BANDWIDTHS}
    for i in range(trials):
        seed = SHIFTED_SEED+i
        y = autoregressive(N,seed=seed,rho=RHO)
        y_bar = float(y.mean())
        outcomes["known_ar1"] += abs(y_bar)/np.sqrt(true_variance)>critical
        model = sm.OLS(y,np.ones((N,1))).fit()
        for k in PRESPECIFIED_BANDWIDTHS:
            se = float(np.sqrt(cov_hac(model,nlags=k)[0,0]))
            outcomes[f"hac_{k}"] += abs(y_bar)/se>critical
            estimated_se_ratios[k].append(se/np.sqrt(true_variance))
        if i < bootstrap_trials:
            for kind in BOOTSTRAPS:
                for length in BLOCK_LENGTHS:
                    sampled = kind(length,y,seed=seed).apply(np.mean,reps=399)[:,0]
                    lo,hi = np.quantile(sampled,[ALPHA/2,1-ALPHA/2])
                    boot_counts[kind.__name__,length] += lo>0 or hi<0

    def summary(count,n):
        count = int(count)
        interval=stats.binomtest(count,n).proportion_ci(confidence_level=0.95,method="wilson")
        return {"rejects":count,"trials":n,"rate":count/n,"wilson95":[interval.low,interval.high]}

    return {
        "seed":SHIFTED_SEED,"reps":399,"time_n":N,"rho":RHO,"alpha":ALPHA,
        "true_se_mean":float(np.sqrt(true_variance)),
        "initial_undercoverage_followup":True,
        "size_estimates":{key:summary(count,trials) for key,count in outcomes.items()},
        "mean_hac_se_over_true":{str(key):float(np.mean(values)) for key,values in estimated_se_ratios.items()},
        "bootstrap_percentile_size_estimates":{f"{kind}_{length}":summary(count,bootstrap_trials)
                                              for (kind,length),count in boot_counts.items()},
        "limitation":"fixed stress test, not a basis for choosing audit bandwidth or guessing a universal correction",
    }


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials",type=int,default=800)
    parser.add_argument("--bootstrap-trials",type=int,default=160)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    if not 0<args.bootstrap_trials<=args.trials:
        parser.error("invalid replication counts")
    result=calibration_sensitivity(args.trials,args.bootstrap_trials)
    payload = json.dumps(result,indent=2,allow_nan=False) + "\n"
    with args.output.open("x",encoding="utf-8") as target:
        target.write(payload)
