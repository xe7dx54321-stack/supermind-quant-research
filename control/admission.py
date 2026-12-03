"""Fail-closed candidate admission. Call only with a snapshot reconstructed by the broker."""

from pathlib import Path
import json

from control.canonical import ControlError, digest, file_digest

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_RELEASED = False  # Phase 06 separately authorizes activation.
NUMERIC_ONLY = frozenset({"hac", "ic_hac", "bootstrap"})
POLICY = "1.0"
REQUIRED = {
    ("A0", "CORRECTNESS"),
    ("A1", "CORRECTNESS"),
    ("A2", "CORRECTNESS"),
    ("A3", "VALIDITY"),
    ("A4", "VALIDITY"),
    ("A5", "VALIDITY"),
    ("A6", "CORRECTNESS"),
    ("A6", "VALIDITY"),
    ("A7", "VALIDITY"),
    ("A8", "SUITABILITY"),
}
DIMENSIONS = ("CORRECTNESS", "VALIDITY", "SUITABILITY")


def load_matrix():
    return json.loads(
        (ROOT / "config/method_capabilities_v1.json").read_text(encoding="utf-8")
    )


def implementation_identity(entry):
    """Identify calculation bytes, dependency versions and the parameter contract."""
    return "sha256:" + digest({
        key: entry.get(key)
        for key in (
            "method_id", "algorithm_version", "implementation_files",
            "dependencies", "parameter_configuration_version",
        )
    })


def verified_implementation(entry):
    files = entry.get("implementation_files")
    if not isinstance(files, dict) or not files or not entry.get("algorithm_version"):
        return False
    if entry.get("implementation_version") != implementation_identity(entry):
        return False
    try:
        return all(
            not Path(name).is_absolute()
            and (path := (ROOT / name).resolve()).is_relative_to(ROOT)
            and file_digest(path) == expected
            for name, expected in files.items()
        )
    except (OSError, ValueError, TypeError):
        return False


def method_confirmatory(receipt, matrix, namespace, policy_version=POLICY):
    """Bind an executed method and exact parameters to an independent approval."""
    method_id = receipt.get("method_id")
    if method_id in NUMERIC_ONLY:
        return False
    entry = matrix.get("methods", {}).get(method_id, {})
    bound = namespace != "test" or "implementation_files" in entry
    if (
        matrix.get("policy_version") != policy_version
        or entry.get("method_id") != method_id
        or entry.get("policy_version") != policy_version
        or not isinstance(receipt.get("parameters"), dict)
        or entry.get("numeric_validation") != "REFERENCE_VERIFIED"
        or entry.get("applicability_validation") != "VERIFIED"
        or "CONFIRMATORY" not in entry.get("uses", [])
        or receipt.get("implementation_version") != entry.get("implementation_version")
        or receipt.get("dependencies") != entry.get("dependencies")
        or receipt.get("data_type") not in entry.get("data_types", [])
        or receipt.get("provenance") != "BROKER_RUN"
        or receipt.get("execution_status") != "SUCCEEDED"
        or (bound and not verified_implementation(entry))
    ):
        return False
    for approval in entry.get("approvals", []):
        if (
            approval.get("namespace") == namespace
            and approval.get("policy_version") == policy_version
            and approval.get("config_sha256") == digest(receipt.get("parameters"))
            and (not bound or approval.get("implementation_version") == entry["implementation_version"])
            and approval.get("commander_approval_ref")
            and approval.get("independent_verification_ref")
            and approval.get("calibration_ref")
            and (
                policy_version == POLICY
                or (
                    receipt.get("approval_ref") == approval["commander_approval_ref"]
                    and receipt.get("calibration_ref") == approval["calibration_ref"]
                    and receipt.get("independent_verification_ref")
                    == approval["independent_verification_ref"]
                )
            )
        ):
            return True
    return False


def has_confirmatory_evidence(check, matrix, namespace):
    receipts = check.get("method_receipts", [])
    return bool(receipts) and all(
        method_confirmatory(r, matrix, namespace) for r in receipts
    )


def decide(snapshot, matrix):
    """Return the decision and failed gates without trusting report summary fields."""
    namespace = snapshot.get("namespace")
    if namespace not in {"test", "production"}:
        raise ControlError("explicit control namespace required")
    integrity = snapshot.get("integrity")
    checks = snapshot.get("checks", ())
    hard_failure = integrity == "MISMATCH" or any(
        c.get("dimension") == "CORRECTNESS"
        and (c.get("module"), "CORRECTNESS") in REQUIRED
        and c.get("finding") == "FAIL"
        and c.get("verified_evidence") is True
        and c.get("independent") is True
        and snapshot.get("independent_authorized") is True
        and (
            not c.get("requires_confirmation")
            or has_confirmatory_evidence(c, matrix, namespace)
        )
        for c in checks
    )
    if hard_failure:
        return {
            "status": "REJECTED",
            "dimensions": {
                key: "FAIL" if key == "CORRECTNESS" else "INCONCLUSIVE"
                for key in DIMENSIONS
            },
            "blocked": ["confirmed_correctness_failure"],
        }

    blocked = []
    prerequisites = {
        "frozen_integrity": integrity == "VERIFIED",
        "complete_history": snapshot.get("history_complete") is True,
        "independent_authorization": snapshot.get("independent_authorized") is True,
        "final_sample": snapshot.get("final_sample_verified") is True,
        "policy_version": snapshot.get("policy_version") == POLICY,
        "component_qualifications": snapshot.get("component_qualifications", True)
        is True,
    }
    blocked.extend(name for name, valid in prerequisites.items() if not valid)
    if snapshot.get("continuing_search_review_required"):
        blocked.append("continuing_search_requires_review")

    outcomes = {key: [] for key in DIMENSIONS}
    seen = set()
    for check in checks:
        module, dim = check.get("module"), check.get("dimension")
        key = (module, dim)
        if key in seen or key not in REQUIRED:
            blocked.append("unexpected_or_duplicate_check")
            continue
        seen.add(key)
        state = check.get("finding")
        if (
            not check.get("verified_evidence")
            or not check.get("independent")
            or not prerequisites["independent_authorization"]
        ):
            state = "INCONCLUSIVE"
        elif state == "NOT_APPLICABLE":
            if (
                module not in {"A3", "A7"}
                or check.get("applicability_proven") is not True
            ):
                state = "INCONCLUSIVE"
        elif state in {"PASS", "FAIL"} and check.get("requires_confirmation"):
            # Every receipt put forward as confirmatory must be allowed. Diagnostic attachments stay separate.
            if not has_confirmatory_evidence(check, matrix, namespace):
                state = "INCONCLUSIVE"
                blocked.append(f"unapproved_confirmation:{module}/{dim}")
        elif state not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            state = "INCONCLUSIVE"
        if state != "NOT_APPLICABLE":
            outcomes[dim].append(state)
    for module, dim in REQUIRED - seen:
        outcomes[dim].append("INCONCLUSIVE")
        blocked.append(f"missing_check:{module}/{dim}")
    # A report cannot avoid confirmation by marking A4 as nonstatistical.
    if not any(
        c.get("module") == "A4" and c.get("requires_confirmation") is True
        for c in checks
    ):
        outcomes["VALIDITY"].append("INCONCLUSIVE")
        blocked.append("missing_primary_confirmation")
    dimensions = {
        key: "FAIL"
        if "FAIL" in values
        else "PASS"
        if values and all(v == "PASS" for v in values)
        else "INCONCLUSIVE"
        for key, values in outcomes.items()
    }
    if snapshot.get("task_objectives_satisfied") is not True:
        if dimensions["SUITABILITY"] != "FAIL":
            dimensions["SUITABILITY"] = "INCONCLUSIVE"
        blocked.append("task_objectives")
    release = snapshot.get("release_authorized") is True and (
        namespace == "test" or PRODUCTION_RELEASED
    )
    if not release:
        blocked.append("formal_release_disabled")
    if "FAIL" in dimensions.values():
        disposition = "REJECTED"
    elif not blocked and set(dimensions.values()) == {"PASS"}:
        disposition = "TEST_APPROVED" if namespace == "test" else "ELIGIBLE"
    else:
        disposition = "PENDING_EVIDENCE"
    return {
        "status": disposition,
        "dimensions": dimensions,
        "blocked": sorted(set(blocked)),
    }
