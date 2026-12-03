"""Evaluate historical relative volatility with a dated open-to-open diagnostic."""

import json

import numpy as np
import pandas as pd


def evaluate(opening, closing, lookback):
    """Return scores available before each open, and separately aligned price labels."""
    prior_intraday = (closing / opening - 1).shift(1)
    scores = prior_intraday.rolling(lookback, min_periods=lookback).std(ddof=1)
    lowest = scores.eq(scores.min(axis=1), axis=0)
    unique_choice = scores.notna().all(axis=1) & lowest.sum(axis=1).eq(1)
    chosen = lowest.where(unique_choice, False, axis=0)
    labels = opening.shift(-1) / opening - 1
    evaluable = chosen.any(axis=1) & labels.notna().all(axis=1)
    selected = labels.where(chosen).sum(axis=1, min_count=1)
    gap = (selected - labels.mean(axis=1, skipna=False)).where(evaluable)
    return scores, chosen, labels, gap


def dates_at_market(index):
    dates = pd.DatetimeIndex(index)
    if dates.tz is not None:
        dates = dates.tz_convert("Asia/Shanghai").tz_localize(None)
    return dates.normalize()


def main():
    from mindgo_api import get_price, get_trade_days

    scope = SM_DEVELOPMENT_SCOPE
    params = SM_RESEARCH_PARAMETERS
    symbols = sorted(scope["symbols"])
    start, end = scope["window"]["start"], scope["window"]["end"]
    sessions = dates_at_market(get_trade_days(start_date=start, end_date=end))
    if (
        not len(sessions) or sessions.has_duplicates or sessions.hasnans
        or not sessions.is_monotonic_increasing
        or sessions.min() < pd.Timestamp(start) or sessions.max() > pd.Timestamp(end)
    ):
        raise ValueError("invalid provider calendar in the registered development window")

    prices = get_price(
        securities=symbols, start_date=start, end_date=end, fields=["open", "close", "is_paused"],
        fre_step="1d", fq=None, skip_paused=False, bar_count=0, is_panel=False,
    )
    if not isinstance(prices, dict) or set(prices) != set(symbols):
        raise ValueError("provider response differs from the registered universe")

    opening, closing, valid_days = {}, {}, {}
    for symbol in symbols:
        frame = prices[symbol]
        if not isinstance(frame, pd.DataFrame) or not {"open", "close", "is_paused"} <= set(frame):
            raise ValueError("missing daily price or trading-state field")
        frame = frame.copy()
        frame.index = dates_at_market(frame.index)
        if frame.index.has_duplicates or frame.index.hasnans or not frame.index.isin(sessions).all():
            raise ValueError("security dates differ from the declared provider calendar")
        frame = frame.reindex(sessions)
        open_values = pd.to_numeric(frame["open"], errors="coerce")
        close_values = pd.to_numeric(frame["close"], errors="coerce")
        traded = frame["is_paused"].eq(False)
        opening[symbol] = open_values.where(traded & np.isfinite(open_values) & open_values.gt(0))
        closing[symbol] = close_values.where(traded & np.isfinite(close_values) & close_values.gt(0))
        valid_days[symbol] = int((opening[symbol].notna() & closing[symbol].notna()).sum())

    scores, chosen, labels, gap = evaluate(
        pd.DataFrame(opening), pd.DataFrame(closing), params["lookback_sessions"]
    )
    observed = gap.dropna()
    enough = len(observed) >= params["min_paired_sessions"]
    result = {
        "evaluation": "prior_intraday_volatility_vs_equal_weight_open_to_open",
        "status": "DESCRIPTIVE" if enough else "INSUFFICIENT_COVERAGE",
        "calendar_sessions": len(sessions),
        "valid_sessions_by_symbol": valid_days,
        "sessions_with_complete_scores": int(scores.notna().all(axis=1).sum()),
        "sessions_with_unique_choice": int(chosen.any(axis=1).sum()),
        "sessions_with_complete_labels": int(labels.notna().all(axis=1).sum()),
        "evaluated_sessions": len(observed),
        "first_evaluated_session": observed.index[0].date().isoformat() if len(observed) else None,
        "last_evaluated_session": observed.index[-1].date().isoformat() if len(observed) else None,
        "selection_counts": {symbol: int(chosen.loc[observed.index, symbol].sum()) for symbol in symbols},
        "positive_active_return_sessions": int((observed > 0).sum()) if enough else None,
        "mean_active_return_bp": round(float(observed.mean()) * 10000, 3) if enough else None,
    }
    print("PH06_VOLATILITY " + json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
