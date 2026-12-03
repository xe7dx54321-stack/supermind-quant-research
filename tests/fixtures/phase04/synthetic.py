"""Deterministic data shared by phase 04 unit tests and the small calibration."""

import numpy as np
import pandas as pd
from scipy.signal import lfilter

SEED = 20261203


def autoregressive(n=480, seed=SEED, rho=0.65, *, thick_tails=False):
    rng = np.random.default_rng(seed)
    shocks = rng.standard_t(df=5, size=n + 100) * np.sqrt(3 / 5) if thick_tails else rng.normal(size=n + 100)
    return lfilter([1.0], [1.0, -rho], shocks)[100:]


def candidate_data(n=480, seed=SEED, *, duplicate=False):
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2023-01-02", periods=n)
    benchmark = pd.Series(rng.normal(0, 0.002, n), index=index)
    data = pd.DataFrame({
        "winner": benchmark + rng.normal(0.003, 0.002, n),
        "loser": benchmark + rng.normal(-0.002, 0.002, n),
        "null": benchmark + rng.normal(0, 0.002, n),
    })
    if duplicate:
        data["winner-copy"] = data["winner"]
    return data, benchmark


def factor_panel():
    # Labels are synthetic and segregated from factor selection data.
    data = []
    for day in ("2023-01-03", "2023-01-04"):
        for i in range(4):
            data.append(dict(
                security_id=f"asset-{i}",factor_id="synthetic-rank",
                observation_at=f"{day}T08:30:00+08:00",available_at=f"{day}T08:00:00+08:00",
                execution_at=f"{day}T09:30:00+08:00",forward_return_start=f"{day}T09:30:00+08:00",
                forward_return_end=f"{day}T15:00:00+08:00",
                factor_value=i+1,forward_return=(i+1)*0.01,industry="tech" if i<2 else "energy",
                eligibility=True,missing_reason=None,similar_factor=i+2,
            ))
    return pd.DataFrame(data)
