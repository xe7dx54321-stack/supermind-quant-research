from copy import deepcopy

import pytest
import yaml

from control.admission import REQUIRED, ROOT, decide, load_matrix
from control.canonical import digest


def fixture(namespace="test"):
    parameters = {"alpha": 0.05, "direction": "greater"}
    method = {
        "method_id": "synthetic_method",
        "policy_version": "1.0",
        "numeric_validation": "REFERENCE_VERIFIED",
        "applicability_validation": "VERIFIED",
        "uses": ["CONFIRMATORY"],
        "implementation_version": "synthetic",
        "dependencies": {},
        "data_types": ["synthetic_series"],
        "approvals": [
            {
                "namespace": namespace,
                "policy_version": "1.0",
                "config_sha256": digest(parameters),
                "commander_approval_ref": "test-approval",
                "independent_verification_ref": "test-verify",
                "calibration_ref": "test-calibration",
            }
        ],
    }
    matrix = load_matrix()
    matrix["methods"]["synthetic_method"] = method
    receipt = dict(
        method_id="synthetic_method",
        implementation_version="synthetic",
        dependencies={},
        data_type="synthetic_series",
        parameters=parameters,
        provenance="BROKER_RUN",
        execution_status="SUCCEEDED",
    )
    checks = [
        dict(
            module=module,
            dimension=dimension,
            finding="PASS",
            verified_evidence=True,
            independent=True,
            requires_confirmation=module == "A4",
            method_receipts=[deepcopy(receipt)] if module == "A4" else [],
        )
        for module, dimension in sorted(REQUIRED)
    ]
    snapshot = dict(
        namespace=namespace,
        integrity="VERIFIED",
        history_complete=True,
        independent_authorized=True,
        final_sample_verified=True,
        policy_version="1.0",
        task_objectives_satisfied=True,
        release_authorized=True,
        checks=checks,
    )
    return snapshot, matrix, receipt


def test_admission_positive_is_test_only():
    state, matrix, _ = fixture()
    assert decide(state, matrix)["status"] == "TEST_APPROVED"
    state, matrix, _ = fixture("production")
    assert decide(state, matrix)["status"] == "PENDING_EVIDENCE"
    assert "formal_release_disabled" in decide(state, matrix)["blocked"]


@pytest.mark.parametrize(
    "ids",
    [
        ["hac"],
        ["ic_hac", "bootstrap"],
        ["hac", "hac", "synthetic_method"],
        ["unlisted"],
    ],
)
def test_numeric_only_cannot_be_combined_or_voted(ids):
    state, matrix, receipt = fixture()
    a4 = next(check for check in state["checks"] if check["module"] == "A4")
    a4["method_receipts"] = [dict(receipt, method_id=method) for method in ids]
    for method in ids:
        if method != "synthetic_method":
            matrix["methods"][method] = deepcopy(matrix["methods"]["synthetic_method"])
    assert decide(state, matrix)["status"] == "PENDING_EVIDENCE"
    assert decide(state, matrix)["dimensions"]["VALIDITY"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("parameters", {"alpha": 0.10}),
        ("provenance", "EXTERNAL_PASS"),
        ("implementation_version", "other"),
        ("dependencies", {"unexpected": "0.1"}),
        ("data_type", "foreign"),
        ("execution_status", "ERROR"),
    ],
)
def test_candidate_threshold_uses_exact_locked_scope(field, value):
    state, matrix, _ = fixture()
    next(c for c in state["checks"] if c["module"] == "A4")["method_receipts"][0][
        field
    ] = value
    assert decide(state, matrix)["status"] == "PENDING_EVIDENCE"


def test_external_pass_does_not_supply_evidence_or_identity():
    state, matrix, _ = fixture()
    state["dimensions"] = {
        key: "PASS" for key in ("CORRECTNESS", "VALIDITY", "SUITABILITY")
    }
    state["checks"] = []
    assert decide(state, matrix)["status"] == "PENDING_EVIDENCE"
    state, matrix, _ = fixture()
    state["independent_authorized"] = False
    assert decide(state, matrix)["status"] == "PENDING_EVIDENCE"


def test_integrity_failure_is_rejected_even_when_release_closed():
    state, matrix, _ = fixture("production")
    state["integrity"] = "MISMATCH"
    assert decide(state, matrix)["status"] == "REJECTED"


def test_unapproved_statistics_do_not_establish_a_confirmatory_failure():
    state, matrix, _ = fixture()
    a4 = next(check for check in state["checks"] if check["module"] == "A4")
    a4.update(finding="FAIL", method_receipts=[])
    outcome = decide(state, matrix)
    assert outcome["status"] == "PENDING_EVIDENCE"
    assert outcome["dimensions"]["VALIDITY"] == "INCONCLUSIVE"


def test_capability_matrix_preserves_phase04_verification_states():
    baseline = yaml.safe_load((ROOT / "config/audit_tools.yaml").read_text())["methods"]
    matrix = load_matrix()["methods"]
    assert baseline == {
        name: entry["numeric_validation"] for name, entry in matrix.items()
    }
    assert all(
        "CONFIRMATORY" not in entry["uses"] and not entry["approvals"]
        for entry in matrix.values()
    )


def test_revoked_component_cannot_support_portfolio_even_with_passing_audit():
    snapshot, matrix, _ = fixture()
    snapshot["component_qualifications"] = False
    outcome = decide(snapshot, matrix)
    assert outcome["status"] == "PENDING_EVIDENCE"
    assert "component_qualifications" in outcome["blocked"]
