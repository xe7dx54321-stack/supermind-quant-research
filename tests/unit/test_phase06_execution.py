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


@pytest.mark.parametrize("risk", ["future-feature", "late-label", "holdout-alias"])
def test_phase06_dynamic_ingress_denies_pit_violations_and_sealed_bytes(tmp_path, risk):
    from control.canonical import canonical
    from tests.fixtures.phase06.demo import upload

    svc = create(tmp_path / "lab")
    row = {
        "date": "2000-01-01",
        "feature_available_on": "2000-01-01",
        "label_end": "2000-01-02",
        "security_id": "S00",
        "feature_a": 0,
        "feature_b": 1,
        "return_next": 0,
    }
    if risk == "future-feature":
        row["feature_available_on"] = "2000-01-02"
    if risk == "late-label":
        row["label_end"] = "2000-07-01"
    raw = canonical([row]).encode()
    artifact = upload(svc, COMMANDER, raw, "technical-scope-ingress", "CONTROL")
    if risk == "holdout-alias":
        held = upload(svc, COMMANDER, raw, "sealed-synthetic-bytes", "HOLDOUT")
        svc.call(
            COMMANDER,
            "register_sample",
            {
                "task_id": TASK,
                "sample_id": "sample-sealed-phase06",
                "dataset_identity": "synthetic-held-phase06",
                "version": "sim-holdout-v1",
                "kind": "FINAL_TEST",
                "start_date": "2001-01-01",
                "end_date": "2001-03-01",
                "artifact_id": held["artifact_id"],
            },
        )
    svc.call(
        COMMANDER,
        "register_sample",
        {
            "task_id": TASK,
            "sample_id": "sample-dynamic-check",
            "dataset_identity": "synthetic-technical-bound",
            "version": "sim-dev-v1",
            "kind": "DEVELOPMENT",
            "start_date": "2000-01-01",
            "end_date": "2000-06-30",
            "artifact_id": artifact["artifact_id"],
        },
    )
    obj, exp, _ = prepare(
        svc, "checked", "function evaluate(r){return {count:r.length};}"
    )
    with pytest.raises(ControlError, match="violate|sealed"):
        svc.call(
            RESEARCH,
            "register_batch",
            {
                "task_id": TASK,
                "records": [obj, exp],
                "reservation": {
                    "request_id": "request-ineligible",
                    "recipe": "LOCAL_DYNAMIC",
                    "scope": "synthetic",
                    "sample_id": "sample-dynamic-check",
                    "resources": {
                        "remote_runs": 0,
                        "backtests": 0,
                        "compute_seconds": 3,
                        "fees_minor": 0,
                        "data_units": 1,
                        "storage_bytes": 8192,
                    },
                },
            },
        )
    assert svc.call(RESEARCH, "status", {"task_id": TASK})["attempts"] == {}
