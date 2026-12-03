import pytest

from audit.adapters.evidence import EvidenceError
from audit.adapters.native_execution_price import compare_fill_price_references

SYMBOL = "000001.SZ"


def quotes(opening, closing, next_opening):
    return [
        {"security_id": SYMBOL, "day": "2023-01-12", "open": opening, "close": closing},
        {"security_id": SYMBOL, "day": "2023-01-13", "open": next_opening, "close": "12.00"},
    ]


def fill(callback, displayed, side="BUY"):
    return {
        "security_id": SYMBOL, "order_day": "2023-01-12", "side": side,
        "callback_price": callback, "export_price": displayed,
    }


def test_price_scope_uses_fill_side_and_csv_rounding():
    for observed in (fill("10.04003", "10.0400"), fill("10.01997", "10.0200", "SELL")):
        result = compare_fill_price_references(
            [observed], quotes("10.03", "13.00", "13.01"), proportional_slippage="0.002"
        )
        assert result["reference"] == "SAME_SESSION_OPEN"
        assert result["fills"][0]["checks"]["NEXT_SESSION_OPEN"]["match"] is False


def test_multiple_compatible_references_are_inconclusive():
    result = compare_fill_price_references(
        [fill("10.04003", "10.0400")],
        quotes("10.03", "10.03", "10.07"), proportional_slippage="0.002",
    )
    assert result["status"] == "INCONCLUSIVE"
    assert result["reference"] is None


def test_missing_next_session_and_conflicting_originals_are_rejected():
    with pytest.raises(EvidenceError, match="following reference"):
        compare_fill_price_references(
            [fill("10.04003", "10.0400")],
            quotes("10.03", "13.00", "13.01")[:1], proportional_slippage="0.002",
        )
    with pytest.raises(EvidenceError, match="callback and export"):
        compare_fill_price_references(
            [fill("10.04003", "10.19")],
            quotes("10.03", "13.00", "13.01"), proportional_slippage="0.002",
        )
