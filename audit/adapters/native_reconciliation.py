"""Cross-check the observed SuperMind cash-equity export and its callback trace."""

from collections import Counter

import numpy as np
import pandas as pd
from scipy.optimize import linear_sum_assignment

from audit.adapters.evidence import EvidenceError, finite


PRICE_TOLERANCE = 0.000050001  # Four-decimal CSV vs callback quote.
FEE_TOLERANCE = 0.00000051
ACTIVE = {"PENDING_NEW", "ACTIVE", "PARTIALLY_FILLED", "PENDING_CANCEL"}
TERMINAL = {"FILLED", "CANCELLED", "REJECTED"}
SIDES = {"BUY", "SELL"}


def required(frame, columns, label, *, allow_empty=False):
    if not set(columns) <= set(frame) or (frame.empty and not allow_empty):
        raise EvidenceError(f"missing native {label} evidence")
    values = frame[list(columns)]
    if (
        values.isna().any().any()
        or values.astype("string").apply(lambda col: col.str.strip().eq("")).any().any()
    ):
        raise EvidenceError(f"missing native {label} field")
    return frame.copy()


def numeric(frame, column, *, integer=False, positive=False):
    values = finite(frame[column], column, min_rows=0)
    if (
        (values < 0).any()
        or (positive and (values == 0).any())
        or (integer and (values != np.floor(values)).any())
    ):
        raise EvidenceError(f"invalid native {column}")
    frame[column] = values


def timestamp(series):
    try:
        values = pd.to_datetime(series, format="mixed")
        # The observed native export and callback clock are exchange-local.
        if any(pd.isna(value) or value.tzinfo is not None for value in values):
            raise ValueError
        return values
    except (ValueError, TypeError, AttributeError) as exc:
        raise EvidenceError("unusable native exchange-local timestamp") from exc


def enum(series, prefix):
    return series.astype("string").str.removeprefix(prefix)


def match_exports(callbacks, export):
    """CSV has no fill ID. Match a multiset within exact keys, including valid split fills."""
    keys = ["execution_at", "security_id", "quantity"]
    csv_groups = export.groupby(keys, sort=False).indices
    callback_groups = callbacks.groupby(keys, sort=False).indices
    if csv_groups.keys() != callback_groups.keys():
        raise EvidenceError(
            "fill export and callbacks disagree on security, time or quantity"
        )
    for key, left_indices in callback_groups.items():
        right_indices = csv_groups[key]
        left, right = callbacks.iloc[left_indices], export.iloc[right_indices]
        if len(left) != len(right):
            raise EvidenceError("native callback and fill exports disagree on count")
        if Counter(left["side"]) != Counter(right["side"]):
            raise EvidenceError("order and fill export disagree on side")
        compatible = left["side"].to_numpy()[:, None] == right["side"].to_numpy()
        for field, tolerance in (
            ("price", PRICE_TOLERANCE),
            ("trading_cost", FEE_TOLERANCE),
        ):
            compatible &= np.isclose(
                left[field].to_numpy()[:, None],
                right[field].to_numpy(),
                atol=tolerance,
                rtol=0,
            )
        i, j = linear_sum_assignment(~compatible)
        if not compatible[i, j].all():
            raise EvidenceError(
                "native fill price, side or trading cost cannot be matched"
            )


def reconcile_orders(data):
    source = data["callbacks"]
    submits = required(source["submit"], ("order_id", "security_id"), "submission")
    orders = required(
        source["order"],
        ("order_id", "security_id", "order_at", "side", "quantity", "filled"),
        "order callback",
    )
    fills = required(
        source["trade"],
        (
            "order_id",
            "trade_id",
            "security_id",
            "execution_at",
            "quantity",
            "price",
            "trading_cost",
        ),
        "trade callback",
        allow_empty=True,
    )
    export = required(
        data["trades"],
        (
            "security_id",
            "execution_at",
            "side",
            "quantity",
            "price",
            "trading_cost",
            "tax",
            "commission",
        ),
        "trade export",
        allow_empty=True,
    )
    if submits["order_id"].duplicated().any():
        raise EvidenceError("duplicate submitted order ID")
    if fills["trade_id"].duplicated().any():
        raise EvidenceError("duplicate native trade ID")
    if (
        not set(fills["order_id"])
        <= set(orders["order_id"])
        <= set(submits["order_id"])
    ):
        raise EvidenceError("orphan native order or trade")
    for frame in (orders, fills, export):
        numeric(frame, "quantity", integer=True, positive=True)
    numeric(orders, "filled", integer=True)
    for frame in (fills, export):
        frame["execution_at"] = timestamp(frame["execution_at"])
        numeric(frame, "price", positive=True)
        numeric(frame, "trading_cost")
    for field in ("tax", "commission"):
        numeric(export, field)

    orders["order_at"] = timestamp(orders["order_at"])
    orders["side"] = enum(orders["side"], "SIDE.")
    export["side"] = enum(export["side"], "SIDE.")
    if not (set(orders["side"]) | set(export["side"])) <= SIDES:
        raise EvidenceError("unknown native order or trade side")
    orders["status"] = (
        enum(
            orders["native_status"]
            if "native_status" in orders
            else pd.Series(None, index=orders.index),
            "ORDER_STATUS.",
        )
        .replace("", "UNKNOWN")
        .fillna("UNKNOWN")
    )
    submitted_security = submits.set_index("order_id")["security_id"]
    fills["side"] = fills["order_id"].map(orders.groupby("order_id")["side"].first())
    gaps = []
    unknown_statuses = set(orders["status"]) - ACTIVE - TERMINAL
    counts = Counter()
    if set(submits["order_id"]) - set(orders["order_id"]):
        gaps.append("submitted orders without status callbacks")
    status_fills = fills.groupby("order_id", sort=False)
    for order_id, events in orders.groupby("order_id", sort=False):
        first, last = events.iloc[0], events.iloc[-1]
        executions = (
            status_fills.get_group(order_id)
            if order_id in status_fills.groups
            else fills.iloc[:0]
        )
        if (
            not events["security_id"].eq(submitted_security[order_id]).all()
            or not executions["security_id"].eq(first.security_id).all()
        ):
            raise EvidenceError("order and trade security mismatch")
        if events["side"].nunique() != 1 or (
            "side" in source["trade"]
            and not enum(source["trade"].loc[executions.index, "side"], "SIDE.")
            .eq(first.side)
            .all()
        ):
            raise EvidenceError("order and trade callback side mismatch")
        if (executions["execution_at"] < first.order_at).any():
            raise EvidenceError("trade precedes native order")
        if (
            events["quantity"].nunique() != 1
            or (events["filled"] > events["quantity"]).any()
            or executions["quantity"].sum() > first.quantity
        ):
            raise EvidenceError(
                "cumulative trade quantity exceeds or conflicts with order quantity"
            )
        if (
            not events["filled"].is_monotonic_increasing
            or not events["order_at"].is_monotonic_increasing
        ):
            raise EvidenceError(
                "native cumulative quantity or order time moves backwards"
            )
        terminal = np.flatnonzero(events["status"].isin(TERMINAL))
        if (
            terminal.size
            and not events["status"].iloc[terminal[0] :].eq(last.status).all()
        ):
            raise EvidenceError("native order status changed after a terminal state")
        actual = executions["quantity"].sum()
        if events.loc[events["status"].eq("FILLED"), "filled"].ne(first.quantity).any():
            raise EvidenceError("filled order reports less than its order quantity")
        parts = events.loc[events["status"].eq("PARTIALLY_FILLED"), "filled"]
        if ((parts <= 0) | (parts >= first.quantity)).any():
            raise EvidenceError("partially filled order reports a nonpartial quantity")
        if last.status == "REJECTED" and (actual or last.filled):
            raise EvidenceError("rejected order has trades")
        if last.status == "FILLED" and executions.empty:
            raise EvidenceError("filled order is missing trade records")
        if last.filled != actual:
            raise EvidenceError(
                "order cumulative filled quantity differs from trade records"
            )
        if last.status == "CANCELLED" and actual:
            if pd.isna(last.get("event_at")):
                gaps.append("cancellation time unavailable for partially filled order")
            elif (
                executions["execution_at"]
                > timestamp(pd.Series([last.event_at])).iloc[0]
            ).any():
                raise EvidenceError("trade occurred after native cancellation")
        counts[last.status if last.status not in unknown_statuses else "UNKNOWN"] += 1

    match_exports(fills, export)
    if unknown_statuses:
        gaps.append("unsupported native order status")
    if counts.keys() & ACTIVE:
        gaps.append("uncompleted native orders")
    return submits, orders, fills, export, counts, sorted(unknown_statuses), gaps


def reconcile_account(data, fills, export):
    account = required(
        data["callbacks"]["account"],
        (
            "observed_at",
            "cash_available",
            "cash_frozen",
            "market_value",
            "portfolio_value",
        ),
        "account callback",
    )
    nav = data["series"].loc[~data["series"]["is_anchor"]]
    dates = timestamp(account["observed_at"]).dt.strftime("%Y-%m-%d")
    if dates.tolist() != nav["date"].tolist():
        raise EvidenceError("native account snapshots and active NAV dates differ")
    fields = ["cash_available", "cash_frozen", "market_value", "portfolio_value"]
    for field in fields:
        account[field] = finite(account[field], field)
    vals = account[fields]
    if not np.allclose(
        vals["portfolio_value"], finite(nav["equity"], "equity"), rtol=0, atol=0.005
    ):
        raise EvidenceError("native account snapshot and NAV equity differ")
    if not np.allclose(
        vals.iloc[:, :3].sum(axis=1), vals["portfolio_value"], rtol=0, atol=0.01
    ):
        raise EvidenceError("native cash, market value and assets do not reconcile")
    cap = float(data["capital_base"])
    if (
        not np.isfinite(cap)
        or cap <= 0
        or not np.allclose(
            nav["nav"].astype(float) * cap, vals["portfolio_value"], rtol=0, atol=0.005
        )
    ):
        raise EvidenceError("native NAV and registered capital do not reconcile")
    costs = export["trading_cost"] - export["tax"] - export["commission"]
    if (costs < -FEE_TOLERANCE).any():
        raise EvidenceError("native fees are less than recorded tax and commission")
    days = fills["execution_at"].dt.strftime("%Y-%m-%d")
    observed_at = dict(zip(dates, timestamp(account["observed_at"])))
    if any(
        day not in observed_at or at > observed_at[day]
        for day, at in zip(days, fills["execution_at"])
    ):
        raise EvidenceError(
            "native trades lie outside the corresponding account observation"
        )
    signed = fills["side"].map({"BUY": -1, "SELL": 1}) * fills["quantity"]
    changes = (signed * fills["price"] - fills["trading_cost"]).groupby(days).sum()
    cash = vals["cash_available"] + vals["cash_frozen"]
    cash_delta = np.diff(np.r_[cap, cash.to_numpy()])
    residual = cash_delta - changes.reindex(dates, fill_value=0).to_numpy()

    return {
        "account_rows": len(account),
        "cash_flow_status": "RECONCILED_OBSERVED"
        if np.all(abs(residual) <= 0.01)
        else "INCONCLUSIVE",
        "max_unexplained_cash_cny": float(np.max(abs(residual))),
        "total_trade_notional_cny": float((fills["price"] * fills["quantity"]).sum()),
        "tax_cny": float(export["tax"].sum()),
        "commission_cny": float(export["commission"].sum()),
        "unattributed_fees_cny": float(costs.clip(lower=0).sum()),
        "positions": "UNKNOWN: no opening/closing position or corporate-action ledger",
        "trade_only_quantity_change": (-signed)
        .groupby(fills["security_id"])
        .sum()
        .astype(int)
        .to_dict(),
    }


def reconcile_native(data, *, expected_run_id=None):
    """Reconcile known facts; leave missing source semantics and positions inconclusive."""
    if (
        not data.get("run_id")
        or expected_run_id is not None
        and data["run_id"] != expected_run_id
    ):
        raise EvidenceError(
            "native backtest run ID is missing or differs from evidence package"
        )
    submits, orders, fills, export, statuses, unknown, gaps = reconcile_orders(data)
    account = reconcile_account(data, fills, export)
    if account["cash_flow_status"] == "INCONCLUSIVE":
        gaps.append(
            "unexplained cash delta: cash-flow or corporate-action originals required"
        )
    return {
        "run_id": data["run_id"],
        "fills": len(fills),
        "orders": len(submits),
        "order_events": len(orders),
        "fees_cny": float(fills["trading_cost"].sum()),
        "price_csv_tolerance_cny": PRICE_TOLERANCE,
        "order_status_counts": dict(statuses),
        "unknown_order_statuses": unknown,
        "gaps": gaps,
        "transaction_reconciliation": "INCONCLUSIVE" if gaps else "RECONCILED_OBSERVED",
        "full_correctness": "INCONCLUSIVE",
        **account,
    }
