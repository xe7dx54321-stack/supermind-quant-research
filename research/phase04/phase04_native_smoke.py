"""Fixed evidence smoke test. Run only with the official native backtest API."""

from mindgo_api import *


def init(context):
    g.sessions = 0
    set_benchmark("000300.SH")


def handle_bar(context, bar_dict):
    g.sessions += 1
    if g.sessions in (2, 7):
        target = 100 if g.sessions == 2 else 0
        order_id = order_target("000001.SZ", target)
        log.info(f"PH04_SUBMIT|{g.sessions}|000001.SZ|{target}|{order_id}")


def on_order(context, odr):
    log.info(
        f"PH04_ORDER|{odr.order_id}|{odr.symbol}|{odr.datetime}|"
        f"{odr.order_type}|{odr.amount}|{odr.filled_amount}|{odr.status}"
    )


def on_trade(context, trade):
    log.info(
        f"PH04_TRADE|{trade.order_id}|{trade.exec_id}|{trade.trading_datetime}|"
        f"{trade.order_book_id}|{trade.last_quantity}|{trade.last_price}|{trade.transaction_cost}"
    )


def after_trading(context):
    portfolio = context.portfolio
    log.info(
        f"PH04_ACCOUNT|{g.sessions}|{portfolio.datetime}|{portfolio.available_cash}|"
        f"{portfolio.frozen_cash}|{portfolio.market_value}|{portfolio.portfolio_value}"
    )
