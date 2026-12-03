"""Capture the tiny, read-only SuperMind reference window for native fills."""

import json

import pandas as pd
from mindgo_api import get_price, get_trade_days


def dates_at_market(index):
    dates = pd.DatetimeIndex(index)
    if dates.tz is not None:
        dates = dates.tz_convert("Asia/Shanghai").tz_localize(None)
    return dates.normalize()


def main():
    scope = SM_DEVELOPMENT_SCOPE
    spec = SM_RESEARCH_PARAMETERS
    symbol = spec["symbol"]
    start, end = spec["start"], spec["end"]
    if symbol not in scope["symbols"] or not scope["window"]["start"] <= start <= end <= scope["window"]["end"]:
        raise ValueError("reference parameters exceed the registered scope")
    columns = ["open", "close"]
    market_days = dates_at_market(get_trade_days(start_date=start, end_date=end))
    frame = get_price(
        securities=symbol, start_date=start, end_date=end, fre_step="1d", fields=columns,
        skip_paused=False, fq=None, bar_count=0, is_panel=False,
    )
    if not isinstance(frame, pd.DataFrame) or not set(columns) <= set(frame.columns):
        raise ValueError("expected a daily price table")
    frame = frame.loc[:, columns].copy()
    frame.index = dates_at_market(frame.index)
    if (
        frame.index.has_duplicates or market_days.has_duplicates or not len(market_days)
        or frame.index.hasnans or market_days.hasnans
        or set(frame.index) != set(market_days)
        or market_days.min() < pd.Timestamp(start) or market_days.max() > pd.Timestamp(end)
    ):
        raise ValueError("security days differ from the provider calendar or declared range")
    frame = frame.sort_index()
    if not len(frame) or not (frame > 0).all().all():
        raise ValueError("missing or invalid prices")
    result = {
        "symbol": symbol,
        "source": "SuperMind get_trade_days + get_price, 1d, unadjusted",
        "rows": [
            {"day": date.date().isoformat(), "open": float(prices["open"]), "close": float(prices["close"])}
            for date, prices in frame.iterrows()
        ],
    }
    print("PH06_REFERENCE " + json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
