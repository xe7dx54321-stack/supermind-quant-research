import pytest

from control import ledger
from control.canonical import ControlError
from tests.fixtures.phase06.demo import (
    AUDIT,
    COMMANDER,
    RESEARCH,
    SAMPLE,
    TASK,
    create,
    evaluation_output,
    handoff,
    prepare,
    reserve,
)


def note(svc, name, result="SUPPORTED"):
    return svc.call(
        RESEARCH,
        "record_experiment_outcome",
        {
            "task_id": TASK,
            "experiment_id": f"exp-{name}",
            "feedback": "Synthetic study review",
            "conclusion": result,
        },
    )


def test_phase06_dynamic_batch_and_freeze(tmp_path):
    svc = create(tmp_path / "lab")
    good = prepare(
        svc,
        "valid",
        "function evaluate(r,c){return {n:r.length, available:typeof fetch};}",
    )
    bad = prepare(svc, "failed", "function evaluate(){throw Error('unavailable');}")
    attempt = reserve(svc, "paired", [good, bad])
    run = svc.call(RESEARCH, "dispatch", {"attempt_id": attempt})
    assert run["evaluations"] == {"exp-failed": "FAILED", "exp-valid": "SUCCEEDED"}
    assert run["remote_id"] is None
    assert evaluation_output(svc, run, "exp-valid")["output"] == {
        "n": 360,
        "available": "undefined",
    }
    note(svc, "valid")
    note(svc, "failed", "INCONCLUSIVE")
    refs = handoff(svc, "valid")
    package = svc.call(
        AUDIT, "audit_package", {"candidate_id": refs["freeze"]["candidate_id"]}
    )
    assert package["candidate"]["evidence_scope"] == "LOCAL_TECHNICAL"
    assert package["research_lineage"]["freeze_integrity"] == "VERIFIED"
    assert package["history"]["exp-valid"]["id"] == "exp-valid"
    with ledger.transaction(svc.db, write=False) as db:
        assert (
            svc.experiment_execution_facts(db, "exp-valid")["execution_status"]
            == "SUCCEEDED"
        )
        assert (
            svc.experiment_execution_facts(db, "exp-failed")["execution_status"]
            == "FAILED"
        )
    budget = svc.call(RESEARCH, "status", {"task_id": TASK})["budget"]
    assert budget["remote_runs"]["used"] == 0 and budget["data_units"]["used"] == 720


def test_phase06_plan_claim_rechecks_authorization(tmp_path):
    svc = create(tmp_path / "lab")
    evaluation = prepare(svc, "authorized", "function evaluate(){return {};}")
    attempt = reserve(svc, "authorized", [evaluation])
    with ledger.transaction(svc.db, write=False) as db:
        (auth,) = db.execute(
            "SELECT id FROM authorizations WHERE action='EXECUTE_DYNAMIC_TEST'"
        ).fetchone()
    svc.call(
        COMMANDER, "revoke", {"authorization_id": auth, "why": "task scope withdrawn"}
    )
    with pytest.raises(ControlError, match="authorization"):
        svc.call(RESEARCH, "dispatch", {"attempt_id": attempt})
    assert (
        svc.call(RESEARCH, "status", {"task_id": TASK})["attempts"][attempt]
        == "RESERVED"
    )


def test_phase06_wrong_window_rolls_back_batch(tmp_path):
    svc = create(tmp_path / "lab")
    obj, trial, refs = prepare(svc, "mismatch", "function evaluate(){return {};}")
    trial["sample"]["window"]["end"] = "2000-04-01"
    with pytest.raises(ControlError, match="exact V1.1 authorized sample"):
        reserve(svc, "mismatch", [(obj, trial, refs)])
    assert not svc.call(RESEARCH, "status", {"task_id": TASK})["attempts"]


def test_phase06_local_provider_uncertainty_keeps_resources(tmp_path, monkeypatch):
    from control import dynamic

    svc = create(tmp_path / "lab")
    item = prepare(svc, "timeout", "function evaluate(){return {};}")
    attempt = reserve(svc, "timeout", [item])
    monkeypatch.setattr(
        dynamic,
        "execute",
        lambda _job, _manifest, reserved: ("UNKNOWN", {}, reserved, {}),
    )
    assert svc.call(RESEARCH, "dispatch", {"attempt_id": attempt})["state"] == "UNKNOWN"
    assert svc.call(RESEARCH, "dispatch", {"attempt_id": attempt})["duplicate"]
    state = svc.call(RESEARCH, "status", {"task_id": TASK})
    assert state["budget"]["data_units"]["reserved"] == 360
    with pytest.raises(ControlError, match="settled"):
        note(svc, "timeout", "INCONCLUSIVE")


def test_phase06_dynamic_has_no_host_privileges_or_forged_execution(tmp_path):
    svc = create(tmp_path / "lab")
    item = prepare(
        svc,
        "capabilities",
        """
        function evaluate(rows) {
            return {network:typeof fetch, process:typeof process,
                    require:typeof require, scope:rows[0].security_id, remote_id:'forged'};
        }""",
    )
    attempt = reserve(svc, "capabilities", [item])
    with pytest.raises(ControlError, match="worker"):
        svc.call(RESEARCH, "dispatch", {"attempt_id": attempt, "scenario": "SUCCEEDED"})
    run = svc.call(RESEARCH, "dispatch", {"attempt_id": attempt})
    output = evaluation_output(svc, run, item[1]["id"])["output"]
    assert {output[key] for key in ("network", "process", "require")} == {"undefined"}
    assert output["remote_id"] == "forged" and run["remote_id"] is None
    assert (
        svc.call(RESEARCH, "access_sample", {"sample_id": SAMPLE})["sample_id"]
        == SAMPLE
    )
