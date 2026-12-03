"""Test explicit next-open matching with a prior-close gate and zero price slippage."""

from math import isfinite

from mindgo_api import *


def init(context):
    g.symbol = "000001.SZ"
    g.schedule = {
        "2023-01-12": ("2023-01-11", 100),
        "2023-01-17": ("2023-01-16", 0),
    }
    g.signals = {}
    g.submitted = set()
    g.sequence = 0
    subscribe(g.symbol)
    set_benchmark(g.symbol)
    set_execution("next_open")
    set_slippage(PriceSlippage(0.0), type="STOCK")
    trace("CONFIG", "next_open", "0.0")


def trace(event, *fields):
    g.sequence += 1
    detail = "|".join(str(value) for value in fields)
    log.info(f"PH06TIME|{g.sequence}|{event}|{detail}")


def before_trading(context):
    clock = get_datetime()
    day = clock.date().isoformat()
    if day not in g.schedule:
        return
    expected, target = g.schedule[day]
    frame = history(
        g.symbol, ["close"], bar_count=3, fre_step="1d",
        skip_paused=False, fq=None, df=True, is_panel=False,
    )
    if frame is None or frame.empty or "close" not in frame.columns:
        trace("NO_SIGNAL", clock, day, "MISSING_HISTORY")
        return
    indexes = [stamp for stamp in frame.index if stamp.date().isoformat() == expected]
    if len(indexes) != 1 or expected >= day:
        trace("NO_SIGNAL", clock, day, "PRIOR_SESSION_NOT_UNIQUE")
        return
    bar_stamp = indexes[0]
    prior_close = frame.loc[bar_stamp, "close"]
    if not isfinite(prior_close) or prior_close <= 0:
        trace("NO_SIGNAL", clock, day, "INVALID_PRIOR_CLOSE")
        return
    g.signals[day] = (bar_stamp, target)
    trace("SIGNAL", clock, day, bar_stamp, g.symbol, target)


def handle_bar(context, bar_dict):
    clock = get_datetime()
    day = clock.date().isoformat()
    if day not in g.signals or day in g.submitted:
        return
    bar_stamp, target = g.signals[day]
    g.submitted.add(day)
    trace("INTENT", clock, bar_stamp, g.symbol, target)
    order_id = order_target(g.symbol, target)
    trace("RETURN", get_datetime(), g.symbol, order_id)


def on_order(context, odr):
    trace(
        "ORDER", get_datetime(), odr.created, odr.datetime, odr.order_id, odr.symbol,
        odr.order_type, odr.amount, odr.filled_amount, odr.status,
    )


def on_trade(context, trade):
    trace(
        "TRADE", get_datetime(), trade.trading_datetime, trade.order_id, trade.exec_id,
        trade.order_book_id, trade.last_quantity, trade.last_price, trade.transaction_cost,
    )
