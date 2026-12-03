import numpy as np
import pytest
from scipy import stats
from statsmodels.stats.multitest import multipletests

from audit.statistics.phase06_mean import bootstrap_precision, design_power, measure
from control.canonical import ControlError
from scripts.phase06_calibrate import holm


def test_mean_matches_scipy_and_keeps_economic_boundary_explicit():
    data = np.random.default_rng(53).normal(0.009, 0.02, 128).tolist()
    result = measure(
        data, 0.002, pass_alpha=0.025, fail_alpha=0.025, family_size=1, min_observed=128
    )
    reference = stats.ttest_1samp(data, 0.002, alternative="greater")
    assert result["pass_raw_p"] == pytest.approx(reference.pvalue)
    assert result["statistic"] == pytest.approx(reference.statistic)
    assert result["boundary"] == 0.002


def test_mean_suppresses_unsupported_data_and_precision_is_only_numerical():
    for values in ([0.002] * 128, [float("inf")] * 128, [0.001, 0.002, 0.003]):
        with pytest.raises(ControlError, match="INCONCLUSIVE"):
            measure(
                values,
                0.002,
                pass_alpha=0.025,
                fail_alpha=0.025,
                family_size=3,
                min_observed=128,
            )
    assert design_power(64, 0.4, 0.025, 3) < 0.8 < design_power(128, 0.4, 0.025, 3)
    assert bootstrap_precision(0.025 / 3, 0.001) > 8000


def test_simulation_holm_matches_statsmodels_with_ties_and_first_nonrejection():
    cases = np.array(
        [
            [0.01, 0.02, 0.2],
            [0.02, 0.02, 0.02],
            [0.001, 0.011, 0.012],
            [0.001, 0.1, 0.008],
        ]
    )
    for actual, reference in zip(holm(cases, 0.025), cases):
        assert (
            actual.tolist()
            == multipletests(reference, alpha=0.025, method="holm")[0].tolist()
        )
