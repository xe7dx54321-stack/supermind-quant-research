"""Reproduce the original J04 defects against the pinned J03 checkout only.

Run with PYTHONPATH pointing at that checkout and its tests/unit directory.
"""

from pathlib import Path
from tempfile import TemporaryDirectory

from test_phase05_control import RESEARCH, Fixture, template


def reproduce(root):
    decisions = Fixture(root / "p")
    decision = template("research_decision")
    decision["budget"]["used"]["candidates"] = 0
    decision["budget"]["remaining"]["candidates"] = 999
    decisions.call(RESEARCH, "register", payload=decision)
    state = decisions.call(RESEARCH, "status", task_id=decisions.task_id)
    reserved = decisions.reserve()
    assert state["state"] == "ACTIVE" and state["budget"]["candidates"]["used"] == 1
    assert (
        state["budget"]["candidates"]["remaining"] == 7
        and reserved["state"] == "RESERVED"
    )
    print(
        "J04-001 REPRODUCED: fabricated 0/999 accepted; ledger 1/7, ACTIVE, new reserve succeeded"
    )

    trials = Fixture(root / "q")
    trials.complete()
    retry = {
        **trials.exp,
        "id": "exp-disguised",
        "parent_id": trials.exp["id"],
        "iteration_depth": 1,
        "attempt_type": "RETRY",
        "code_version": "changed-strategy-code",
    }
    trials.call(RESEARCH, "register", payload=retry)
    held = trials.reserve("request-disguised", [retry["id"]])
    status = trials.call(RESEARCH, "status", task_id=trials.task_id)
    assert held["state"] == "RESERVED" and status["budget"]["candidates"]["used"] == 1
    print(
        "J04-002 REPRODUCED: changed code after success registered as retry and reserved; candidate count 1"
    )

    results = Fixture(root / "r")
    run = results.call(RESEARCH, "dispatch", attempt_id=results.reserve()["attempt_id"])
    fake = template("experiment_result")
    fake.update(
        code_version=results.exp["code_version"],
        config_version=results.exp["config_version"],
        native_backtest_ids=[run["remote_id"]],
        remote_call_ids=["call-fictitious"],
        compute_seconds=0,
        cost=999,
        currency="USD",
    )
    accepted = results.call(RESEARCH, "register", payload=fake)
    assert accepted["status"] == "REGISTERED"
    print("J04-003 REPRODUCED: fake call, zero compute, cost 999 and USD registered")

    lineage = Fixture(root / "s")
    lineage.submit()
    from test_phase05_control import AUDIT

    package = lineage.call(
        AUDIT, "audit_package", candidate_id=lineage.frozen["candidate_id"]
    )
    assert "research_lineage" not in package
    assert set(package["history"]) == {lineage.exp["id"], lineage.result["id"]}
    print("J04-004 REPRODUCED: auditor history contains experiment/result only")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="sm-j04-baseline-") as directory:
        reproduce(Path(directory))
