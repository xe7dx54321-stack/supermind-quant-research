"""One development-only check of lagged cross-sectional reversal on three equities."""

import json

import numpy as np
import pandas as pd
from mindgo_api import get_price


def main():
    scope = SM_DEVELOPMENT_SCOPE
    symbols = sorted(scope["symbols"])
    window = scope["window"]
    lookback = SM_RESEARCH_PARAMETERS["lookback_sessions"]
    minimum = SM_RESEARCH_PARAMETERS["minimum_complete_dates"]
    print("Phase 06 recovery: requesting registered daily closes for the reversal contrast")
    prices = get_price(
        securities=symbols,
        start_date=window["start"],
        end_date=window["end"],
        fre_step="1d",
        fields=["close"],
        skip_paused=False,
        fq=None,
        bar_count=0,
        is_panel=False,
    )
    if not isinstance(prices, dict) or set(prices) != set(symbols):
        raise ValueError("expected daily closes for exactly the registered symbols")
    close = {}
    for symbol in symbols:
        frame = prices[symbol]
        if (
            not isinstance(frame, pd.DataFrame)
            or list(frame.columns) != ["close"]
            or not isinstance(frame.index, pd.DatetimeIndex)
        ):
            raise ValueError("expected one close column with a timestamp index")
        dates = frame.index
        if dates.tz is not None:
            dates = dates.tz_convert("Asia/Shanghai").tz_localize(None)
        dates = dates.normalize()
        if (
            dates.hasnans
            or dates.has_duplicates
            or (dates < pd.Timestamp(window["start"])).any()
            or (dates > pd.Timestamp(window["end"])).any()
        ):
            raise ValueError("invalid or out-of-range dates in daily closes")
        values = pd.to_numeric(frame["close"], errors="coerce").to_numpy(dtype=float)
        close[symbol] = pd.Series(values, index=dates, dtype=float)

    panel = pd.DataFrame(close).sort_index()
    panel = panel.where(np.isfinite(panel) & (panel > 0))
    # Match a fixed signal at t to a label starting at the following close.
    full_lookback = panel.notna().rolling(lookback + 1).sum().eq(lookback + 1)
    signal = (panel / panel.shift(lookback) - 1).where(full_lookback)
    later = panel.shift(-2) / panel.shift(-1) - 1
    valid = np.isfinite(signal).all(axis=1) & np.isfinite(later).all(axis=1)
    unique_low = signal.eq(signal.min(axis=1), axis=0).sum(axis=1).eq(1)
    usable = valid & unique_low
    signals = signal.loc[usable]
    labels = later.loc[usable]
    selection = signals.eq(signals.min(axis=1), axis=0)
    gap = labels.where(selection).sum(axis=1) - labels.mean(axis=1)
    adequate = len(gap) >= minimum
    summary = {
        "evaluation": "lagged_cross_sectional_reversal_vs_equal_weight",
        "status": "DESCRIPTIVE" if adequate else "INSUFFICIENT_COVERAGE",
        "union_dates": len(panel),
        "valid_closes_by_symbol": {symbol: int(panel[symbol].notna().sum()) for symbol in symbols},
        "complete_dates_before_ties": int(valid.sum()),
        "ties_excluded": int((valid & ~unique_low).sum()),
        "evaluations": len(gap),
        "selection_counts": {symbol: int(selection[symbol].sum()) for symbol in symbols},
        "positive_gap_dates": int((gap > 0).sum()) if adequate else None,
        "mean_gap_bp": round(float(gap.mean()) * 10000, 3) if adequate else None,
    }
    print("PHASE06_RECOVERY " + json.dumps(summary, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
