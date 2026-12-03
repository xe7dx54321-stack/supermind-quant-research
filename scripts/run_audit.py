#!/usr/bin/env python3
"""Local CLI for frozen audit evidence and pre-registered tool jobs."""

import argparse
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from audit.runner import run, write_report
from scripts.validate_research_contract import read_record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path, help="JSON/YAML run request and evidence index.")
    parser.add_argument("--evidence-root", type=Path, default=ROOT)
    parser.add_argument("--tool-config", type=Path, default=ROOT / "config/audit_tools.yaml")
    parser.add_argument("--output", type=Path, required=True, help="Write to a new JSON report file.")
    args = parser.parse_args()
    try:
        request = read_record(args.request)
        contracts = ROOT / "schemas/tooling"
        schema = read_record(contracts / "audit_run_request.schema.json")
        if not Draft202012Validator(schema).is_valid(request):
            parser.error("input does not meet Audit Runner request V1.0")
        result = run(args.evidence_root, request, read_record(args.tool_config))
        schema = read_record(contracts / "audit_run.schema.json")
        if not Draft202012Validator(schema).is_valid(result):
            raise ValueError("runner output does not meet its contract")
        write_report(args.output, result)
    except (OSError, ValueError) as exc:
        print(f"could not read input or write output: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(f"{result['execution_status']} / {result['disposition']} / {args.output}")
    return 0 if result["execution_status"] == "COMPLETED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
