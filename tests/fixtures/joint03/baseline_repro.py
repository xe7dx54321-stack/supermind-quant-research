"""Execute under 3eb084c with its locked dependencies to reproduce original examples."""

import json

import numpy as np
import pandas as pd

from audit.statistics import base, factors, selection, temporal
from tests.fixtures.phase04.synthetic import factor_panel
from tests.unit.test_joint02_methodology import Review

if __name__ == "__main__":
    floor = selection.expected_max_sharpe(0.01, 1.1)
    result = {
        "dsr_threshold": floor,
        "zero_sharpe_dsr": selection.psr_from_moments(0, 240, 0, 3, floor),
    }
    panel = factor_panel()
    panel["forward_return_end"] = "2023-12-29T15:00:00+08:00"
    result["months_long_one_period_reaches_alphalens"] = bool(
        factors.evaluate_factor(
            panel,
            holding_period=1,
            quantiles=2,
            frequency="DAILY",
            neutralization="none",
            dictionary_ref="fixture",
            label_basis="one period",
        )["group_returns"]
    )
    old = dict(
        security_id="X",
        unit="CNY",
        slot="FY2",
        snapshot_date="2022-12-30",
        available_at="2023-01-01T08:00:00+08:00",
        value=100,
    )
    new = dict(
        old,
        slot="FY1",
        snapshot_date="2023-01-03",
        available_at="2023-01-03T08:00:00+08:00",
        value=120,
    )
    result["forecast_cross_year"] = factors.earnings_revision(
        old, new, min_abs_baseline=1, policy_ref="synthetic"
    )
    cal = pd.bdate_range("2023-01-02", periods=12).strftime("%Y-%m-%d").tolist()
    result["date_only_window"] = temporal.walk_forward(
        cal, train=4, select=2, test=2, step=2
    )[0]
    result["selection_label_end_not_checked"] = cal[8]
    review = Review()
    review.add_endpoint(same_candidate=False)
    review.receipt["measurements"]["pass_p"] = {"raw": 0.02, "adjusted": 0.02}
    review.resign_synthetic_fixture()
    result["holms_inconsistent_claimed_pass"] = review.evaluate()["checks"]["check-4"]
    rows = [
        dict(id=str(i), hypothesis=str(i), direction="greater", p_value=p)
        for i, p in enumerate([0.02, 0.03])
    ]
    result["holm_independent_adjusted"] = [
        r["p_adjusted"]
        for r in base.holm(rows, family_id="base", alpha=0.025, frequency="DAILY")[
            "results"
        ]
    ]
    y = pd.Series(np.sin(np.arange(20)), index=pd.bdate_range("2023-01-03", periods=20))
    x = np.arange(20).reshape(-1, 1)
    result["mixed_regression_without_date_witness"] = base.hac_regression(
        y,
        x,
        frequency="DAILY",
        maxlags=2,
        overlap=2,
        alpha=0.05,
        alternative="greater",
        dependence_justified=True,
    )["n"]
    print(json.dumps(result, indent=2))
