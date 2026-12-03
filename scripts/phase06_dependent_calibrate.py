#!/usr/bin/env python3
"""Simulate the prespecified diagnostic tessellation without accessing investment data."""

import argparse
from importlib.metadata import version
import json
from pathlib import Path
import sys

import numpy as np
from scipy import signal, stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from audit.statistics.phase06_dependent_mean import GROUPS, SIZES, TAIL_ALPHA, group_statistics
from control.canonical import file_digest
from scripts.phase06_calibrate import report_rate

CONFIG = ROOT / "config/phase06_dependent_mean_candidate.json"
IMPLEMENTATION = ROOT / "audit/statistics/phase06_dependent_mean.py"


def observations(rng, count, k, n, scenario, corr):
    extra = 4 if scenario == "rolling5" else 256
    length = n + extra
    common = rng.standard_normal((count, 1, length))
    independent = rng.standard_normal((count, k, length))
    noise = np.sqrt(corr) * common + np.sqrt(1 - corr) * independent
    if scenario.startswith("ar"):
        rho = {"ar025": 0.25, "ar055": 0.55, "ar097": 0.97}[scenario]
        return signal.lfilter([np.sqrt(1 - rho**2)], [1, -rho], noise, axis=-1)[..., extra:]
    if scenario == "rolling5":
        return np.lib.stride_tricks.sliding_window_view(noise, 5, axis=-1).sum(axis=-1) / np.sqrt(5)
    if scenario == "mean_break":
        return noise[..., extra:]
    if scenario == "garch_t5":
        innovations = noise * np.sqrt(3 / rng.chisquare(5, size=(count, 1, length)))
        result = np.empty_like(innovations)
        variance = np.ones((count, k))
        for day in range(length):
            result[..., day] = np.sqrt(variance) * innovations[..., day]
            variance = 0.07 + 0.10 * result[..., day] ** 2 + 0.83 * variance
        return result[..., extra:]
    raise ValueError("unknown simulation model")


def simulate(rng, c, repetitions, model, n, k, corr):
    boundary = c["economic_boundary"]
    offsets = np.array([0, -boundary, c["design_gap_above_boundary"], c["sensitivity_gap_above_boundary"]])
    centers = np.full((len(offsets), k), boundary)
    centers[:, 0] += offsets
    cutoff = stats.t.isf(c["pass_alpha"] / k, GROUPS - 1)
    counts = {key: [] for key in ("false_pass", "false_fail", "joint_false", "coverage", "first_endpoint_pass")}
    for start in range(0, repetitions, 256):
        count = min(256, repetitions - start)
        data = observations(rng, count, k, n, model, corr) * c["daily_reference_sd"]
        if model == "mean_break":
            data[..., : n // 2] -= .005
            data[..., n // 2 :] += .005
        _, mean, se = group_statistics(data)
        center = mean[:, None, :] + centers
        lower = center - cutoff * se[:, None, :]
        upper = center + cutoff * se[:, None, :]
        passed, failed = lower > boundary, upper < boundary
        fp = (passed & (centers <= boundary)).any(axis=-1)
        ff = (failed & (centers >= boundary)).any(axis=-1)
        counts["false_pass"].append(fp)
        counts["false_fail"].append(ff)
        counts["joint_false"].append(fp | ff)
        counts["coverage"].append(((lower <= centers) & (centers <= upper)).all(axis=-1))
        counts["first_endpoint_pass"].append(passed[..., 0])
    rates = {name: np.concatenate(parts) for name, parts in counts.items()}
    criteria = c["qualification_requirements"]
    result = {}
    for j, name in enumerate(("boundary", "zero_first", "design_positive", "larger_effect_sensitivity")):
        case = {key: report_rate(columns[:, j]) for key, columns in rates.items()}
        result[name] = {
            "rates": case,
            "meets_error_coverage": (
                case["joint_false"]["wilson_95"][1] <= criteria["fwer_max_wilson_upper"]
                and case["coverage"]["wilson_95"][0] >= criteria["simultaneous_coverage_min_wilson_lower"]
            ),
            "meets_design_power": case["first_endpoint_pass"]["wilson_95"][0] >= criteria["power_min_wilson_lower"]
            if name == "design_positive" else None,
        }
    return {"model": model, "n": n, "family_size": k, "innovation_correlation": corr, "cases": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--independent-seed", type=int)
    args = parser.parse_args()
    c = json.loads(CONFIG.read_bytes())
    if c["group_count"] != GROUPS or set(c["sample_sizes"]) != SIZES or not (
        c["pass_alpha"] == c["fail_alpha"] == TAIL_ALPHA
    ):
        raise ValueError("simulation lock and diagnostic do not match")
    development = args.independent_seed is None
    if not development and args.independent_seed == c["development_seed"]:
        parser.error("independent evaluation must use a separate seed")
    seed = c["development_seed"] if development else args.independent_seed
    nrep = c["development_repetitions" if development else "independent_acceptance_min_repetitions"]
    rng = np.random.default_rng(seed)
    cases = []
    for name in c["development_models"] + c["stress_models"]:
        for n in c["sample_sizes"]:
            for k, corr in ((1, 0.0), (3, 0.0), (3, 0.6)):
                item = simulate(rng, c, nrep, name, n, k, corr)
                item["scope"] = "DEVELOPMENT_TARGET" if name in c["development_models"] else "OUT_OF_SCOPE_STRESS"
                cases.append(item)
    output = {
        "purpose": "DEVELOPMENT_ONLY" if development else "INDEPENDENT_EVALUATION_CANDIDATE",
        "production_approval": "NONE",
        "seed": seed, "repetitions": nrep,
        "config_sha256": file_digest(CONFIG),
        "implementation_sha256": file_digest(IMPLEMENTATION),
        "simulation_sha256": file_digest(__file__),
        "dependencies": {name: version(name) for name in ("numpy", "scipy", "statsmodels")},
        "cases": cases,
    }
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(output, stream, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
