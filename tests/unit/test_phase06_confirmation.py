import base64
import json

import pytest
from scipy import stats

from control.canonical import ControlError
from tests.fixtures.phase06.confirmation import lock_and_run, prepare_study
from tests.fixtures.phase06.demo import AUDIT, COMMANDER, RESEARCH, TASK


@pytest.mark.parametrize(
    "members,mean,expected",
    [(1, 0.012, "PASS"), (3, 0.012, "PASS"), (3, 0, "INCONCLUSIVE")],
)
def test_phase06_actual_receipt_family_and_zero_alpha(
    tmp_path, members, mean, expected
):
    svc, plan, family, claims, sample_id, _ = prepare_study(
        tmp_path / "state", mean=mean, members=members
    )
    outcome = lock_and_run(svc, plan, family, claims)
    assert outcome["production_approval"] == "NONE"
    assert outcome["disposition"] == "PENDING_EVIDENCE"
    if expected == "PASS":
        assert set(outcome["test_endpoint_verdicts"].values()) == {"PASS"}
    else:
        assert "PASS" not in outcome["test_endpoint_verdicts"].values()
    with pytest.raises(ControlError, match="repeat"):
        svc.call(AUDIT, "execute_mean_confirmation", {"plan_id": plan["plan_id"]})
    with pytest.raises(ControlError):
        svc.call(RESEARCH, "access_sample", {"sample_id": sample_id})
    with pytest.raises(ControlError):
        svc.call(
            RESEARCH,
            "read_artifact",
            {"task_id": TASK, "artifact_id": outcome["artifact_id"]},
        )
    doc = svc.call(
        AUDIT, "read_artifact", {"task_id": TASK, "artifact_id": outcome["artifact_id"]}
    )
    raw = json.loads(base64.b64decode(doc["body_base64"]))
    assert len(raw["receipts"]) == members
    assert raw["sample_sha256"] == family["planned_looks"][0]["sample"]["sha256"]
    for key, values in raw["actual_marginals"].items():
        assert raw["receipts"][key]["measurements"]["pass_p"]["raw"] == pytest.approx(
            stats.t.sf(values["statistic"], 127)
        )
    assert bool(raw["holm"]) == (members > 1)


@pytest.mark.parametrize("tamper", ["sample_binding", "missing_member", "boundary"])
def test_phase06_incomplete_or_wrong_source_cannot_produce_receipts(tmp_path, tamper):
    svc, plan, family, claims, _, _ = prepare_study(
        tmp_path / "state", mean=0.012, members=3, tamper=tamper
    )
    with pytest.raises(ControlError, match="INCONCLUSIVE"):
        lock_and_run(svc, plan, family, claims)


def test_phase06_sample_exposure_disables_existing_technical_evidence(tmp_path):
    svc, plan, family, claims, sample_id, evidence = prepare_study(
        tmp_path / "state", mean=0.012, members=1
    )
    lock_and_run(svc, plan, family, claims)
    assert svc.call(AUDIT, "mean_confirmation_status", {"plan_id": plan["plan_id"]})[
        "evidence_current"
    ]
    svc.call(
        COMMANDER,
        "record_sample_exposure",
        {
            "sample_id": sample_id,
            "observed_at": "2002-01-01T00:00:00Z",
            "evidence_id": evidence,
            "why": "technical custody exception",
        },
    )
    result = svc.call(AUDIT, "mean_confirmation_status", {"plan_id": plan["plan_id"]})
    assert not result["evidence_current"]
    assert set(result["historical_test_verdicts"].values()) == {"PASS"}
