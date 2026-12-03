#!/usr/bin/env python3
"""Validate a V1.1 contract or its complete plan bundle without evaluating evidence."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from audit.contracts_v11 import check_plan, check_record
from control.canonical import ControlError, digest
from control.contracts import checked
from scripts.validate_research_contract import read_record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument(
        "--task",
        type=Path,
        help="Check the objective docket against the original research task.",
    )
    parser.add_argument(
        "--bundle",
        action="store_true",
        help="Validate a complete plan, family, claims and objective docket.",
    )
    args = parser.parse_args()
    try:
        records = [read_record(file) for file in args.paths]
        for record in records:
            check_record(record)
        if args.task:
            task = read_record(args.task)
            checked(task, "research_task")
            dockets = [r for r in records if r["kind"] == "research_objectives_v11"]
            if (
                len(dockets) != 1
                or dockets[0]["task_id"] != task["id"]
                or dockets[0]["task_sha256"] != digest(task)
            ):
                raise ControlError(
                    "objective docket does not match the original research task"
                )
        if args.bundle:
            keyed = {}
            claims = []
            for record in records:
                kind = record["kind"]
                if kind == "statistical_claim_v11":
                    claims.append(record)
                elif kind not in keyed:
                    keyed[kind] = record
                else:
                    raise ControlError("duplicate bundle record")
            if set(keyed) != {
                "audit_plan_extension_v11",
                "confirmation_family_v11",
                "research_objectives_v11",
            }:
                raise ControlError("bundle needs one plan, family and objective docket")
            check_plan(
                keyed["audit_plan_extension_v11"],
                keyed["confirmation_family_v11"],
                claims,
                keyed["research_objectives_v11"],
            )
    except (OSError, ValueError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"PASS: {len(records)} V1.1 record(s); no admission evaluated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
