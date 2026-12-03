"""Synthetic stock order, fill and account export in the observed Phase 04 format."""

import pandas as pd

from audit.adapters.evidence import LOG_COLUMNS

RUN_ID = "aaaaaaaaaaaaaaaaaaaaaaaa"
ORDER_TIME = "2023-01-04 09:31:00"


def native_case(parts=(100,), *, final_status="FILLED", final_quantity=None):
    callbacks = {
        "submit": pd.DataFrame(
            [("2", "000001.SZ", "100", "order-a")], columns=LOG_COLUMNS["SUBMIT"]
        ),
        "order": pd.DataFrame(
            [
                (
                    "order-a",
                    "000001.SZ",
                    ORDER_TIME,
                    "SIDE.BUY",
                    "100",
                    "0",
                    "ORDER_STATUS.ACTIVE",
                ),
                (
                    "order-a",
                    "000001.SZ",
                    ORDER_TIME,
                    "SIDE.BUY",
                    "100",
                    str(sum(parts) if final_quantity is None else final_quantity),
                    "ORDER_STATUS." + final_status,
                ),
            ],
            columns=LOG_COLUMNS["ORDER"],
        ),
        "trade": pd.DataFrame(
            [
                (
                    "order-a",
                    f"fill-{index}",
                    ORDER_TIME,
                    "000001.SZ",
                    str(qty),
                    "10.12345",
                    "1",
                )
                for index, qty in enumerate(parts)
            ],
            columns=LOG_COLUMNS["TRADE"],
        ),
    }
    callbacks["order"]["event_at"] = [ORDER_TIME, "2023-01-04 10:00:00"]
    trades = pd.DataFrame(
        [
            {
                "execution_at": ORDER_TIME,
                "security_id": "000001.SZ",
                "side": "BUY",
                "quantity": qty,
                "price": 10.1235,
                "trading_cost": 1,
                "tax": 0,
                "commission": 1,
            }
            for qty in parts
        ],
        columns=[
            "execution_at",
            "security_id",
            "side",
            "quantity",
            "price",
            "trading_cost",
            "tax",
            "commission",
        ],
    )
    cash = 10000 - 10.12345 * sum(parts) - len(parts)
    market = 10 * sum(parts)
    callbacks["account"] = pd.DataFrame(
        [
            ("1", "2023-01-03 15:30:00", 10000, 0, 0, 10000),
            ("2", "2023-01-04 15:30:00", cash, 0, market, cash + market),
        ],
        columns=LOG_COLUMNS["ACCOUNT"],
    )
    series = pd.DataFrame(
        {
            "date": ["2023-01-02", "2023-01-03", "2023-01-04"],
            "is_anchor": [True, False, False],
            "equity": [10000, 10000, cash + market],
            "nav": [1, 1, (cash + market) / 10000],
        }
    )
    return {
        "callbacks": callbacks,
        "trades": trades,
        "series": series,
        "run_id": RUN_ID,
        "capital_base": 10000,
    }
