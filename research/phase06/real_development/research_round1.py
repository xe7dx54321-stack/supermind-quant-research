"""Explore next-session movement clustering in three authorized development equities."""

import json

import numpy as np
import pandas as pd
from mindgo_api import get_price


def main():
    scope = SM_DEVELOPMENT_SCOPE
    symbols = scope["symbols"]
    start, end = scope["window"]["start"], scope["window"]["end"]
    threshold = SM_RESEARCH_PARAMETERS["high_move_threshold"]
    minimum = SM_RESEARCH_PARAMETERS["minimum_dates_per_group"]
    print("Phase 06 round 1: requesting authorized development daily closes")
    response = get_price(
        securities=symbols,
        start_date=start,
        end_date=end,
        fre_step="1d",
        fields=["close"],
        skip_paused=False,
        fq=None,
        bar_count=0,
        is_panel=False,
    )
    if not isinstance(response, dict) or set(response) != set(symbols):
        raise ValueError("get_price response did not contain exactly the requested symbols")

    closes = {}
    for symbol in symbols:
        frame = response[symbol]
        if not isinstance(frame, pd.DataFrame) or list(frame.columns) != ["close"]:
            raise ValueError("unexpected daily close schema")
        if not isinstance(frame.index, pd.DatetimeIndex):
            raise ValueError("expected a timestamp index from get_price")
        dates = frame.index
        if dates.tz is not None:
            dates = dates.tz_convert("Asia/Shanghai").tz_localize(None)
        dates = dates.normalize()
        if (
            dates.hasnans
            or dates.has_duplicates
            or ((dates < pd.Timestamp(start)) | (dates > pd.Timestamp(end))).any()
        ):
            raise ValueError("invalid or out-of-scope dates in daily closes")
        values = pd.to_numeric(frame["close"], errors="coerce").to_numpy(dtype=float)
        closes[symbol] = pd.Series(values, index=dates, dtype=float)

    # Align to the union of supplied dates. A missing close invalidates both
    # incident returns. Independently verifying exchange sessions is separate.
    panel = pd.DataFrame(closes).sort_index()
    available = np.isfinite(panel) & (panel > 0)
    valid = panel.where(available)
    change = (valid / valid.shift(1) - 1).replace([np.inf, -np.inf], np.nan)
    activity = change.abs().median(axis=1, skipna=False)
    paired = pd.concat(
        [activity.rename("current"), activity.shift(-1).rename("later")], axis=1
    ).dropna()
    high = paired.loc[paired["current"] >= threshold, "later"]
    ordinary = paired.loc[paired["current"] < threshold, "later"]
    adequate = len(high) >= minimum and len(ordinary) >= minimum
    result = {
        "evaluation": "next_observed_session_activity_gap",
        "status": "DESCRIPTIVE" if adequate else "INSUFFICIENT_GROUP_COVERAGE",
        "union_dates": len(panel),
        "valid_closes_by_symbol": {symbol: int(available[symbol].sum()) for symbol in symbols},
        "complete_activity_dates": int(activity.notna().sum()),
        "paired_dates": len(paired),
        "high_activity_dates": len(high),
        "ordinary_activity_dates": len(ordinary),
        "conditional_median_gap_bp": round(float((high.median() - ordinary.median()) * 10000), 3)
        if adequate else None,
    }
    print("PHASE06_ROUND1 " + json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
