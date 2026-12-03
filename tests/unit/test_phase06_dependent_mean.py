import numpy as np
import pytest
from scipy import stats

from audit.statistics.phase06_dependent_mean import diagnostic
from control.canonical import ControlError


def test_ordered_groups_against_scipy_one_sample_and_simultaneous_bounds():
    groups = np.arange(8) / 2000
    values = np.repeat(groups, 126)
    boundary = .002
    observed = diagnostic(values, boundary, 3)
    exact = stats.ttest_1samp(groups, boundary, alternative="greater")
    assert observed["statistic"] == pytest.approx(exact.statistic)
    assert observed["pass_raw_p"] == pytest.approx(exact.pvalue)
    assert observed["fail_raw_p"] == pytest.approx(1 - exact.pvalue)
    assert observed["group_means"] == pytest.approx(groups)
    ci = stats.t.interval(1 - .05 / 3, 7, loc=groups.mean(), scale=stats.sem(groups))
    assert observed["interval"] == pytest.approx(ci)


@pytest.mark.parametrize("values", [[0.001] * 1008, [0.01] * 1007, [float("nan")] * 1008])
def test_dependent_diagnostic_rejects_unusable_windows(values):
    with pytest.raises(ControlError, match="INCONCLUSIVE"):
        diagnostic(values, .0002, 1)
