#!/usr/bin/env python3
"""Replay the explicit matching control and its subsequent development evaluation."""

import argparse
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from audit.adapters.native_execution_price import compare_fill_price_references
from control import ledger
from control.canonical import digest, file_digest
from scripts.replay_phase06_native_price_reference import (
    REFERENCE_ATTEMPT,
    linked_fills,
    original,
)

NATIVE_ATTEMPT = "exec-ade69f14471a482ab16b759b805e1145"
BACKTEST_ID = "6b119b985000724e6ecbd026"
RESEARCH_ATTEMPT = "exec-ae5e381185084a4487e5cc0ce3c2bf3c"
SOURCES = ROOT / "research/phase06/real_development"


def verified_manifest(db, root, attempt, basename):
    capture_raw, capture_ref = original(db, root, attempt, "capture.json")
    capture = json.loads(capture_raw)
    saved = db.execute(
        "SELECT payload FROM events WHERE entity=? AND action='SUPERMIND_DEVELOPMENT_MANIFEST'",
        (attempt,),
    ).fetchone()
    if saved is None:
        raise ValueError("missing locked inputs")
    manifest = json.loads(saved["payload"])
    source = SOURCES / f"{basename}.py"
    config = SOURCES / f"{basename}.config.json"
    if (
        capture["observed_execution"] != "COMPLETED"
        or capture["manifest_sha256"] != digest(manifest)
        or manifest["objects"]["code"]["sha256"] != file_digest(source)
        or manifest["objects"]["config"]["sha256"] != file_digest(config)
    ):
        raise ValueError("completed execution and locked inputs are required")
    return {
        "manifest_sha256": capture["manifest_sha256"],
        "source_sha256": manifest["objects"]["code"]["sha256"],
        "config_sha256": manifest["objects"]["config"]["sha256"],
        "capture_artifact": capture_ref,
    }


def stdout_json(stdout, marker):
    match = re.search(rf"^{marker} (\{{.+\}})$", stdout, re.M)
    if not match:
        raise ValueError(f"missing structured output {marker}")
    return json.loads(match[1])


def verified_clock(log):
    events = [line.split("PH06TIME|", 1)[1].split("|") for line in log.splitlines() if "PH06TIME|" in line]
    if not events or events[0] != ["1", "CONFIG", "next_open", "0.0"]:
        raise ValueError("explicit configuration completion marker is absent")
    if [int(event[0]) for event in events] != list(range(1, len(events) + 1)):
        raise ValueError("callback sequence is not contiguous")
    signals, intents, ordered, fills = {}, {}, {}, {}
    returned = set()
    for _, action, *fields in events[1:]:
        if action == "SIGNAL":
            stamp, day, prior, security, target = fields
            if day in signals or datetime.fromisoformat(stamp).date().isoformat() != day or prior[:10] >= day:
                raise ValueError("invalid prior-day signal")
            signals[day] = (stamp, prior, security, target)
        elif action == "INTENT":
            stamp, prior, security, target = fields
            day = stamp[:10]
            signal = signals.get(day)
            if day in intents or signal is None or signal[1:] != (prior, security, target) or signal[0] >= stamp:
                raise ValueError("order intent precedes or differs from its signal")
            intents[day] = (stamp, security)
        elif action == "ORDER":
            stamp, _, _, order, security, *_ = fields
            day = stamp[:10]
            if day not in intents or intents[day] != (stamp, security):
                raise ValueError("unexpected order callback")
            if ordered.setdefault(order, day) != day:
                raise ValueError("order crosses callback sessions")
        elif action == "TRADE":
            stamp, execution, order, _, security, *_ = fields
            day = stamp[:10]
            if day in fills or ordered.get(order) != day or intents[day] != (execution, security) or execution != stamp:
                raise ValueError("unexpected trade callback")
            fills[day] = (stamp, order)
        elif action == "RETURN":
            stamp, security, order_id = fields
            day = stamp[:10]
            if day in returned or fills.get(day) != (stamp, order_id) or intents[day][1] != security:
                raise ValueError("unexpected terminal submission callback")
            returned.add(day)
        else:
            raise ValueError(f"unexpected callback evidence {action}")
    if not (set(signals) == set(intents) == set(fills) == returned) or len(fills) != 2:
        raise ValueError("need two complete signal, order and trade chains")
    return [
        {
            "session": day, "signal_source_day": signals[day][1][:10],
            "signal_at": signals[day][0], "intent_at": intents[day][0],
            "trade_at": fills[day][0], "target_shares": int(signals[day][3]),
        }
        for day in sorted(fills)
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=ROOT / ".local/phase06_real/ledger")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.state.resolve()
    with sqlite3.connect((root / "ledger.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        ledger.verify_chain(db)
        native_lock = verified_manifest(db, root, NATIVE_ATTEMPT, "native_explicit_open")
        original_report, report_ref = original(db, root, NATIVE_ATTEMPT, "回测报告.md")
        if BACKTEST_ID not in original_report:
            raise ValueError("provider report id differs")
        log, log_ref = original(db, root, NATIVE_ATTEMPT, "日志.log")
        trades, trades_ref = original(db, root, NATIVE_ATTEMPT, "交易记录.csv")
        _, nav_ref = original(db, root, NATIVE_ATTEMPT, "净值曲线.csv")
        _, html_ref = original(db, root, NATIVE_ATTEMPT, "回测报告.html")
        clock = verified_clock(log)
        ref_stdout, ref_id = original(db, root, REFERENCE_ATTEMPT, "execute.txt")
        reference = stdout_json(ref_stdout, "PH06_REFERENCE")
        prices = [row | {"security_id": reference["symbol"]} for row in reference["rows"]]
        comparison = compare_fill_price_references(linked_fills(log, trades), prices, proportional_slippage="0")
        if comparison["reference"] != "SAME_SESSION_OPEN":
            raise ValueError("comparison does not support the preregistered opening-price label")

        research_lock = verified_manifest(db, root, RESEARCH_ATTEMPT, "prior_intraday_volatility")
        research_stdout, research_ref = original(db, root, RESEARCH_ATTEMPT, "execute.txt")
        aggregate = stdout_json(research_stdout, "PH06_VOLATILITY")
        checkpoint = db.execute(
            "SELECT seq,sha256 FROM events WHERE entity=? AND action='STATE_TRANSITION' "
            "AND json_extract(payload,'$.previous')='STARTED' ORDER BY seq LIMIT 1",
            (RESEARCH_ATTEMPT,),
        ).fetchone()
        result = {
            "scope": "IMPLEMENTER_REVIEW_DEVELOPMENT_ONLY",
            "checkpoint": dict(checkpoint),
            "explicit_control": {
                "attempt": NATIVE_ATTEMPT, "native_backtest_id": BACKTEST_ID,
                "configuration_marker": {"execution": "next_open", "slippage": "0.0"},
                "locked_inputs": native_lock,
                "clock": clock, "price_comparison": comparison,
                "originals": {
                    "report": report_ref, "html_report": html_ref, "nav": nav_ref,
                    "log": log_ref, "trades": trades_ref, "price_reference": ref_id,
                },
            },
            "research": {
                "attempt": RESEARCH_ATTEMPT, "locked_inputs": research_lock,
                "original_execution": research_ref, "aggregate": aggregate,
            },
        }
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")


if __name__ == "__main__":
    main()
