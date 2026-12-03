"""J05 negative cases and synthetic module handoffs."""

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import subprocess

import pandas as pd
import pytest

from audit import runner
from audit.adapters.evidence import EvidenceError
from audit.runner import reconcile_native
from control import admission, store
from control.canonical import ControlError, digest, file_digest
from tests.fixtures.joint05.native_cases import RUN_ID, native_case
from test_phase05_control import ADMIN, AUDIT, RESEARCH, Fixture, report_old_exposure


def test_t01_bound_native_order_and_fill():
    result = reconcile_native(native_case(), expected_run_id=RUN_ID)
    assert result["fills"] == 1 and result["fees_cny"] == 1
    assert result["transaction_reconciliation"] == "RECONCILED_OBSERVED"
    assert result["trade_only_quantity_change"] == {"000001.SZ": 100}
    with pytest.raises(EvidenceError, match="run ID"):
        reconcile_native(native_case(), expected_run_id="other")


def test_t02_split_fills_are_matched_independent_of_csv_row_order():
    case = native_case((25, 50, 25))
    case["trades"] = case["trades"].iloc[::-1]
    result = reconcile_native(case)
    assert result["fills"] == 3 and result["orders"] == 1
    assert result["fees_cny"] == 3


@pytest.mark.parametrize(
    "section,field,value,message",
    [
        ("export", "side", "SELL", "disagree on side"),
        ("trade", "security_id", "000002.SZ", "security mismatch"),
        ("export", "security_id", "000002.SZ", "disagree on security"),
        ("order", "filled", "95", "less than its order quantity"),
        ("trade", "quantity", "101", "exceeds"),
        ("trade", "order_id", "unmapped", "orphan"),
        ("trade", "execution_at", "2023-01-03 09:31:00", "precedes"),
        ("export", "price", 11.0, "cannot be matched"),
        ("export", "commission", 2.0, "less than recorded tax"),
        ("account", "cash_available", 9000.0, "market value and assets"),
        ("account", "portfolio_value", 8000.0, "snapshot and NAV equity"),
    ],
)
def test_t03_t04_t05_t07_t08_t11_invalid_evidence(section, field, value, message):
    case = native_case()
    frame = case["trades"] if section == "export" else case["callbacks"][section]
    frame.loc[frame.index[-1], field] = value
    with pytest.raises(EvidenceError, match=message):
        reconcile_native(case)


def test_t05_partial_cumulative_and_t06_missing_filled_order():
    with pytest.raises(EvidenceError, match="cumulative filled quantity"):
        reconcile_native(
            native_case((30,), final_status="PARTIALLY_FILLED", final_quantity=40)
        )
    case = native_case()
    for name in ("submit", "order"):
        frame = case["callbacks"][name]
        case["callbacks"][name] = pd.concat(
            [frame, frame.assign(order_id="order-missing")], ignore_index=True
        )
    with pytest.raises(EvidenceError, match="missing trade records"):
        reconcile_native(case)


def test_t08_duplicate_trade_id_and_t09_partial_cancellation():
    case = native_case((15, 25), final_status="CANCELLED")
    result = reconcile_native(case)
    assert result["order_status_counts"] == {"CANCELLED": 1}
    assert (
        result["fills"] == 2
        and result["transaction_reconciliation"] == "RECONCILED_OBSERVED"
    )
    case["callbacks"]["order"].loc[1, "event_at"] = "2023-01-04 09:30:59"
    with pytest.raises(EvidenceError, match="after native cancellation"):
        reconcile_native(case)
    case = native_case((30, 70))
    case["callbacks"]["trade"]["trade_id"] = "repeated"
    with pytest.raises(EvidenceError, match="duplicate native trade ID"):
        reconcile_native(case)


def test_t10_order_status_unknown_backwards_rejected_and_uncompleted():
    case = native_case((10,), final_status="VENDOR_EXTENSION")
    result = reconcile_native(case)
    assert result["transaction_reconciliation"] == "INCONCLUSIVE"
    assert result["unknown_order_statuses"] == ["VENDOR_EXTENSION"]
    pending = reconcile_native(native_case((10,), final_status="PARTIALLY_FILLED"))
    assert "uncompleted native orders" in pending["gaps"]
    case = native_case((40,), final_status="CANCELLED")
    case["callbacks"]["order"].loc[0, "filled"] = "50"
    with pytest.raises(EvidenceError, match="moves backwards"):
        reconcile_native(case)
    with pytest.raises(EvidenceError, match="rejected order has trades"):
        reconcile_native(native_case((40,), final_status="REJECTED"))


def test_t11_t12_cash_residual_and_missing_evidence_do_not_establish_pass():
    case = native_case()
    # Coherent assets and NAV with an unexplained nontrade cash adjustment.
    case["callbacks"]["account"].loc[1, ["cash_available", "portfolio_value"]] += 50
    case["series"].loc[2, ["equity", "nav"]] += [50, 0.005]
    result = reconcile_native(case)
    assert result["cash_flow_status"] == result["full_correctness"] == "INCONCLUSIVE"
    assert result["max_unexplained_cash_cny"] == pytest.approx(50)
    assert result["positions"].startswith("UNKNOWN")
    case["callbacks"]["account"] = case["callbacks"]["account"].drop(
        columns="portfolio_value"
    )
    with pytest.raises(EvidenceError, match="missing native account"):
        reconcile_native(case)


def test_u01_u03_u04_matrix_technical_scope_and_known_gap():
    matrix = admission.load_matrix()
    settings = {"methods": {"hac": "REFERENCE_VERIFIED", "pbo": "DIAGNOSTIC_VERIFIED"}}
    for entry in matrix["methods"].values():
        assert admission.verified_implementation(entry) == (
            entry["numeric_validation"] != "NOT_VERIFIED"
        )
        assert not entry["approvals"]
    assert runner.effective_tool_scope("hac", settings, matrix) == "NUMERIC_ONLY"
    assert runner.effective_tool_scope("pbo", settings, matrix) == "DIAGNOSTIC_VERIFIED"
    assert (
        runner.effective_tool_scope("not_registered", settings, matrix)
        == "NOT_VERIFIED"
    )


def test_u02_critical_byte_drift_and_old_approval_are_both_blocked(
    tmp_path, monkeypatch
):
    entry = deepcopy(admission.load_matrix()["methods"]["holm"])
    monkeypatch.setattr(admission, "ROOT", tmp_path)
    source = tmp_path / "algorithm.py"
    source.write_text("value = 1\n")
    entry.update(
        implementation_files={source.name: file_digest(source)},
        uses=["CONFIRMATORY"],
        applicability_validation="VERIFIED",
    )
    first = admission.implementation_identity(entry)
    entry["implementation_version"] = first
    parameters = {"fixture": True}
    approval = dict(
        namespace="test",
        policy_version="1.0",
        config_sha256=digest(parameters),
        commander_approval_ref="fixture",
        independent_verification_ref="fixture",
        calibration_ref="fixture",
        implementation_version=first,
    )
    entry["approvals"] = [approval]
    receipt = dict(
        method_id="holm",
        implementation_version=first,
        dependencies=entry["dependencies"],
        parameters=parameters,
        data_type=entry["data_types"][0],
        provenance="BROKER_RUN",
        execution_status="SUCCEEDED",
    )
    matrix = dict(policy_version="1.0", methods={"holm": entry})
    assert admission.method_confirmatory(receipt, matrix, "test")
    source.write_text("value = 2\n")
    assert not admission.verified_implementation(entry)
    assert not admission.method_confirmatory(receipt, matrix, "test")
    entry["implementation_files"][source.name] = file_digest(source)
    entry["implementation_version"] = admission.implementation_identity(entry)
    assert admission.verified_implementation(entry)
    assert not admission.method_confirmatory(
        dict(receipt, implementation_version=entry["implementation_version"]),
        matrix,
        "test",
    )


def test_u05_historical_matrix_entries_resolve_frozen_inputs():
    root = Path(__file__).resolve().parents[2]
    for method in ("native_nav", "psr_dsr", "walk_forward"):
        for record in admission.load_matrix()["methods"][method][
            "historical_implementations"
        ]:
            raw = subprocess.check_output(
                [
                    "git",
                    "show",
                    f"{record['reference_commit']}:{record['tool_config_path']}",
                ],
                cwd=root,
            )
            assert b"tool_config_version" in raw
            assert sha256(raw).hexdigest() == record["tool_config_sha256"]
            assert not record["approvals"]


def test_v01_tampered_frozen_bytes_still_reject(tmp_path):
    env = Fixture(tmp_path / "state")
    plan = env.findings()
    target = store.path_for(env.service.objects, env.code["sha256"])
    target.chmod(0o600)
    target.write_bytes(b"synthetic tampering")
    result = env.call(ADMIN, "admit", plan_id=plan)
    assert (result["status"], result["freeze_integrity"]) == ("REJECTED", "MISMATCH")


def test_v02_independent_task_does_not_invalidate_original_candidate(tmp_path):
    env = Fixture(tmp_path / "state")
    plan = env.findings()
    other = Fixture(tmp_path / "state", service=env.service, suffix="independent")
    result = env.call(ADMIN, "admit", plan_id=plan)
    assert result["status"] == "TEST_APPROVED"
    assert result["freeze_integrity"] == "VERIFIED"
    assert (
        other.exp["id"]
        not in result["research_history"]["later_same_task_experiment_ids"]
    )


def test_v03_v05_later_related_search_separate_from_frozen_history(tmp_path):
    env = Fixture(tmp_path / "state")
    plan = env.findings()
    changed = {**env.strategy, "id": "str-revised", "code_version": "new-version"}
    env.call(RESEARCH, "register", payload=changed)
    trial = {
        **env.exp,
        "id": "exp-related",
        "subject_id": changed["id"],
        "code_version": changed["code_version"],
        "parent_id": env.exp["id"],
        "iteration_depth": 1,
    }
    env.call(RESEARCH, "register", payload=trial)
    package = env.call(AUDIT, "audit_package", candidate_id=env.frozen["candidate_id"])[
        "research_lineage"
    ]
    assert package["later_same_task_experiment_ids"] == [trial["id"]]
    assert (
        package["current_task"]["search_coverage"]["recorded_history"] == "INCOMPLETE"
    )
    result = env.call(ADMIN, "admit", plan_id=plan)
    assert result["freeze_integrity"] == "VERIFIED"
    assert result["research_history"]["frozen_records_complete"]
    assert result["research_history"]["cross_task_search"] == "INCONCLUSIVE"
    assert (
        result["status"] == "PENDING_EVIDENCE"
        and "continuing_search_requires_review" in result["blocked"]
    )
    with pytest.raises(ControlError, match="versions differ"):
        env.call(
            RESEARCH,
            "freeze",
            payload={**env.document, "code_version": "changed"},
            files=env.files,
        )


def test_v06_holdout_exposure_still_blocks_even_with_independent_task(tmp_path):
    env = Fixture(tmp_path / "state")
    plan = env.findings()
    Fixture(tmp_path / "state", service=env.service, suffix="independent")
    report_old_exposure(env)
    result = env.call(ADMIN, "admit", plan_id=plan)
    assert (
        result["status"] == "PENDING_EVIDENCE" and "final_sample" in result["blocked"]
    )
