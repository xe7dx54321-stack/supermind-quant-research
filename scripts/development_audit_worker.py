#!/usr/bin/env python3
"""Run only the broker's fixed development audit under the provisioned AUDIT identity."""

import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from control.canonical import ControlError
from control.socket_server import request


def drain(socket):
    candidates = request(socket, "pending_development_audits", {})["candidate_ids"]
    results = {}
    for candidate_id in candidates:
        arguments = {"candidate_id": candidate_id}
        try:
            request(socket, "lock_development_audit", arguments)
            result = request(socket, "finish_development_audit", arguments)
        except (ControlError, OSError) as exc:
            results[candidate_id] = {"state": "RETRY_PENDING", "reason": str(exc)}
            continue
        results[candidate_id] = {"state": "AUDIT_CLOSED", "disposition": result["report"]["disposition"]}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path)
    parser.add_argument("--once", action="store_true", help="Process queued work once and exit.")
    args = parser.parse_args()
    previous = None
    while True:
        try:
            results = drain(args.socket)
        except ControlError as exc:
            parser.exit(1, f"{exc}\n")
        except OSError as exc:
            if args.once:
                parser.exit(1, f"{exc}\n")
            results = {"broker": {"state": "UNAVAILABLE", "reason": str(exc)}}
        if results != previous:
            print(json.dumps(results, ensure_ascii=False), flush=True)
            previous = results
        if args.once:
            return int(any(item["state"] != "AUDIT_CLOSED" for item in results.values()))
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
