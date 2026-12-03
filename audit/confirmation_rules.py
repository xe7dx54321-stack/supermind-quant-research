"""Evaluate registered boundaries and evidence bindings without running a statistic.

Execution witnesses and factual evidence are trusted inputs for synthetic review only.
They are not accepted as production receipts or admission instructions.
"""

from math import isfinite
from operator import eq, ge, le

from audit.contracts_v11 import (
    FACTS,
    NA_ONLY,
    STATISTICS,
    check_plan,
    check_record,
    inside,
)
from audit.holm_family import check_recomputed
from control.admission import DIMENSIONS, method_confirmatory
from control.canonical import ControlError, digest, timestamp

PENDING = "INCONCLUSIVE"
COMPARISONS = {"EQ": eq, "LE": le, "GE": ge}


def validate_receipt(plan, item, family, claim, receipt, witness):
    check_record(receipt, "confirmation_receipt_v11")
    look = family["planned_looks"][0]
    expected = {
        "candidate": plan["candidate"],
        "plan_id": plan["plan_id"],
        "plan_sha256": digest(plan),
        "check_key": item["check_key"],
        "claim_id": claim["claim_id"],
        "claim_sha256": digest(claim),
        "endpoint_id": claim["endpoint_id"],
        "hypothesis_id": claim["hypothesis_id"],
        "confirmation_family_id": family["confirmation_family_id"],
        "confirmation_family_sha256": digest(family),
        "sample": look["sample"],
        "look_id": look["look_id"],
        "auditor_id": plan["auditor_id"],
    }
    if any(receipt[key] != value for key, value in expected.items()):
        raise ControlError(
            "receipt differs from its locked candidate, claim, plan, family, or final sample"
        )
    fields = (
        "sample_authorization_id",
        "sample_execution_event",
        "input_sha256",
        "derived_sha256",
        "output_sha256",
        "multiplicity_evidence_sha256",
        "method",
        "evaluated_at",
    )
    if (
        any(receipt[key] != witness.get(key) for key in fields)
        or digest(receipt["measurements"]) != receipt["output_sha256"]
        or witness.get("actual_input_sample") != look["sample"]
        or witness.get("execution_plan_sha256") != expected["plan_sha256"]
        or witness.get("execution_auditor_id") != expected["auditor_id"]
        or witness.get("family_sha256") != digest(family)
    ):
        raise ControlError("receipt and independent execution witness are inconsistent")
    if (
        not timestamp(plan["locked_at"])
        <= timestamp(witness["sample_executed_at"])
        <= timestamp(receipt["evaluated_at"])
    ):
        raise ControlError(
            "final read and evaluated output must follow the locked plan"
        )


def evaluate_endpoint(
    plan,
    item,
    family,
    claim,
    receipt,
    witness,
    matrix,
    *,
    namespace,
    family_claims=None,
):
    """Return a check verdict for synthetic inputs. Production never advances here."""
    if namespace != "test" or not receipt or not witness:
        return PENDING
    if receipt.get("purpose") != "SYNTHETIC" or witness.get("namespace") != namespace:
        return PENDING
    if (
        witness.get("authorized_at_execution") is not True
        or witness.get("unseen_at_authorized_read") is not True
        or witness.get("disqualifying_exposure") is not False
        or witness.get("active_instance") is not True
        or witness.get("qualification_status") not in {"ACTIVE", "NOT_QUALIFIED"}
        or witness.get("independent_identity_verified") is not True
    ):
        return PENDING
    if claim.get("claim_type") == "DESCRIPTIVE":
        return PENDING
    validate_receipt(plan, item, family, claim, receipt, witness)
    if not method_confirmatory(
        receipt["method"], matrix, namespace, policy_version="1.1"
    ):
        return PENDING
    measurement = receipt["measurements"]
    if (
        measurement["n_observed"] != witness.get("n_observed")
        or measurement["n_observed"] < claim["sample_requirement"]["min_observed"]
    ):
        return PENDING
    estimate = measurement["estimate"]
    boundary = claim["effect_boundary"]
    interval = measurement["interval"]
    lo, hi = interval["lower"], interval["upper"]
    if (
        lo is None
        and hi is None
        or lo is not None
        and lo > estimate
        or hi is not None
        and hi < estimate
    ):
        raise ControlError(
            "interval must have an ordered bound and contain the estimate"
        )
    holm_rejections = {}
    if family["multiplicity_method"] == "HOLM" and family_claims is not None:
        sealed = witness.get("holm_adjudications", {})
        for direction in ("pass", "fail"):
            if measurement[f"{direction}_p"] is not None:
                holm_rejections[direction] = check_recomputed(
                    family,
                    family_claims,
                    receipt,
                    direction,
                    sealed.get(direction),
                )
    within = (
        inside(estimate, boundary)
        and (boundary["lower"] is None or lo is not None and lo > boundary["lower"])
        and (boundary["upper"] is None or hi is not None and hi < boundary["upper"])
    )
    outside = (
        boundary["lower"] is not None and hi is not None and hi < boundary["lower"]
    ) or (boundary["upper"] is not None and lo is not None and lo > boundary["upper"])
    if within and supports_decision(
        "pass", claim, family, receipt, witness, holm_rejections
    ):
        return "PASS"
    if (
        outside
        and claim["failure_rule"] == "STRICT_OUTSIDE"
        and supports_decision(
            "fail",
            claim,
            family,
            receipt,
            witness,
            holm_rejections,
        )
    ):
        return "FAIL"
    return PENDING


def supports_decision(direction, claim, family, receipt, witness, holm_rejections):
    p_value = receipt["measurements"][f"{direction}_p"]
    budget = claim["alpha"][f"{direction}_alpha"]
    validated = witness.get("inference_verification", {}).get(direction, {})
    member_ids = {member["claim_id"] for member in family["family_members"]}
    if not (
        p_value
        and budget > 0
        and p_value["raw"] <= p_value["adjusted"]
        and validated.get("claim_sha256") == digest(claim)
        and validated.get("multiplicity_method") == family["multiplicity_method"]
        and validated.get("interval_alpha") == budget
        and validated.get("verified_marginals") == sorted(member_ids)
    ):
        return False
    if family["multiplicity_method"] == "HOLM":
        return holm_rejections.get(direction, False)
    return p_value["raw"] == p_value["adjusted"] <= budget


def evaluate_objectives(docket, actual_task_sha, evidence):
    """Classify evidence relative to the frozen goals, including prospective support."""
    check_record(docket, "research_objectives_v11")
    if actual_task_sha != docket["task_sha256"]:
        raise ControlError("objective assessment uses a different task version")
    results = {}
    required = []
    for goal in docket["objectives"]:
        key = goal["objective_id"]
        item = evidence.get(key, {})
        kind = goal["objective_type"]
        forward = kind.startswith("FORWARD")
        scope = (
            "FORWARD_SUPPORT_ONLY"
            if forward
            else (
                "HISTORICAL_ONLY"
                if kind == "HISTORICAL_PERFORMANCE_REQUIREMENT"
                else "HARD_CONSTRAINT"
            )
        )
        state = PENDING
        if (
            item.get("objective_sha256") == digest(goal)
            and item.get("verified") is True
            and item.get("evidence_ref")
        ):
            if forward:
                if item.get("assessed_support") in {
                    "SUPPORTED",
                    "CONTRADICTED",
                } and all(
                    item.get(field)
                    for field in ("scenario_ref", "capacity_ref", "uncertainty_ref")
                ):
                    state = (
                        "PASS" if item["assessed_support"] == "SUPPORTED" else "FAIL"
                    )
            else:
                value = item.get("measured")
                threshold = goal["threshold"]
                compatible = (
                    type(value) is bool
                    if type(threshold) is bool
                    else type(value) in {int, float} and isfinite(value)
                )
                if compatible:
                    state = (
                        "PASS"
                        if COMPARISONS[goal["comparison"]](value, threshold)
                        else "FAIL"
                    )
        results[key] = {"status": state, "scope": scope}
        if goal["required"]:
            required.append(state)
    return {"status": conjunction(required), "objectives": results}


def conjunction(states):
    applicable = [state for state in states if state != "NOT_APPLICABLE"]
    if "FAIL" in applicable:
        return "FAIL"
    if not applicable:
        return "NOT_APPLICABLE"
    return "PASS" if all(state == "PASS" for state in applicable) else PENDING


def group_state(group, results):
    states = [results[key] for key in group["keys"]]
    relation = group["relation"]
    if relation == "OR":
        if "PASS" in states:
            return "PASS"
        return "FAIL" if all(state == "FAIL" for state in states) else PENDING
    if relation == "HIERARCHICAL":
        # Child evidence cannot determine the outcome until every parent passes.
        return next((state for state in states if state != "PASS"), "PASS")
    return conjunction(states)


def factual_state(check_type, fact, plan_sha):
    if (
        fact.get("check_type") != check_type
        or fact.get("plan_sha256") != plan_sha
        or not fact.get("evidence_ref")
    ):
        return PENDING
    if fact.get("verified") is not True:
        return PENDING
    state = fact.get("status")
    if check_type in NA_ONLY:
        return (
            "NOT_APPLICABLE"
            if state == "NOT_APPLICABLE" and fact.get("applicability_confirmed") is True
            else PENDING
        )
    return state if state in {"PASS", "FAIL"} else PENDING


def evaluate_plan(
    plan,
    family,
    claims,
    docket,
    *,
    facts,
    objective_evidence,
    receipts,
    witnesses,
    matrix,
    namespace,
):
    """Recompute outcomes from typed synthetic evidence. No admission side effects."""
    by_claim = check_plan(plan, family, claims, docket)
    if namespace != "test":
        return {
            "disposition": "PENDING_EVIDENCE",
            "dimensions": dict.fromkeys(DIMENSIONS, PENDING),
            "blocked": ["production_v11_execution_disabled"],
        }
    plan_sha = digest(plan)
    results = {}
    dimensions = {}
    objectives = evaluate_objectives(docket, plan["task_sha256"], objective_evidence)
    for check in plan["checks"]:
        key = check["check_key"]
        kind = check["check_type"]
        if kind in STATISTICS:
            results[key] = evaluate_endpoint(
                plan,
                check,
                family,
                by_claim[check["claim_id"]],
                receipts.get(key),
                witnesses.get(key),
                matrix,
                namespace=namespace,
                family_claims=by_claim,
            )
        elif kind == "OBJECTIVE_ASSESSMENT":
            results[key] = objectives["status"]
        elif kind in FACTS:
            results[key] = factual_state(kind, facts.get(key, {}), plan_sha)
    for dimension in DIMENSIONS:
        statuses = [
            group_state(group, results)
            for group in plan["groups"]
            if group["dimension"] == dimension
        ]
        aggregate = conjunction(statuses)
        dimensions[dimension] = PENDING if aggregate == "NOT_APPLICABLE" else aggregate
    # Even independently verified auxiliary correctness evidence can veto qualification.
    if any(
        results.get(check["check_key"]) == "FAIL"
        and FACTS.get(check["check_type"], ("", ""))[1] == "CORRECTNESS"
        for check in plan["checks"]
    ):
        dimensions["CORRECTNESS"] = "FAIL"
    if "FAIL" in dimensions.values():
        disposition = "REJECTED"
    elif set(dimensions.values()) == {"PASS"}:
        disposition = "SYNTHETIC_READY_FOR_REVIEW"
    elif dimensions["CORRECTNESS"] == dimensions["SUITABILITY"] == "PASS":
        disposition = "OBSERVATION"
    else:
        disposition = "PENDING_EVIDENCE"
    return {
        "disposition": disposition,
        "dimensions": dimensions,
        "checks": results,
        "objectives": objectives,
    }
