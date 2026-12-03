import pandas as pd
import pytest

from research.phase06.real_development.prior_intraday_volatility import evaluate


def prices():
    sessions = pd.date_range("2023-01-03", periods=6, freq="B")
    opening = pd.DataFrame(
        {"STABLE": [10, 10, 10, 11, 12, 12], "VOLATILE": [10, 10, 20, 20, 19, 19]},
        index=sessions,
    ).astype(float)
    closing = opening.mul(pd.DataFrame(
        {"STABLE": [1, 1.01, 1.02, 1.03, 1.04, 1.05],
         "VOLATILE": [1, 1.30, 0.70, 1.30, 0.70, 1.30]},
        index=sessions,
    ))
    return sessions, opening, closing


def test_entry_day_and_future_prices_do_not_change_opening_signal():
    dates, opening, closing = prices()
    scores, chosen, labels, gap = evaluate(opening, closing, 2)
    assert chosen.columns.equals(opening.columns)
    assert not chosen.loc[dates[:2]].any().any()
    assert chosen.loc[dates[2], "STABLE"]
    assert labels.loc[dates[2], "STABLE"] == pytest.approx(0.1)
    assert gap.loc[dates[2]] == pytest.approx(0.05)
    assert pd.isna(gap.iloc[-1])

    changed_open = opening.copy()
    changed_close = closing.copy()
    changed_open.loc[dates[2]:, "STABLE"] *= 2
    changed_close.loc[dates[2]:, "VOLATILE"] *= 25
    rescored, reselected, _, _ = evaluate(changed_open, changed_close, 2)
    pd.testing.assert_series_equal(rescored.loc[dates[2]], scores.loc[dates[2]])
    pd.testing.assert_series_equal(reselected.loc[dates[2]], chosen.loc[dates[2]])


def test_label_does_not_skip_a_missing_session_or_reinterpret_signal():
    dates, opening, closing = prices()
    opening.loc[dates[3], "VOLATILE"] = float("nan")
    _, chosen, labels, gap = evaluate(opening, closing, 2)
    assert chosen.loc[dates[2], "STABLE"]
    assert pd.isna(labels.loc[dates[2], "VOLATILE"])
    assert pd.isna(gap.loc[dates[2]])
    assert not chosen.loc[dates[4]].any()
