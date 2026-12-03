#!/usr/bin/env python3
"""Replay the fixed Phase 06 native price comparison from read-only originals."""

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from audit.adapters.native_execution_price import compare_fill_price_references
from control import ledger, store
from control.canonical import digest, file_digest

REFERENCE_ATTEMPT = "exec-2ab7360002b24150a8821e174ee78add"
NATIVE_ATTEMPTS = {
    "exec-111dad17c24947c58fc0faa7390400d9": "6b118a721d93ee801669e839",
    "exec-c0dab39858044d20b73aa9c9c4059e79": "6b11938b1fd5a2cc94c5165e",
}
SOURCE_ROOT = ROOT / "research/phase06/real_development/native_matching_reference"


def original(db, root, attempt, name):
    row = db.execute(
        "SELECT a.* FROM events e JOIN artifacts a ON a.id=json_extract(e.payload,'$.artifact_id') "
        "WHERE e.action='RUN_FILE' AND e.entity=? AND json_extract(e.payload,'$.file')=?",
        (attempt, name),
    ).fetchone()
    if row is None:
        raise ValueError(f"missing broker original {name} for {attempt}")
    raw = store.verify(root / "objects", row["sha256"], row["size"]).read_bytes()
    return raw.decode("utf-8-sig"), {"sha256": row["sha256"], "bytes": row["size"]}


def linked_fills(log, export):
    orders, callbacks = {}, []
    for line in log.splitlines():
        if "PH06_ORDER|" in line:
            order, asset, stamp, side, *_ = line.split("PH06_ORDER|", 1)[1].split("|")
        elif "|ORDER|" in line and "PH06TIME|" in line:
            _, created, stamp, order, asset, side, *_ = line.split("|ORDER|", 1)[1].split("|")
            if stamp[:10] != created[:10]:
                raise ValueError("order timestamps disagree on session")
        elif "PH06_TRADE|" in line:
            callbacks.append(line.split("PH06_TRADE|", 1)[1].split("|"))
            continue
        elif "|TRADE|" in line and "PH06TIME|" in line:
            _, stamp, order, fill, asset, qty, price, cost = line.split("|TRADE|", 1)[1].split("|")
            callbacks.append([order, fill, stamp, asset, qty, price, cost])
            continue
        else:
            continue
        item = (asset, stamp[:10], side.removeprefix("SIDE."))
        if orders.setdefault(order, item) != item:
            raise ValueError("order callbacks disagree")
    rows = list(csv.DictReader(io.StringIO(export)))
    matches = []
    fill_ids = set()
    for order, fill_id, stamp, asset, quantity, price, cost in callbacks:
        if fill_id in fill_ids:
            raise ValueError("duplicate callback fill ID")
        fill_ids.add(fill_id)
        expected_asset, order_day, side = orders[order]
        if expected_asset != asset:
            raise ValueError("order and fill callback symbols disagree")
        compatible = [
            row for row in rows
            if (row["交易时间"], row["合约/证券代码"], row["买卖方向"], row["成交数量"])
            == (stamp, asset, side, quantity)
        ]
        if len(compatible) != 1:
            raise ValueError("callback fill has no unique corresponding export")
        row = compatible[0]
        rows.remove(row)
        matches.append({
            "security_id": asset, "order_day": order_day, "side": side,
            "callback_price": price, "export_price": row["成交价格"],
        })
    if rows or len(matches) != 2:
        raise ValueError("fixed native runs must each contain two matched fills")
    return matches


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=ROOT / ".local/phase06_real/ledger")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.state.resolve()
    with sqlite3.connect((root / "ledger.sqlite3").as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        ledger.verify_chain(db)
        checkpoint = db.execute(
            "SELECT seq,sha256 FROM events WHERE entity=? AND action='STATE_TRANSITION' "
            "AND json_extract(payload,'$.previous')='STARTED' ORDER BY seq LIMIT 1",
            (REFERENCE_ATTEMPT,),
        ).fetchone()
        if checkpoint is None:
            raise ValueError("reference execution has no custody checkpoint")
        entry, entry_ref = original(db, root, REFERENCE_ATTEMPT, "execute.txt")
        receipt, receipt_ref = original(db, root, REFERENCE_ATTEMPT, "capture.json")
        capture = json.loads(receipt)
        if capture["observed_execution"] != "COMPLETED":
            raise ValueError("official reference query did not complete")
        manifest = json.loads(db.execute(
            "SELECT payload FROM events WHERE action='SUPERMIND_DEVELOPMENT_MANIFEST' AND entity=?",
            (REFERENCE_ATTEMPT,),
        ).fetchone()[0])
        if (
            capture["manifest_sha256"] != digest(manifest)
            or manifest["objects"]["code"]["sha256"] != file_digest(SOURCE_ROOT.with_suffix(".py"))
            or manifest["objects"]["config"]["sha256"] != file_digest(SOURCE_ROOT.with_suffix(".config.json"))
        ):
            raise ValueError("reference execution does not match recorded inputs")
        payload = re.search(r"^PH06_REFERENCE (\{.+\})$", entry, re.M)
        if payload is None:
            raise ValueError("reference data payload was not retained")
        data = json.loads(payload[1])
        ordered = [dict(row, security_id=data["symbol"]) for row in data["rows"]]
        runs = []
        for attempt, provider in NATIVE_ATTEMPTS.items():
            raw, raw_ref = original(db, root, attempt, "日志.log")
            export, export_ref = original(db, root, attempt, "交易记录.csv")
            report, report_ref = original(db, root, attempt, "回测报告.md")
            if provider not in report:
                raise ValueError("native report ID mismatch")
            fills = linked_fills(raw, export)
            runs.append({
                "attempt": attempt, "native_backtest_id": provider,
                "artifacts": {"trade_callback_log": raw_ref, "trade_export": export_ref, "report": report_ref},
                "price_comparison": compare_fill_price_references(fills, ordered, proportional_slippage="0.002"),
            })
        output = {
            "scope": "Phase 06 development technical evidence only",
            "preregistered_commit": "f250aeec77bd58e19b128030f96e0174d4713765",
            "ledger_head": dict(checkpoint),
            "reference_source": {
                "attempt": REFERENCE_ATTEMPT, "provider": data["source"], "security": data["symbol"],
                "dates": [r["day"] for r in ordered], "completed": True,
                "source_sha256": manifest["objects"]["code"]["sha256"],
                "config_sha256": manifest["objects"]["config"]["sha256"],
                "execution": entry_ref, "receipt": receipt_ref,
            },
            "assessment": "Same-vendor price and export cross-check; no claim about actual engine bar schedule.",
            "runs": runs,
        }
        with args.output.open("x", encoding="utf-8") as destination:
            json.dump(output, destination, ensure_ascii=False, indent=2, allow_nan=False)
            destination.write("\n")


if __name__ == "__main__":
    main()
