"""Deterministic native execution control on one authorized development equity."""

from math import isfinite

from mindgo_api import *


def init(context):
    g.symbol = "000001.SZ"
    g.targets = {"2023-01-12": 100, "2023-01-17": 0}
    g.handled = set()
    subscribe(g.symbol)
    set_benchmark(g.symbol)


def handle_bar(context, bar_dict):
    timestamp = get_datetime()
    day = timestamp.date().isoformat()
    if day not in g.targets or day in g.handled:
        return
    g.handled.add(day)
    target = g.targets[day]
    try:
        bar = bar_dict[g.symbol]
    except KeyError:
        log.warn(f"PH06_SKIP|{timestamp}|{g.symbol}|{target}|MISSING_BAR")
        return
    if (
        bar.datetime.date() != timestamp.date()
        or bar.is_paused
        or not isfinite(bar.close)
        or bar.close <= 0
    ):
        log.warn(f"PH06_SKIP|{timestamp}|{g.symbol}|{target}|INVALID_OR_PAUSED_BAR")
        return
    order_id = order_target(g.symbol, target)
    log.info(f"PH06_SUBMIT|{timestamp}|{g.symbol}|{target}|{order_id}")


def on_order(context, odr):
    log.info(
        f"PH06_ORDER|{odr.order_id}|{odr.symbol}|{odr.datetime}|"
        f"{odr.order_type}|{odr.amount}|{odr.filled_amount}|{odr.status}"
    )


def on_trade(context, trade):
    log.info(
        f"PH06_TRADE|{trade.order_id}|{trade.exec_id}|{trade.trading_datetime}|"
        f"{trade.order_book_id}|{trade.last_quantity}|{trade.last_price}|{trade.transaction_cost}"
    )


def after_trading(context):
    portfolio = context.portfolio
    positions = portfolio.positions
    quantity = positions[g.symbol].amount if g.symbol in positions.keys() else 0
    log.info(
        f"PH06_ACCOUNT|{portfolio.datetime}|{portfolio.available_cash}|"
        f"{portfolio.frozen_cash}|{portfolio.market_value}|{portfolio.portfolio_value}|{quantity}"
    )
