"""V1.1 sidecar contracts. Legacy research and audit records retain their schemas."""

from decimal import Decimal
from functools import lru_cache
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from control.admission import REQUIRED
from control.canonical import ControlError, canonical, digest

SCHEMA = Path(__file__).resolve().parents[1] / "schemas/audit_v11/contracts.schema.json"
DEFAULT_FWER = Decimal("0.05")
DIRECTIONS = {
    "SUPERIORITY": "GREATER",
    "NON_INFERIORITY": "GREATER",
    "UPPER_BOUND": "LESS",
    "EQUIVALENCE": "TWO_SIDED",
}
FACTS = {
    "FROZEN_INTEGRITY": ("A0", "CORRECTNESS"),
    "DATA_TIMING": ("A1", "CORRECTNESS"),
    "IMPLEMENTATION": ("A2", "CORRECTNESS"),
    "FACTOR_SCOPE": ("A3", "VALIDITY"),
    "ELIGIBILITY_VERIFICATION": ("A3", "VALIDITY"),
    "SEARCH_HISTORY": ("A5", "VALIDITY"),
    "SAMPLE_ISOLATION": ("A6", "CORRECTNESS"),
    "ROBUSTNESS_RECORDS": ("A6", "VALIDITY"),
    "PORTFOLIO_SCOPE": ("A7", "VALIDITY"),
    "PORTFOLIO_RECONCILIATION": ("A7", "VALIDITY"),
    "OBJECTIVE_ASSESSMENT": ("A8", "SUITABILITY"),
}
STATISTICS = {
    "FACTOR_EFFECT": ("A3", "VALIDITY"),
    "STRATEGY_EFFECT": ("A4", "VALIDITY"),
    "SELECTION_EFFECT": ("A5", "VALIDITY"),
    "HOLDOUT_EFFECT": ("A6", "VALIDITY"),
    "PORTFOLIO_EFFECT": ("A7", "VALIDITY"),
    "OBJECTIVE_EFFECT": ("A8", "SUITABILITY"),
}
NA_ONLY = {"FACTOR_SCOPE", "PORTFOLIO_SCOPE"}
RECORD_DEFS = {
    "confirmation_campaign_v11": "campaign",
    "confirmation_family_v11": "family",
    "statistical_claim_v11": "claim",
    "research_objectives_v11": "task_objectives",
    "audit_plan_extension_v11": "plan",
    "confirmation_receipt_v11": "receipt",
}


def decimal(value):
    return Decimal(str(value))


@lru_cache
def validators():
    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    return {
        kind: Draft202012Validator(
            {"$defs": schema["$defs"], "$ref": f"#/$defs/{name}"},
            format_checker=FormatChecker(),
        )
        for kind, name in RECORD_DEFS.items()
    }


def check_record(record, *kinds):
    if not isinstance(record, dict):
        raise ControlError("unexpected V1.1 record kind")
    kind = record.get("kind")
    if (
        not isinstance(kind, str)
        or kind not in RECORD_DEFS
        or (kinds and kind not in kinds)
    ):
        raise ControlError("unexpected V1.1 record kind")
    canonical(record)  # Reject non-finite numbers from non-JSON callers.
    error = next(validators()[kind].iter_errors(record), None)
    if error:
        location = ".".join(map(str, error.absolute_path)) or "<root>"
        raise ControlError(f"V1.1 schema rejected {location}: {error.validator}")
    if (
        kind == "confirmation_campaign_v11"
        and not 0 < decimal(record["campaign_error_cap"]) <= DEFAULT_FWER
    ):
        raise ControlError(
            "campaign cap must be positive and within approved FWER 0.05"
        )
    if kind == "confirmation_family_v11":
        check_family(record)
    if kind == "statistical_claim_v11":
        check_claim(record)
    if kind == "research_objectives_v11":
        check_objectives(record)


def check_family(family):
    allocation = family["alpha_allocation"]
    allocated = sum(map(decimal, allocation.values()))
    if not 0 < decimal(family["family_error_rate"]) <= DEFAULT_FWER or not (
        0 < decimal(allocation["pass_alpha"])
        and allocated <= decimal(family["family_error_rate"])
    ):
        raise ControlError(
            "family PASS and FAIL allocations must fit the family error cap"
        )
    members = family["family_members"]
    if len({m["claim_id"] for m in members}) != len(members) or len(
        {
            (m["candidate"]["candidate_id"], m["hypothesis_id"], m["endpoint_id"])
            for m in members
        }
    ) != len(members):
        raise ControlError(
            "family members must identify distinct claims and hypotheses/endpoints"
        )
    if (family["multiplicity_method"] == "SINGLE") != (len(members) == 1):
        raise ControlError(
            "SINGLE requires exactly one hypothesis; multi-member family needs HOLM"
        )
    window = family["planned_looks"][0]["sample"]["window"]
    if window["start"] > window["end"]:
        raise ControlError("final sample dates are reversed")


def inside(value, boundary):
    lower, upper = boundary["lower"], boundary["upper"]
    return (lower is None or lower < value) and (upper is None or value < upper)


def check_claim(claim):
    kind = claim["claim_type"]
    fields = (
        "confirmation_family_id",
        "benchmark",
        "effect_boundary",
        "design_alternative",
        "alpha",
        "target_power",
        "sample_requirement",
    )
    if kind == "DESCRIPTIVE":
        if (
            any(claim[field] is not None for field in fields if field != "benchmark")
            or claim["hypothesis_direction"] != "NONE"
            or claim["pass_rule"] != "NONE"
            or claim["failure_rule"] != "NONE"
            or claim["interval_rule"] != "SUMMARY_ONLY"
        ):
            raise ControlError("descriptive claims cannot carry confirmatory rules")
        return
    if (
        any(claim[field] is None for field in fields)
        or claim["hypothesis_direction"] != DIRECTIONS[kind]
        or claim["pass_rule"] != "STRICT_INSIDE"
        or claim["interval_rule"] != "MATCHED_ADJUSTED_INTERVAL"
        or not 0 < claim["target_power"] < 1
    ):
        raise ControlError(
            "confirmatory claim must declare a complete matching boundary and prospective design"
        )
    lower, upper = (
        claim["effect_boundary"]["lower"],
        claim["effect_boundary"]["upper"],
    )
    if (
        (lower is not None, upper is not None)
        != (kind != "UPPER_BOUND", kind in {"UPPER_BOUND", "EQUIVALENCE"})
        or not inside(claim["design_alternative"], claim["effect_boundary"])
        or (kind == "NON_INFERIORITY" and lower > 0)
    ):
        raise ControlError(
            "economic boundary or design alternative does not match the claim type"
        )
    alpha = claim["alpha"]
    if not 0 < alpha["pass_alpha"] or (
        alpha["fail_alpha"] == 0 and claim["failure_rule"] == "STRICT_OUTSIDE"
    ):
        raise ControlError("FAIL requires its separately planned error allocation")


def check_objectives(docket):
    objectives = docket["objectives"]
    if len({o["objective_id"] for o in objectives}) != len(objectives) or not any(
        o["required"] for o in objectives
    ):
        raise ControlError("objective IDs must be unique and include required checks")
    for goal in objectives:
        forward = goal["objective_type"].startswith("FORWARD")
        window = goal["evaluation_window"]
        if (
            window["start"] > window["end"]
            or forward != (goal["decision_rule"] == "SUPPORT_WITH_UNCERTAINTY")
            or (goal["objective_type"] == "HARD_CONSTRAINT" and not goal["required"])
            or (
                isinstance(goal["threshold"], bool)
                and (forward or goal["comparison"] != "EQ")
            )
        ):
            raise ControlError(
                "objective type, evaluation window and decision rule disagree"
            )


def check_plan(plan, family, claims, docket):
    check_record(plan, "audit_plan_extension_v11")
    check_record(family, "confirmation_family_v11")
    check_record(docket, "research_objectives_v11")
    if (
        plan["confirmation_family_sha256"] != digest(family)
        or plan["objectives_sha256"] != digest(docket)
        or plan["task_sha256"] != docket["task_sha256"]
        or family["research_campaign_id"] != docket["research_campaign_id"]
    ):
        raise ControlError(
            "plan does not bind the registered family and task objectives"
        )
    by_claim = {}
    for claim in claims:
        check_record(claim, "statistical_claim_v11")
        if claim["claim_id"] in by_claim:
            raise ControlError("duplicate claim")
        by_claim[claim["claim_id"]] = claim
    if set(by_claim) != {member["claim_id"] for member in family["family_members"]}:
        raise ControlError("all registered family members must be present")
    for member in family["family_members"]:
        claim = by_claim[member["claim_id"]]
        if (
            digest(claim) != member["claim_sha256"]
            or any(
                claim[key] != member[key] for key in ("endpoint_id", "hypothesis_id")
            )
            or claim["confirmation_family_id"] != family["confirmation_family_id"]
            or claim["alpha"] != family["alpha_allocation"]
            or claim["claim_type"] == "DESCRIPTIVE"
        ):
            raise ControlError(
                "claim, endpoint or statistical allocation differs from the locked family"
            )
    checks = {c["check_key"]: c for c in plan["checks"]}
    if len(checks) != len(plan["checks"]):
        raise ControlError("check keys must be unique")
    stat_ids = []
    for item in checks.values():
        kind = item["check_type"]
        if kind in STATISTICS:
            if (
                item["role"] != "REQUIRED"
                or item["priority"] == "NONE"
                or item["claim_id"] is None
            ):
                raise ControlError(
                    "statistical endpoint requires a locked claim and role"
                )
            stat_ids.append(item["claim_id"])
        elif (
            kind not in FACTS
            and kind != "DIAGNOSTIC"
            or item["claim_id"] is not None
            or item["priority"] != "NONE"
            or (kind == "DIAGNOSTIC" and item["role"] != "AUXILIARY")
        ):
            raise ControlError(
                "unknown check or claim disguised as a factual or diagnostic check"
            )
    expected = {
        m["claim_id"]
        for m in family["family_members"]
        if m["candidate"] == plan["candidate"]
    }
    if (
        set(stat_ids) != expected
        or len(stat_ids) != len(expected)
        or not any(
            item["check_type"] == "STRATEGY_EFFECT" and item["priority"] == "PRIMARY"
            for item in checks.values()
        )
    ):
        raise ControlError(
            "plan must cover its registered endpoints, including primary A4 confirmation"
        )
    required = {key for key, m in checks.items() if m["role"] == "REQUIRED"}
    slots = [(group["module"], group["dimension"]) for group in plan["groups"]]
    keys = [key for group in plan["groups"] for key in group["keys"]]
    if (
        set(slots) != REQUIRED
        or len(slots) != len(REQUIRED)
        or set(keys) != required
        or len(keys) != len(required)
    ):
        raise ControlError(
            "each necessary check must appear in its A0–A8 group exactly once"
        )
    for group in plan["groups"]:
        slot = (group["module"], group["dimension"])
        member_types = [checks[key]["check_type"] for key in group["keys"]]
        if any((FACTS | STATISTICS).get(kind) != slot for kind in member_types):
            raise ControlError(
                "check type does not belong to the selected module and dimension"
            )
        if group["relation"] != "AND" and (
            not group["structure_ref"]
            or len(member_types) < 2
            or any(kind not in STATISTICS for kind in member_types)
        ):
            raise ControlError(
                "OR and hierarchy require preregistered groups of statistical claims"
            )
        if slot == ("A8", "SUITABILITY") and "OBJECTIVE_ASSESSMENT" not in member_types:
            raise ControlError(
                "the required A8 group must assess the frozen investment objectives"
            )
    return by_claim
