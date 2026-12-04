"""Agent-facing registration and handoff for a real development ledger."""

import base64
import hashlib
import json

from control import ledger, supermind_development as development
from control.canonical import ControlError, canonical, identifier, now


def register(service, db, actor, task_id, sample_id, experiment_id, code_base64, config_base64, resources):
    service.permitted(db, actor, task_id, development.ACTION, development.SCOPE)
    identifier(experiment_id)
    if not experiment_id.startswith("exp-"):
        raise ControlError("development experiment ID must start with exp-")
    sample = ledger.row(db, "samples", sample_id)
    task = json.loads(ledger.row(db, "tasks", task_id)["payload"])
    if task["schema_version"] != "1.1" or sample["task_id"] != task_id:
        raise ControlError("development registration requires its own V1.1 task and sample")
    subject_id = "str-" + experiment_id.removeprefix("exp-")
    prior = db.execute("SELECT sha256,body FROM records WHERE id=?", (experiment_id,)).fetchone()
    source_sha = hashlib.sha256(base64.b64decode(code_base64, validate=True)).hexdigest()
    config_sha = hashlib.sha256(base64.b64decode(config_base64, validate=True)).hexdigest()
    if prior:
        _, experiment = ledger.record(db, experiment_id, "experiment", task_id=task_id)
        if (experiment["code_version"], experiment["config_version"]) != (source_sha, config_sha):
            raise ControlError("experiment ID already binds different inputs")
        result = service.reserve(
            db, actor, task_id, experiment_id, [experiment_id],
            development.RECIPE, development.SCOPE, resources, sample_id,
        )
        return {"experiment_id": experiment_id, "subject_id": subject_id, **result}

    at = now()
    shared = {
        "task_id": task_id, "parent_id": None, "linked_ids": [], "schema_version": "1.1",
        "protocol_version": "1.1", "created_at": at, "updated_at": at, "evidence": [],
        "status": "REGISTERED", "reason": "Authorized development evaluation", "changes": [],
        "code_version": source_sha, "config_version": config_sha,
    }
    strategy = dict(shared, kind="strategy", id=subject_id, engine="SUPERMIND_NATIVE", factor_ids=[])
    experiment = dict(
        shared, kind="experiment", id=experiment_id, subject_id=subject_id,
        hypothesis_ids=[], attempt_type="CANDIDATE", batch_id=None, iteration_depth=0,
        sample={"purpose": "DEVELOPMENT", "version": sample["version"],
                "window": {"start": sample["start_date"], "end": sample["end_date"]}},
    )
    db.execute("SAVEPOINT development_inputs")
    for name, raw in (("code", code_base64), ("config", config_base64)):
        service.upload(db, actor, task_id, raw, name, "RESEARCH")
    outcome = service.register_batch(db, actor, task_id, [strategy, experiment], {
        "request_id": experiment_id, "recipe": development.RECIPE, "scope": development.SCOPE,
        "sample_id": sample_id, "resources": resources,
    })
    if outcome["status"] == "STOP":
        db.execute("ROLLBACK TO development_inputs")
        db.execute("RELEASE development_inputs")
        resource = outcome["resource"]
        return service.stop_if_exhausted(db, actor, task_id, resource, ledger.resource_state(db, task_id, resource)) | {
            "reason": "request including registered input artifacts exceeded the local task allowance",
        }
    db.execute("RELEASE development_inputs")
    return {"experiment_id": experiment_id, "subject_id": subject_id, **outcome["reservation"]}


def handoff(service, db, actor, attempt_id, candidate_id):
    attempt = ledger.row(db, "attempts", attempt_id)
    task_id = attempt["task_id"]
    service.permitted(db, actor, task_id, "RESEARCH")
    if not service.real_development_ledger or attempt["actor"] != actor["id"]:
        raise ControlError("development handoff requires the executing research identity")
    identifier(candidate_id)
    observed = service.development_receipt(db, attempt)
    if observed is None or service.execution_state(db, attempt_id) != "SUCCEEDED" or not observed["provider_run_id"]:
        raise ControlError("development handoff requires a completed original native backtest")
    stored = db.execute(
        "SELECT payload FROM events WHERE action='SUPERMIND_DEVELOPMENT_MANIFEST' AND entity=?",
        (attempt_id,),
    ).fetchone()
    manifest = json.loads(stored["payload"])
    runs = dict(db.execute(
        "SELECT json_extract(payload,'$.file'),json_extract(payload,'$.artifact_id') FROM events "
        "WHERE action='RUN_FILE' AND entity=?", (attempt_id,),
    ))
    essential = {"回测报告.md", "净值曲线.csv", "交易记录.csv"}
    if not essential <= runs.keys():
        raise ControlError("development handoff requires original report, NAV and trade exports")
    idempotent = db.execute(
        "SELECT payload FROM events WHERE action='DEVELOPMENT_HANDOFF' AND entity=?", (candidate_id,)
    ).fetchone()
    if idempotent:
        previous = json.loads(idempotent["payload"])
        if previous["attempt_id"] != attempt_id:
            raise ControlError("candidate already binds another attempt")
        return previous
    _, experiment = ledger.record(db, manifest["experiment"], "experiment", task_id=task_id)
    experiments, results, complete = service.task_history(db, task_id)
    if not complete:
        raise ControlError("record every development outcome before candidate handoff")
    task = json.loads(ledger.row(db, "tasks", task_id)["payload"])
    data = service.store_artifact(db, actor, task_id, canonical(manifest["scope"]).encode(), "RESEARCH", "data")
    files = [
        {"role": "CODE", "path": "strategy.py", "artifact_id": manifest["objects"]["code"]["id"]},
        {"role": "CONFIG", "path": "parameters.json", "artifact_id": manifest["objects"]["config"]["id"]},
        {"role": "DATA_DECLARATION", "path": "development-scope.json", "artifact_id": data["artifact_id"]},
    ]
    files.extend(
        {"role": "NATIVE_BACKTEST", "path": f"native/{name}", "artifact_id": runs[name]}
        for name in sorted(runs.keys() & development.EXPORTS)
    )
    at = now()
    common = {
        "task_id": task_id, "schema_version": "1.0", "protocol_version": "1.0",
        "created_at": at, "updated_at": at, "linked_ids": [], "changes": [],
        "code_version": experiment["code_version"], "config_version": experiment["config_version"],
        "experiment_ids": sorted(experiments), "result_ids": sorted(results),
        "native_backtest_ids": [observed["provider_run_id"]],
        "evidence": [{"ref": f"ledger://attempt/{attempt_id}",
                      "description": "Broker-captured native development originals", "sha256": None}],
    }
    subject = experiment["subject_id"]
    prior = db.execute(
        "SELECT candidate_id,version FROM freezes WHERE subject_id=? ORDER BY version DESC LIMIT 1", (subject,),
    ).fetchone()
    frozen = service.freeze(db, actor, dict(
        common, kind="candidate", id=candidate_id, parent_id=subject, status="DRAFT",
        subject_id=subject, reason="Development evidence ready for independent review",
        candidate_version=prior["version"] + 1 if prior else 1,
        supersedes_id=prior["candidate_id"] if prior else None, frozen_at=None,
        file_manifest=[], data_declaration=canonical(manifest["scope"]),
    ), files)
    if frozen.get("status") == "STOP":
        return frozen
    submission = service.submit(db, actor, dict(
        common, kind="audit_submission", id=identifier("audsub-" + candidate_id.removeprefix("cand-")),
        status="SUBMITTED", parent_id=candidate_id, reason="Independent development review required",
        candidate_id=candidate_id, audited_subject_type="STRATEGY",
        sample_exposure="Development runs are recorded in the frozen ledger history",
        final_test_definition_ref=task["sample_policy"]["final_test"]["definition_ref"],
        limitations=["Development evidence only"], policy_ref="Audit_Policy_V1.1",
        submitted_at=at, submitter_role="RESEARCH", independent_review_required=True,
    ))
    result = {"attempt_id": attempt_id, **frozen, **submission, "freeze_sha256": frozen["sha256"]}
    ledger.event(db, actor["id"], "DEVELOPMENT_HANDOFF", candidate_id, result)
    return result
