"""Broker-owned, test-only execution of a locked V1.1 technical mean test."""

from datetime import date
from importlib.metadata import version
import json
import math

from audit.confirmation_rules import evaluate_endpoint, evaluate_objectives
from audit.contracts_v11 import STATISTICS, check_plan, check_record
from audit.holm_family import raw_receipt_sha, recompute_holm
from audit.statistics import phase06_mean
from control import admission, confirmation_registry, ledger, qualification, store
from control.canonical import ControlError, canonical, digest, identifier, now

CONFIG = "config/phase06_iid_mean_candidate.json"


def test_namespace(service):
    if service.namespace != "test":
        raise ControlError("production confirmation execution remains closed")


def registered_event(db, action, entity):
    row = db.execute(
        "SELECT payload FROM events WHERE action=? AND entity=?", (action, entity)
    ).fetchone()
    if not row:
        raise ControlError(f"missing authoritative {action.lower()} registration")
    return json.loads(row["payload"])


def method_candidate():
    entry = (
        admission.load_matrix()
        .get("candidate_methods", {})
        .get(phase06_mean.METHOD_ID, {})
    )
    if not admission.verified_implementation(entry) or any(
        version(pkg) != expected
        for pkg, expected in entry.get("dependencies", {}).items()
    ):
        raise ControlError(
            "mean inference configuration, code or dependency was changed"
        )
    return entry, json.loads((admission.ROOT / CONFIG).read_text())


def check_design(family, claims, config):
    if (
        len(claims) not in config["allowed_family_sizes"]
        or family["family_error_rate"] != config["family_error_rate"]
    ):
        raise ControlError(
            "INCONCLUSIVE: unsupported locked family size or error budget"
        )
    for claim in claims.values():
        if (
            claim["claim_type"] != config["claim_type"]
            or claim["estimand"] != config["estimand"]
            or claim["unit"] != config["unit"]
            or claim["effect_boundary"]["lower"] != config["reference_boundary"]
            or claim["design_alternative"] != config["reference_positive_mean"]
            or claim["alpha"]
            != {"pass_alpha": config["pass_alpha"], "fail_alpha": config["fail_alpha"]}
            or claim["sample_requirement"]["min_observed"] != config["minimum_n"]
            or claim["target_power"] != 0.8
        ):
            raise ControlError(
                "INCONCLUSIVE: claim differs from the locked technical design"
            )


def lock(service, db, actor, plan, family_id, claims):
    test_namespace(service)
    check_record(plan, "audit_plan_extension_v11")
    if plan["auditor_id"] != actor["id"]:
        raise ControlError("audit plan requires the actual independent caller")
    family = registered_event(db, "CONFIRMATION_FAMILY_RESERVED", identifier(family_id))
    frozen, candidate = ledger.record(
        db, plan["candidate"]["candidate_id"], "candidate"
    )
    task = frozen["task_id"]
    auth = service.permitted(db, actor, task, "AUDIT")
    docket = registered_event(db, "RESEARCH_OBJECTIVES_BOUND", task)
    checked = check_plan(plan, family, claims, docket)
    entry, config = method_candidate()
    check_design(family, checked, config)
    sample = ledger.row(
        db, "samples", family["planned_looks"][0]["sample"]["sample_id"]
    )
    if (
        sample["task_id"] != task
        or sample["kind"] != "FINAL_TEST"
        or not sample["dataset_identity"].startswith("synthetic-")
        or service.sample_seen(db, sample)
        or json.loads(ledger.row(db, "tasks", task)["payload"])["sample_policy"][
            "final_test"
        ]["exposure"]
        != "UNSEEN"
    ):
        raise ControlError(
            "technical confirmation needs an unseen authorized synthetic final sample"
        )
    candidate_ids = sorted(
        {m["candidate"]["candidate_id"] for m in family["family_members"]}
    )
    if candidate_ids != [candidate["id"]]:
        raise ControlError(
            "the technical executor accepts one frozen candidate and its complete endpoint family"
        )
    for binding in (m["candidate"] for m in family["family_members"]):
        row, versioned_candidate = ledger.record(
            db, binding["candidate_id"], "candidate", task_id=task
        )
        if (
            row["sha256"] != binding["freeze_sha256"]
            or row["owner"] == actor["id"]
            or versioned_candidate.get("evidence_scope") != "LOCAL_TECHNICAL"
            or ledger.state(db, "candidate", row["id"]) != "SUBMITTED"
            or service.verify_freeze(db, row["id"], task) != "VERIFIED"
        ):
            raise ControlError(
                "technical family requires independent, intact submitted freezes"
            )
    plan = {**plan, "locked_at": now()}
    key = service.insert_record(
        db, actor, task, {**plan, "id": plan["plan_id"]}, candidate["id"]
    )
    db.execute(
        "INSERT INTO audit_plans VALUES(?,?,?,?,?,?)",
        (
            key,
            candidate["id"],
            sample["id"],
            actor["id"],
            plan["locked_at"],
            digest(plan),
        ),
    )
    for cand in candidate_ids:
        ledger.transition(
            db,
            actor["id"],
            "candidate",
            cand,
            "SUBMITTED",
            "AUDITING",
            "technical mean plan locked",
        )
    ledger.event(
        db,
        actor["id"],
        "MEAN_PLAN_LOCKED",
        key,
        {
            "family_id": family_id,
            "claims": checked,
            "method_version": entry["implementation_version"],
            "config_sha256": entry["implementation_files"][CONFIG],
            "audit_grant": auth["id"],
            "candidate_ids": candidate_ids,
            "plan_sha256": digest(plan),
        },
    )
    return {"plan_id": key, "plan_sha256": digest(plan), "state": "LOCKED_TEST"}


def sample_measurements(raw, sample, family, claims, config):
    input_data = json.loads(raw)
    if not isinstance(input_data, dict) or set(input_data) != {
        "design",
        "series",
        "dates",
    }:
        raise ControlError("INCONCLUSIVE: unrecognized holdout structure")
    complete = input_data.get("series", {})
    dates = input_data.get("dates", [])
    if (
        input_data.get("design") != "SYNTHETIC_CUSTODIAN_IID_GAUSSIAN"
        or set(complete) != set(claims)
        or len(dates) not in config["allowed_observations"]
        or sorted(set(dates)) != dates
        or not all(
            date.fromisoformat(day).isoformat() == day
            and sample["start_date"] <= day <= sample["end_date"]
            for day in dates
        )
    ):
        raise ControlError(
            "INCONCLUSIVE: incomplete family or unsupported sample source, size or dates"
        )
    results = {}
    for member in family["family_members"]:
        key = member["claim_id"]
        series = complete[key]
        claim = claims[key]
        if not isinstance(series, dict) or set(series) != {
            "candidate",
            "benchmark",
            "net_return",
            "benchmark_return",
        }:
            raise ControlError("INCONCLUSIVE: unrecognized candidate return columns")
        values = series.get("net_return", [])
        benchmark = series.get("benchmark_return", [])
        if (
            series.get("candidate") != member["candidate"]
            or series.get("benchmark") != claim["benchmark"]
            or len(values) != len(dates)
            or len(benchmark) != len(dates)
            or any(
                type(value) not in {int, float} or not math.isfinite(value)
                for value in (*values, *benchmark)
            )
        ):
            raise ControlError(
                "INCONCLUSIVE: the candidate, benchmark or realized returns do not match"
            )
        derived = [value - reference for value, reference in zip(values, benchmark)]
        result = phase06_mean.measure(
            derived,
            claim["effect_boundary"]["lower"],
            pass_alpha=config["pass_alpha"],
            fail_alpha=config["fail_alpha"],
            family_size=len(claims),
            min_observed=config["minimum_n"],
        )
        results[key] = {
            "input_sha256": digest({"dates": dates, **series}),
            "derived_sha256": digest({"dates": dates, "net_excess": derived}),
            **result,
        }
    return results


def check_sample_current(service, db, task, family, sample):
    if service.sample_seen(db, sample):
        raise ControlError("sample overlap or repeat execution")
    artifact = service.artifact(db, sample["artifact_id"], task)
    if (
        artifact["visibility"] != "HOLDOUT"
        or ledger.row(db, "actors", artifact["owner"])["role"] != "COMMANDER"
        or confirmation_registry.sample_binding(sample, artifact["sha256"])
        != family["planned_looks"][0]["sample"]
    ):
        raise ControlError("sealed sample cannot be replaced")
    return store.path_for(service.objects, artifact["sha256"]).read_bytes()


def test_method_record(entry, config, auth_id):
    return {
        "method_id": entry["method_id"],
        "implementation_version": entry["implementation_version"],
        "dependencies": entry["dependencies"],
        "parameters": {
            "configuration_version": config["configuration_version"],
            "configuration_sha256": entry["implementation_files"][CONFIG],
        },
        "data_type": entry["data_types"][0],
        "provenance": "BROKER_RUN",
        "execution_status": "SUCCEEDED",
        "approval_ref": f"test-only://{auth_id}",
        "calibration_ref": f"sha256:{entry['implementation_files'][CONFIG]}",
        "independent_verification_ref": "test-only://broker-recomputed-marginals",
    }


def receipt_base(
    plan, family, claim, field, raw, event, auth_id, method, inputs_digest, evaluated_at
):
    look = family["planned_looks"][0]
    return {
        "kind": "confirmation_receipt_v11",
        "purpose": "SYNTHETIC",
        "policy_version": "1.1",
        "candidate": plan["candidate"],
        "plan_id": plan["plan_id"],
        "plan_sha256": digest(plan),
        "check_key": field["check_key"],
        "claim_id": claim["claim_id"],
        "claim_sha256": digest(claim),
        "endpoint_id": claim["endpoint_id"],
        "hypothesis_id": claim["hypothesis_id"],
        "confirmation_family_id": family["confirmation_family_id"],
        "confirmation_family_sha256": digest(family),
        "sample": look["sample"],
        "look_id": look["look_id"],
        "sample_authorization_id": auth_id,
        "sample_execution_event": event,
        "input_sha256": raw["input_sha256"],
        "derived_sha256": raw["derived_sha256"],
        "multiplicity_evidence_sha256": inputs_digest,
        "method": method,
        "auditor_id": plan["auditor_id"],
        "evaluated_at": evaluated_at,
        "measurements": {
            "estimate": raw["estimate"],
            "interval": raw["interval"],
            "n_observed": raw["n_observed"],
            **{
                f"{direction}_p": {
                    "raw": raw[f"{direction}_raw_p"],
                    "adjusted": raw[f"{direction}_raw_p"],
                }
                for direction in ("pass", "fail")
            },
        },
    }


def holm_results(family, claims, receipts, raw, plan, method, inputs_digest, event):
    if family["multiplicity_method"] != "HOLM":
        return {}
    sealed = {}
    for direction in ("pass", "fail"):
        rows = []
        for member in family["family_members"]:
            key = member["claim_id"]
            receipt = receipts.get(key)
            # Other candidate members may not have checks in the selected plan.
            # Their broker-computed raw evidence still has a locked member binding.
            binding = (
                raw_receipt_sha(receipt, direction)
                if receipt
                else digest(
                    {
                        "plan": digest(plan),
                        "member": member,
                        "event": event,
                        "source": raw[key],
                        "family_input": inputs_digest,
                        "method": method,
                        "direction": direction,
                    }
                )
            )
            rows.append(
                {
                    **{
                        name: member[name]
                        for name in (
                            "claim_id",
                            "hypothesis_id",
                            "endpoint_id",
                            "claim_sha256",
                        )
                    },
                    "effect_boundary": claims[key]["effect_boundary"],
                    "hypothesis_direction": claims[key]["hypothesis_direction"],
                    "marginal_verified": True,
                    "raw_receipt_sha256": binding,
                    "raw_p": raw[key][f"{direction}_raw_p"],
                }
            )
        adjusted = recompute_holm(family, claims, direction, rows)
        sealed[direction] = {"result": adjusted, "trusted_sha256": digest(adjusted)}
        for key, receipt in receipts.items():
            receipt["measurements"][f"{direction}_p"]["adjusted"] = adjusted["results"][
                key
            ]["adjusted"]
    return sealed


def test_witness_matrix(entry, method):
    return {
        "policy_version": "1.1",
        "methods": {
            entry["method_id"]: {
                **entry,
                "uses": ["CONFIRMATORY"],
                "numeric_validation": "REFERENCE_VERIFIED",
                "applicability_validation": "VERIFIED",
                "approvals": [
                    {
                        "namespace": "test",
                        "policy_version": "1.1",
                        "config_sha256": digest(method["parameters"]),
                        "commander_approval_ref": method["approval_ref"],
                        "calibration_ref": method["calibration_ref"],
                        "independent_verification_ref": method[
                            "independent_verification_ref"
                        ],
                        "implementation_version": method["implementation_version"],
                    }
                ],
            }
        },
    }


def historical_objectives(raw_sample, sample, plan, primary, docket):
    """Derive a scoped drawdown fact from the custodied technical return series."""
    data = json.loads(raw_sample)
    window = {"start": sample["start_date"], "end": sample["end_date"]}
    equity = peak = 1.0
    drawdown = 0.0
    for value in data["series"][primary]["net_return"]:
        if value <= -1:
            return evaluate_objectives(docket, plan["task_sha256"], {})
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
    evidence = {
        obj["objective_id"]: {
            "objective_sha256": digest(obj),
            "verified": True,
            "measured": drawdown,
            "evidence_ref": "broker://synthetic-locked-net-return-series",
        }
        for obj in docket["objectives"]
        if obj["objective_type"] == "HISTORICAL_PERFORMANCE_REQUIREMENT"
        and obj["metric"] == "历史最大回撤绝对值"
        and obj["unit"] == "ratio"
        and obj["evaluation_window"] == window
        and [data["dates"][0], data["dates"][-1]] == [window["start"], window["end"]]
    }
    return evaluate_objectives(docket, plan["task_sha256"], evidence)


def execute(service, db, actor, plan_id):
    test_namespace(service)
    row, rec, plan = service._assigned_plan(
        db, actor, plan_id, "audit_plan_extension_v11"
    )
    plan = {key: value for key, value in plan.items() if key != "id"}
    task = rec["task_id"]
    pinned = registered_event(db, "MEAN_PLAN_LOCKED", plan_id)
    if service.permitted(db, actor, task, "AUDIT")["id"] != pinned["audit_grant"]:
        raise ControlError("the auditor's locked process authorization changed")
    auth = service.permitted(db, actor, task, "FINAL_EXECUTION", plan_id)
    entry, config = method_candidate()
    if (
        pinned["method_version"] != entry["implementation_version"]
        or digest(plan) != pinned["plan_sha256"]
    ):
        raise ControlError("method or plan differs from the locked version")
    family = registered_event(db, "CONFIRMATION_FAMILY_RESERVED", pinned["family_id"])
    if digest(family) != plan["confirmation_family_sha256"]:
        raise ControlError("the confirmation family was changed")
    for cand in pinned["candidate_ids"]:
        if (
            service.verify_freeze(db, cand, task) != "VERIFIED"
            or ledger.state(db, "candidate", cand) != "AUDITING"
            or qualification.current(db, cand)["status"]
            not in {"NOT_QUALIFIED", "ACTIVE"}
        ):
            raise ControlError(
                "candidate integrity or current qualification blocks execution"
            )
    sample = ledger.row(db, "samples", row["sample_id"])
    raw_sample = check_sample_current(service, db, task, family, sample)
    claims = pinned["claims"]
    # No holdout bytes or calculated values leave the broker before the transaction commits.
    raw = sample_measurements(raw_sample, sample, family, claims, config)
    service.sample_event(
        db,
        actor,
        sample["id"],
        "FINAL_EXECUTED",
        "internal synthetic statistic",
        candidate=row["candidate_id"],
        plan=plan_id,
        auth=auth["id"],
    )
    event = db.execute(
        "SELECT seq,at FROM sample_events WHERE sample_id=? AND action='FINAL_EXECUTED'",
        (sample["id"],),
    ).fetchone()
    method = test_method_record(entry, config, auth["id"])
    specs = {
        item["claim_id"]: item
        for item in plan["checks"]
        if item["check_type"] in STATISTICS
    }
    inputs_digest = digest({"family": family, "marginals": raw, "method": method})
    at = now()
    receipts = {
        key: receipt_base(
            plan,
            family,
            claims[key],
            spec,
            raw[key],
            event["seq"],
            auth["id"],
            method,
            inputs_digest,
            at,
        )
        for key, spec in specs.items()
    }
    mult = holm_results(
        family, claims, receipts, raw, plan, method, inputs_digest, event["seq"]
    )
    matrix = test_witness_matrix(entry, method)
    verdicts = {}
    for key, receipt in receipts.items():
        receipt["output_sha256"] = digest(receipt["measurements"])
        check_record(receipt, "confirmation_receipt_v11")
        verified = {
            **receipt,
            "namespace": "test",
            "actual_input_sample": receipt["sample"],
            "execution_plan_sha256": digest(plan),
            "execution_auditor_id": actor["id"],
            "family_sha256": digest(family),
            "sample_executed_at": event["at"],
            "authorized_at_execution": True,
            "unseen_at_authorized_read": True,
            "disqualifying_exposure": False,
            "active_instance": True,
            "qualification_status": qualification.current(db, row["candidate_id"])[
                "status"
            ],
            "independent_identity_verified": True,
            "n_observed": raw[key]["n_observed"],
            "inference_verification": {
                direction: {
                    "claim_sha256": digest(claims[key]),
                    "multiplicity_method": family["multiplicity_method"],
                    "interval_alpha": claims[key]["alpha"][f"{direction}_alpha"],
                    "verified_marginals": sorted(claims),
                }
                for direction in ("pass", "fail")
            },
            "holm_adjudications": mult,
        }
        verdicts[key] = evaluate_endpoint(
            plan,
            specs[key],
            family,
            claims[key],
            receipt,
            verified,
            matrix,
            namespace="test",
            family_claims=claims,
        )
    _, candidate = ledger.record(db, row["candidate_id"], "candidate", task_id=task)
    _, subject = ledger.record(
        db, candidate["subject_id"], "strategy", "portfolio", task_id=task
    )
    primary = next(
        key
        for key, check in specs.items()
        if check["check_type"] == "STRATEGY_EFFECT" and check["priority"] == "PRIMARY"
    )
    proof = {
        "namespace": "test",
        "purpose": "SYNTHETIC_V11_EXECUTION",
        "plan_sha256": digest(plan),
        "sample_sha256": family["planned_looks"][0]["sample"]["sha256"],
        "execution_event": event["seq"],
        "execution_actor": actor["id"],
        "signature_authority": "TEST_BROKER_LEDGER",
        "actual_marginals": raw,
        "receipts": receipts,
        "holm": mult,
        "test_endpoint_verdicts": verdicts,
        "frozen_subject": {
            "id": subject["id"],
            "record_kind": subject["kind"],
            "actual_type_status": "SYNTHETIC_ONLY",
        },
        "research_history": service.admission_history(db, task, candidate),
        "objectives": historical_objectives(
            raw_sample,
            sample,
            plan,
            primary,
            registered_event(db, "RESEARCH_OBJECTIVES_BOUND", task),
        ),
        "disposition": "PENDING_EVIDENCE",
        "limits": [
            "synthetic custodian data",
            "no production method approval",
            "A8 and real-world applicability unverified",
        ],
    }
    item = service.store_artifact(
        db, actor, task, canonical(proof).encode(), "AUDIT", "phase06-v11-receipt"
    )
    ledger.event(db, actor["id"], "MEAN_CONFIRMATION_ISSUED", plan_id, item)
    return {
        **item,
        "disposition": proof["disposition"],
        "test_endpoint_verdicts": verdicts,
        "production_approval": "NONE",
    }


def status(service, db, actor, plan_id):
    test_namespace(service)
    rec, _ = ledger.record(db, plan_id, "audit_plan_extension_v11")
    plan = db.execute(
        "SELECT * FROM audit_plans WHERE plan_id=?", (plan_id,)
    ).fetchone()
    audit = service.permitted(db, actor, rec["task_id"], "AUDIT")
    if not plan or plan["auditor"] != actor["id"]:
        raise ControlError("technical receipt belongs to its assigned auditor")
    item = registered_event(db, "MEAN_CONFIRMATION_ISSUED", plan_id)
    artifact = service.artifact(db, item["artifact_id"], rec["task_id"])
    current = qualification.current(db, plan["candidate_id"])
    exposure = db.execute(
        "SELECT 1 FROM sample_events e JOIN samples s ON s.id=e.sample_id "
        "JOIN samples f ON f.id=? JOIN artifacts a ON a.id=s.artifact_id JOIN artifacts b ON b.id=f.artifact_id "
        "WHERE e.action='EXTERNAL_EXPOSURE' AND (a.sha256=b.sha256 OR "
        "(s.dataset_identity=f.dataset_identity AND s.start_date<=f.end_date AND f.start_date<=s.end_date)) LIMIT 1",
        (plan["sample_id"],),
    ).fetchone()
    proof = json.loads(store.path_for(service.objects, artifact["sha256"]).read_bytes())
    pinned = registered_event(db, "MEAN_PLAN_LOCKED", plan_id)
    try:
        grant = service.permitted(db, actor, rec["task_id"], "FINAL_EXECUTION", plan_id)
        exact_grants = audit["id"] == pinned["audit_grant"] and all(
            r["sample_authorization_id"] == grant["id"]
            for r in proof["receipts"].values()
        )
        version_current = (
            method_candidate()[0]["implementation_version"] == pinned["method_version"]
        )
        ledger.require_active(db, service.db)
    except ControlError:
        exact_grants = version_current = False
    return {
        **item,
        "historical_test_verdicts": proof["test_endpoint_verdicts"],
        "qualification_status": current["status"],
        "evidence_current": (
            exact_grants
            and version_current
            and not exposure
            and ledger.state(db, "candidate", plan["candidate_id"]) == "AUDITING"
            and current["status"] in {"ACTIVE", "NOT_QUALIFIED"}
            and service.verify_freeze(db, plan["candidate_id"], rec["task_id"])
            == "VERIFIED"
        ),
        "production_approval": "NONE",
    }
