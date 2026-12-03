#!/usr/bin/env python3
"""Development and locked Gaussian t technical replication with diagnostic stress tests."""

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import sys
import time

import numpy as np
from scipy import stats
from statsmodels.stats.proportion import proportion_confint

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from audit.statistics.phase06_mean import (
    bootstrap_precision,
    critical_values,
    design_power,
)
from control.canonical import file_digest

CONFIG = ROOT / "config/phase06_iid_mean_candidate.json"
IMPLEMENTATION = ROOT / "audit/statistics/phase06_mean.py"


def observations(rng, mode, shape, correlation):
    repetitions, n, k = shape
    length = n + 4 if mode == "overlap" else n
    common = rng.normal(size=(repetitions, length, 1))
    independent = rng.normal(size=(repetitions, length, k))
    values = np.sqrt(correlation) * common + np.sqrt(1 - correlation) * independent
    if mode == "ar":
        for i in range(1, n):
            values[:, i, :] = (
                0.55 * values[:, i - 1, :] + np.sqrt(1 - 0.55**2) * values[:, i, :]
            )
    elif mode == "student":
        values *= np.sqrt(1 / rng.chisquare(3, size=(repetitions, n, 1)))
    elif mode == "clustered":
        innovations = values.copy()
        volatility = np.ones((repetitions, k))
        for i in range(1, n):
            volatility = 0.1 + 0.2 * values[:, i - 1, :] ** 2 + 0.7 * volatility
            values[:, i, :] = innovations[:, i, :] * np.sqrt(volatility)
    elif mode == "overlap":
        values = np.lib.stride_tricks.sliding_window_view(values, 5, axis=1).sum(
            axis=-1
        ) / np.sqrt(5)
    elif mode == "break":
        values[:, : n // 2, :] -= 0.5
        values[:, n // 2 :, :] += 0.5
    return values


def holm(p, alpha):
    k = p.shape[-1]
    order = np.argsort(p, axis=-1)
    sort = np.take_along_axis(p, order, axis=-1)
    step = np.logical_and.accumulate(sort <= alpha / np.arange(k, 0, -1), axis=-1)
    return np.take_along_axis(step, np.argsort(order, axis=-1), axis=-1)


def report_rate(mask):
    count = int(mask.sum())
    n = mask.size
    lo, hi = proportion_confint(count, n, alpha=0.05, method="wilson")
    return {
        "count": count,
        "repetitions": n,
        "rate": count / n,
        "mcse": float(np.sqrt((count / n) * (1 - count / n) / n)),
        "wilson_95": [float(lo), float(hi)],
    }


def run_case(rng, config, repetitions, mode, n, k, corr, effect):
    lower_alpha, upper_alpha = config["pass_alpha"], config["fail_alpha"]
    truth = np.full(k, config["reference_boundary"] if effect != "zero" else 0.0)
    if effect == "positive":
        truth[0] = config["reference_positive_mean"]
    counter = {
        key: []
        for key in ("false_pass", "false_fail", "joint_false", "coverage", "power")
    }
    for start in range(0, repetitions, 256):
        count = min(256, repetitions - start)
        data = truth + config["reference_volatility"] * observations(
            rng, mode, (count, n, k), corr
        )
        mean = data.mean(axis=1)
        se = data.std(axis=1, ddof=1) / np.sqrt(n)
        t = (mean - config["reference_boundary"]) / se
        lower, upper = critical_values(n, lower_alpha, upper_alpha, k)
        p_pass = holm(stats.t.sf(t, n - 1), lower_alpha)
        p_fail = holm(stats.t.cdf(t, n - 1), upper_alpha)
        lo, hi = mean - lower * se, mean + upper * se
        passed = p_pass & (lo > config["reference_boundary"])
        failed = p_fail & (hi < config["reference_boundary"])
        wrong_pass = np.any(passed & (truth <= config["reference_boundary"]), axis=1)
        wrong_fail = np.any(failed & (truth >= config["reference_boundary"]), axis=1)
        for key, mask in (
            ("false_pass", wrong_pass),
            ("false_fail", wrong_fail),
            ("joint_false", wrong_pass | wrong_fail),
            ("coverage", np.all((lo <= truth) & (hi >= truth), axis=1)),
            ("power", passed[:, 0]),
        ):
            counter[key].append(mask)
    supported = mode == "gaussian" and config["minimum_n"] <= n <= config["maximum_n"]
    counts = {key: report_rate(np.concatenate(parts)) for key, parts in counter.items()}
    criteria = config["acceptance_criteria"]
    qualification = (
        counts["joint_false"]["wilson_95"][1] <= criteria["fwer_max_wilson_upper"]
        and counts["coverage"]["wilson_95"][0]
        >= criteria["simultaneous_coverage_min_wilson_lower"]
        and (
            effect != "positive"
            or counts["power"]["wilson_95"][0]
            >= criteria["positive_effect_power_min_wilson_lower"]
        )
    )
    return {
        "distribution": mode,
        "sample_size": n,
        "family_size": k,
        "cross_sectional_correlation": corr,
        "truth_case": effect,
        "eligibility": "WITHIN_DESIGN" if supported else "INCONCLUSIVE_OUTSIDE_DESIGN",
        "meets_locked_thresholds": bool(supported and qualification),
        "rates": counts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["development", "acceptance"])
    parser.add_argument("--seed", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    c = json.loads(CONFIG.read_text())
    if args.mode == "acceptance" and (
        args.seed is None or args.seed == c["development_seed"]
    ):
        parser.error("acceptance requires a separately chosen seed")
    if args.mode == "development" and args.seed is not None:
        parser.error("the development seed is fixed")
    seed = c["development_seed"] if args.mode == "development" else args.seed
    rng = np.random.default_rng(seed)
    n = c[f"{args.mode}_repetitions"]
    started = time.monotonic()
    grid = [
        ("gaussian", size, k, corr, effect)
        for size in (128, 256)
        for k, corr in ((1, 0), (3, 0), (3, 0.6), (3, 1))
        for effect in ("boundary", "positive", "zero")
    ]
    grid += [("gaussian", size, 3, 0.6, "positive") for size in (32, 64)]
    grid += [
        (mode, 128, 3, 0.6, "boundary")
        for mode in ("ar", "student", "clustered", "overlap", "break")
    ]
    results = [run_case(rng, c, n, *case) for case in grid]
    within = [row for row in results if row["eligibility"] == "WITHIN_DESIGN"]
    record = {
        "scope": "TECHNICAL_STATISTICAL_REPLICATION_NO_PRODUCTION_APPROVAL",
        "phase": args.mode,
        "seed": seed,
        "repetitions_per_case": n,
        "configuration_sha256": file_digest(CONFIG),
        "algorithm_sha256": file_digest(IMPLEMENTATION),
        "simulation_sha256": file_digest(__file__),
        "dependencies": {
            name: version(name) for name in ("numpy", "scipy", "statsmodels")
        },
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "within_design_all_meet_thresholds": all(
            row["meets_locked_thresholds"] for row in within
        ),
        "outside_design_is_inconclusive": True,
        "reference_prospective_power": {
            str(size): design_power(size, 0.4, c["pass_alpha"], 3)
            for size in (32, 64, 128, 256)
        },
        "bootstrap_example": {
            "confirmation_use": "UNAPPROVED",
            "tail_probability": c["pass_alpha"] / 3,
            "max_mcse": 0.001,
            "minimum_repetitions_for_numerical_precision": bootstrap_precision(
                c["pass_alpha"] / 3, 0.001
            ),
        },
        "cases": results,
    }
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
