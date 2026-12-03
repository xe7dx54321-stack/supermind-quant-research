#!/usr/bin/env python3
"""Reproduce two test-only research, freeze and independent-statistic handoffs."""

import argparse
import base64
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from control.canonical import ControlError
from tests.fixtures.phase06.confirmation import lock_and_run, prepare_study
from tests.fixtures.phase06.demo import AUDIT, RESEARCH, TASK


def run_case(root, mean):
    service, plan, family, claims, sample_id, _ = prepare_study(
        root, mean=mean, members=3
    )
    issued = lock_and_run(service, plan, family, claims)
    raw = service.call(
        AUDIT, "read_artifact", {"task_id": TASK, "artifact_id": issued["artifact_id"]}
    )
    proof = json.loads(base64.b64decode(raw["body_base64"]))
    refusals = {}
    for caller, operation, arguments in (
        (AUDIT, "execute_mean_confirmation", {"plan_id": plan["plan_id"]}),
        (RESEARCH, "access_sample", {"sample_id": sample_id}),
        (
            RESEARCH,
            "read_artifact",
            {"task_id": TASK, "artifact_id": issued["artifact_id"]},
        ),
    ):
        try:
            service.call(caller, operation, arguments)
        except ControlError as exc:
            refusals[operation] = str(exc)
        else:
            raise AssertionError(f"{operation} unexpectedly succeeded")
    return {
        "generator_mean": mean,
        "issued": issued,
        "status": service.call(
            AUDIT, "mean_confirmation_status", {"plan_id": plan["plan_id"]}
        ),
        "research": service.call(
            RESEARCH,
            "close_research",
            {"task_id": TASK, "why": "technical evaluation complete"},
        ),
        "receipts": proof["receipts"],
        "holm": proof["holm"],
        "objectives": proof["objectives"],
        "research_history": proof["research_history"],
        "refusals": refusals,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="phase06-technical-") as directory:
        root = Path(directory)
        results = {
            name: run_case(root / name, mean)
            for name, mean in (("zero", 0), ("effect", 0.012))
        }
    assert "PASS" not in results["zero"]["issued"]["test_endpoint_verdicts"].values()
    assert set(results["effect"]["issued"]["test_endpoint_verdicts"].values()) == {
        "PASS"
    }
    assert all(
        r["issued"]["disposition"] == "PENDING_EVIDENCE" for r in results.values()
    )
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(
            {"scope": "LOCAL_SYNTHETIC_TECHNICAL_ONLY", "cases": results},
            stream,
            indent=2,
            ensure_ascii=False,
        )
        stream.write("\n")


if __name__ == "__main__":
    main()
