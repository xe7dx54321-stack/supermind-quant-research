"""Compare observed fill prices with declared daily price benchmarks."""

from datetime import date
from decimal import Decimal, InvalidOperation

from audit.adapters.evidence import EvidenceError
from audit.adapters.native_reconciliation import PRICE_TOLERANCE

CALLBACK_TOLERANCE = Decimal("0.00000001")
EXPORT_TOLERANCE = Decimal(str(PRICE_TOLERANCE))


def decimal_price(value):
    try:
        price = Decimal(str(value))
        if not price.is_finite() or price <= 0:
            raise ValueError()
    except (ValueError, InvalidOperation):
        raise EvidenceError("expected a finite positive price") from None
    return price


def date_key(value):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value:
            raise ValueError()
    except (TypeError, ValueError):
        raise EvidenceError("expected an ISO trading date") from None
    return value


def compare_fill_price_references(fills, ordered_references, *, proportional_slippage):
    """Report a shared, unique match across supplied fills using an explicit slippage rate.

    Reference dates must come from the market calendar for the requested window.
    A price match identifies an observed price benchmark, not the engine's bar event.
    """
    try:
        slippage = Decimal(str(proportional_slippage))
        if not slippage.is_finite() or not 0 <= slippage < 1:
            raise ValueError()
    except (ValueError, InvalidOperation):
        raise EvidenceError("invalid proportional slippage") from None
    books = {}
    for row in ordered_references:
        book = books.setdefault(row["security_id"], {})
        day = date_key(row["day"])
        if book and day <= next(reversed(book)):
            raise EvidenceError("reference dates must be unique and strictly ordered")
        book[day] = (decimal_price(row["open"]), decimal_price(row["close"]))
    next_days = {symbol: dict(zip(book, list(book)[1:])) for symbol, book in books.items()}

    comparisons = []
    for fill in fills:
        symbol = fill["security_id"]
        book = books.get(symbol, {})
        day = date_key(fill["order_day"])
        next_day = next_days.get(symbol, {}).get(day)
        if not next_day:
            raise EvidenceError("missing current or following reference session")
        side = fill["side"]
        if side not in {"BUY", "SELL"}:
            raise EvidenceError("invalid fill side")
        multiplier = 1 + slippage / 2 if side == "BUY" else 1 - slippage / 2
        raw_callback = decimal_price(fill["callback_price"])
        raw_export = decimal_price(fill["export_price"])
        if abs(raw_callback - raw_export) > EXPORT_TOLERANCE:
            raise EvidenceError("callback and export prices disagree")
        checks = {}
        for label, price in (
            ("SAME_SESSION_OPEN", book[day][0]),
            ("SAME_SESSION_CLOSE", book[day][1]),
            ("NEXT_SESSION_OPEN", book[next_day][0]),
        ):
            expected = price * multiplier
            callback_distance = abs(raw_callback - expected)
            export_distance = abs(raw_export - expected)
            checks[label] = {
                "callback_abs_residual_cny": str(callback_distance.normalize()),
                "export_abs_residual_cny": str(export_distance.normalize()),
                "match": (
                    callback_distance <= CALLBACK_TOLERANCE
                    and export_distance <= EXPORT_TOLERANCE
                ),
            }
        comparisons.append({
            "security_id": symbol,
            "order_day": day,
            "next_session_day": next_day,
            "side": side,
            "checks": checks,
            "matching_references": [label for label, item in checks.items() if item["match"]],
        })
    if not comparisons:
        raise EvidenceError("no observed native fills to compare")
    first_matches = comparisons[0]["matching_references"]
    match = first_matches[0] if len(first_matches) == 1 and all(
        row["matching_references"] == first_matches for row in comparisons
    ) else None
    return {
        "status": "UNIQUE_OBSERVED_REFERENCE" if match else "INCONCLUSIVE",
        "reference": match,
        "proportional_slippage": str(slippage),
        "callback_abs_tolerance_cny": str(CALLBACK_TOLERANCE),
        "export_abs_tolerance_cny": str(EXPORT_TOLERANCE),
        "fills": comparisons,
    }
