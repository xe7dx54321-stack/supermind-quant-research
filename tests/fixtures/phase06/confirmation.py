"""Preparation helpers for a synthetic custodian, independent of study actors."""

from datetime import date, timedelta
import json

import numpy as np

from control import confirmation_registry, ledger
from control.canonical import canonical, digest
from tests.fixtures.phase06.demo import (
    AUDIT,
    COMMANDER,
    EXPIRES,
    RESEARCH,
    ROOT,
    TASK,
    create,
    handoff,
    prepare,
    reserve,
    upload,
)


def read(path):
    return json.loads((ROOT / path).read_text())


def prepare_study(folder, *, mean, members=1, tamper=None):
    svc = create(folder)
    study = prepare(
        svc,
        "benchmark",
        "function evaluate(rows){return {development_rows:rows.length};}",
    )
    run = svc.call(
        RESEARCH, "dispatch", {"attempt_id": reserve(svc, "benchmark", [study])}
    )
    assert run["state"] == "SUCCEEDED"
    svc.call(
        RESEARCH,
        "record_experiment_outcome",
        {
            "task_id": TASK,
            "experiment_id": study[1]["id"],
            "feedback": "technical handoff",
            "conclusion": "INCONCLUSIVE",
        },
    )
    frozen = handoff(svc, "benchmark")["freeze"]
    return bind_confirmation(
        svc, frozen["candidate_id"], mean=mean, members=members, tamper=tamper
    )


def bind_confirmation(svc, candidate_id, *, mean, members, tamper=None):
    package = svc.call(AUDIT, "audit_package", {"candidate_id": candidate_id})
    campaign = read("tests/fixtures/joint02/campaign.json")
    svc.call(COMMANDER, "register_confirmation_campaign", {"campaign": campaign})
    docket = read("tasks/templates/audit_v11/research_objectives.template.json")
    docket.update(task_id=TASK, task_sha256=digest(package["task"]))
    start = date(2001, 1, 2)
    window = [(start + timedelta(days=i)).isoformat() for i in range(128)]
    for objective in docket["objectives"]:
        if objective["objective_type"] == "HISTORICAL_PERFORMANCE_REQUIREMENT":
            objective["evaluation_window"] = {"start": window[0], "end": window[-1]}
    svc.call(COMMANDER, "bind_research_objectives", {"docket": docket})

    cfg = read("config/phase06_iid_mean_candidate.json")
    plan = read("tests/fixtures/joint02/plan.json")
    family = read("tests/fixtures/joint02/family.json")
    binding = {
        "candidate_id": candidate_id,
        "freeze_sha256": digest(package["candidate"]),
    }
    checks = [p for p in plan["checks"] if p["check_type"] == "STRATEGY_EFFECT"]
    original_check = checks[0]
    specs = []
    series = {}
    rng = np.random.default_rng(603619)
    family["family_members"] = []
    family["multiplicity_method"] = "SINGLE" if members == 1 else "HOLM"
    common = rng.standard_normal(len(window))
    for index in range(members):
        claim = read("tasks/templates/audit_v11/statistical_claim.template.json")
        claim.update(
            claim_id=f"claim-effect-{index}",
            endpoint_id=f"endpoint-effect-{index}",
            hypothesis_id=f"hypothesis-effect-{index}",
        )
        claim.update(
            estimand=cfg["estimand"],
            unit=cfg["unit"],
            effect_boundary={"lower": cfg["reference_boundary"], "upper": None},
            design_alternative=cfg["reference_positive_mean"],
            sample_requirement={
                "min_observed": cfg["minimum_n"],
                "design_ref": "synthetic://mean-lock-02",
            },
        )
        if tamper == "boundary":
            claim["effect_boundary"]["lower"] = 0
        specs.append(claim)
        family["family_members"].append(
            {
                "candidate": binding,
                "claim_id": claim["claim_id"],
                "endpoint_id": claim["endpoint_id"],
                "hypothesis_id": claim["hypothesis_id"],
                "claim_sha256": digest(claim),
            }
        )
        check = {**original_check, "claim_id": claim["claim_id"]}
        if index:
            check.update(check_key=f"check-effect-{index}", priority="SECONDARY")
            plan["checks"].append(check)
            next(group for group in plan["groups"] if group["module"] == "A4")[
                "keys"
            ].append(check["check_key"])
        else:
            original_check["claim_id"] = claim["claim_id"]
        series[claim["claim_id"]] = {
            "candidate": dict(binding),
            "benchmark": claim["benchmark"],
            "benchmark_return": [0] * len(window),
            "net_return": (
                mean + 0.02 * (0.6 * common + 0.8 * rng.standard_normal(len(window)))
            ).tolist(),
        }
    if tamper == "missing_member":
        series.pop(specs[-1]["claim_id"])
    if tamper == "sample_binding":
        series[specs[0]["claim_id"]]["candidate"]["freeze_sha256"] = "a" * 64
    sample_body = {
        "design": "SYNTHETIC_CUSTODIAN_IID_GAUSSIAN",
        "dates": window,
        "series": series,
    }
    original = upload(
        svc, COMMANDER, canonical(sample_body).encode(), "technical-final", "HOLDOUT"
    )
    sample_id = "sample-phase06-holdout"
    svc.call(
        COMMANDER,
        "register_sample",
        {
            "task_id": TASK,
            "sample_id": sample_id,
            "dataset_identity": "synthetic-independent-phase06",
            "version": "sim-holdout-v1",
            "kind": "FINAL_TEST",
            "start_date": window[0],
            "end_date": window[-1],
            "artifact_id": original["artifact_id"],
        },
    )
    custodian = upload(
        svc,
        COMMANDER,
        b"separately generated synthetic source and locked day sequence",
        "review",
        "CONTROL",
    )
    with ledger.transaction(svc.db, write=False) as db:
        (registration,) = db.execute(
            "SELECT seq FROM events WHERE action='SAMPLE_REGISTERED' AND entity=?",
            (sample_id,),
        ).fetchone()
        sample = ledger.row(db, "samples", sample_id)
        family["planned_looks"][0]["sample"] = confirmation_registry.sample_binding(
            sample, original["sha256"]
        )
    family["exposure_history_ref"] = {
        "sample_registration_event": registration,
        "review_artifact_id": custodian["artifact_id"],
    }
    svc.call(COMMANDER, "reserve_confirmation_family", {"family": family})
    plan.update(
        candidate=binding,
        task_sha256=digest(package["task"]),
        confirmation_family_sha256=digest(family),
        objectives_sha256=digest(docket),
    )
    return svc, plan, family, specs, sample_id, custodian["artifact_id"]


def lock_and_run(svc, plan, family, claims):
    locked = svc.call(
        AUDIT,
        "lock_mean_confirmation",
        {
            "plan": plan,
            "family_id": family["confirmation_family_id"],
            "claims": claims,
        },
    )
    svc.call(
        COMMANDER,
        "grant",
        {
            "task_id": TASK,
            "subject": "auditor",
            "action": "FINAL_EXECUTION",
            "scope": locked["plan_id"],
            "expires_at": EXPIRES,
            "why": "explicit synthetic technical confirmation",
        },
    )
    return svc.call(AUDIT, "execute_mean_confirmation", {"plan_id": locked["plan_id"]})
