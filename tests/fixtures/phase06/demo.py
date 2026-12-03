"""Test-only data and operations for the isolated Phase 06 technical lab."""

from datetime import date, timedelta
from pathlib import Path
import base64
import json
import random

from control import ledger
from control.canonical import canonical
from control.service import Service
from scripts.validate_research_contract import read_record

COMMANDER, RESEARCH, AUDIT = 4100, 4200, 4300
TASK = "task-phase06-synthetic"
SAMPLE = "sample-phase06-development"
EXPIRES = "2099-01-01T00:00:00Z"
ROOT = Path(__file__).resolve().parents[3]


def payload(kind):
    return read_record(ROOT / f"tasks/templates/{kind}.template.yaml")


def upload(service, uid, raw, purpose, visibility):
    return service.call(
        uid,
        "upload",
        {
            "task_id": TASK,
            "body_base64": base64.b64encode(raw).decode(),
            "visibility": visibility,
            "purpose": purpose,
        },
    )


def create(root, *, effect=False, seed=62405):
    root.mkdir(mode=0o700)
    ledger.initialize(
        root / "ledger.sqlite3",
        "test",
        [
            ("commander", COMMANDER, "COMMANDER"),
            ("research", RESEARCH, "RESEARCH"),
            ("auditor", AUDIT, "AUDIT"),
        ],
    )
    svc = Service(root)
    task = payload("research_task")
    task.update(id=TASK, task_id=TASK, schema_version="1.1", protocol_version="1.1")
    for key in ("iteration_depth", "hypotheses"):
        task["budget"]["limits"].pop(key)
    task["budget"]["limits"].update(candidates=12, freezes=3)
    svc.call(
        COMMANDER,
        "create_task",
        {
            "payload": task,
            "approval_ref": "phase06 synthetic technical study",
            "extensions": {"data_units": 5000, "storage_bytes": 1048576},
        },
    )
    for subject, action, scope in (
        ("research", "RESEARCH", "*"),
        ("research", "EXECUTE_DYNAMIC_TEST", "synthetic"),
        ("auditor", "AUDIT", "*"),
    ):
        svc.call(
            COMMANDER,
            "grant",
            {
                "task_id": TASK,
                "subject": subject,
                "action": action,
                "scope": scope,
                "expires_at": EXPIRES,
                "why": "test-only technical lab",
            },
        )
    rng = random.Random(seed)
    rows = []
    for offset in range(30):
        day = date(2000, 1, 1) + timedelta(days=offset)
        for security in range(12):
            a, b = rng.gauss(0, 1), rng.gauss(0, 1)
            rows.append(
                {
                    "date": day.isoformat(),
                    "feature_available_on": day.isoformat(),
                    "label_end": (day + timedelta(days=1)).isoformat(),
                    "security_id": f"S{security:02}",
                    "feature_a": a,
                    "feature_b": b,
                    "return_next": rng.gauss(0, 0.015) + (0.008 * b if effect else 0),
                }
            )
    sample = upload(
        svc, COMMANDER, canonical(rows).encode(), "phase06-lab-data", "CONTROL"
    )
    svc.call(
        COMMANDER,
        "register_sample",
        {
            "task_id": TASK,
            "sample_id": SAMPLE,
            "dataset_identity": "synthetic-developed-phase06",
            "version": "sim-dev-v1",
            "kind": "DEVELOPMENT",
            "start_date": "2000-01-01",
            "end_date": "2000-06-30",
            "artifact_id": sample["artifact_id"],
        },
    )
    return svc


def prepare(service, key, code, config=None):
    config = {} if config is None else config
    refs = {
        "code": upload(service, RESEARCH, code.encode(), "code", "RESEARCH"),
        "config": upload(
            service, RESEARCH, canonical(config).encode(), "config", "RESEARCH"
        ),
    }
    fields = {
        "task_id": TASK,
        "schema_version": "1.1",
        "protocol_version": "1.1",
        "code_version": refs["code"]["sha256"],
        "config_version": refs["config"]["sha256"],
    }
    obj = payload("strategy")
    obj.update(
        fields,
        id=f"str-{key}",
        parent_id=None,
        linked_ids=[],
        factor_ids=[],
        status="REGISTERED",
        reason="synthetic research object",
    )
    obj = {
        k: obj[k]
        for k in (
            *fields,
            "id",
            "kind",
            "parent_id",
            "linked_ids",
            "created_at",
            "updated_at",
            "evidence",
            "status",
            "reason",
            "changes",
            "factor_ids",
            "engine",
        )
    }
    exp = payload("experiment")
    exp.update(
        fields,
        id=f"exp-{key}",
        subject_id=obj["id"],
        hypothesis_ids=[],
        status="REGISTERED",
        parent_id=None,
        reason="synthetic development evaluation",
    )
    for optional in (
        "baseline",
        "comparison_plan",
        "falsification_criterion",
        "estimated_resources",
    ):
        exp.pop(optional)
    return obj, exp, refs


def reserve(service, key, data):
    records = [record for obj, exp, _ in data for record in (obj, exp)]
    return service.call(
        RESEARCH,
        "register_batch",
        {
            "task_id": TASK,
            "records": records,
            "reservation": {
                "request_id": f"request-{key}",
                "recipe": "LOCAL_DYNAMIC",
                "scope": "synthetic",
                "sample_id": SAMPLE,
                "resources": {
                    "remote_runs": 0,
                    "backtests": 0,
                    "compute_seconds": 5,
                    "fees_minor": 0,
                    "data_units": 360 * len(data),
                    "storage_bytes": 8192 * len(data),
                },
            },
        },
    )["reservation"]["attempt_id"]


def evaluation_output(service, run, exp_id):
    artifact = run["artifacts"][f"{exp_id}.json"]
    item = service.call(
        RESEARCH, "read_artifact", {"task_id": TASK, "artifact_id": artifact}
    )
    return json.loads(base64.b64decode(item["body_base64"]))


def handoff(service, label):
    experiment_id = f"exp-{label}"
    with ledger.transaction(service.db, write=False) as db:
        _, experiment = ledger.record(db, experiment_id, "experiment", task_id=TASK)
        experiments, results, complete = service.task_history(db, TASK)
        evaluation = db.execute(
            "SELECT payload FROM events WHERE action='DYNAMIC_EVALUATION' AND entity=?",
            (experiment_id,),
        ).fetchone()
        if not complete or not evaluation:
            raise ValueError(
                "all experiment outcomes and the chosen evaluation are required"
            )
        raw = json.loads(evaluation["payload"])
        refs = {}
        for field in ("code", "config"):
            refs[field] = db.execute(
                "SELECT id FROM artifacts WHERE task_id=? AND purpose=? AND sha256=?",
                (TASK, field, experiment[f"{field}_version"]),
            ).fetchone()["id"]
    data = upload(
        service, RESEARCH, b'{"scope":"synthetic development only"}', "data", "RESEARCH"
    )
    files = [
        {"role": role, "path": path, "artifact_id": ref}
        for role, path, ref in (
            ("CODE", "evaluation.js", refs["code"]),
            ("CONFIG", "config.json", refs["config"]),
            ("DATA_DECLARATION", "data.json", data["artifact_id"]),
            ("OTHER", "evaluation.json", raw["artifact_id"]),
        )
    ]
    candidate = payload("candidate")
    candidate.update(
        id=f"cand-{label}",
        task_id=TASK,
        subject_id=experiment["subject_id"],
        parent_id=experiment["subject_id"],
        status="DRAFT",
        frozen_at=None,
        evidence_scope="LOCAL_TECHNICAL",
        experiment_ids=sorted(experiments),
        result_ids=sorted(results),
        native_backtest_ids=[],
        code_version=experiment["code_version"],
        config_version=experiment["config_version"],
    )
    frozen = service.call(RESEARCH, "freeze", {"payload": candidate, "files": files})
    submission = payload("audit_submission")
    submission.update(
        task_id=TASK, parent_id=candidate["id"], candidate_id=candidate["id"]
    )
    submission["sample_exposure"] = "Synthetic development sample read; validation and final samples not read"
    for field in (
        "experiment_ids",
        "result_ids",
        "native_backtest_ids",
        "code_version",
        "config_version",
        "evidence_scope",
    ):
        submission[field] = candidate[field]
    submitted = service.call(RESEARCH, "submit", {"payload": submission})
    return {"freeze": frozen, "submission": submitted}


def cli():
    import argparse

    parser = argparse.ArgumentParser(
        description="Synthetic technical lab; no provider calls."
    )
    commands = parser.add_subparsers(dest="operation", required=True)
    for name in ("init", "evaluate", "note", "status", "handoff", "close"):
        command = commands.add_parser(name)
        command.add_argument("root", type=Path)
        if name == "init":
            command.add_argument("--effect", action="store_true")
        if name == "evaluate":
            command.add_argument("label")
            command.add_argument("source", type=Path)
        if name == "note":
            command.add_argument("label")
            command.add_argument(
                "conclusion", choices=["SUPPORTED", "NOT_SUPPORTED", "INCONCLUSIVE"]
            )
            command.add_argument("feedback")
        if name == "handoff":
            command.add_argument("label")
    args = parser.parse_args()
    if args.operation == "init":
        create(args.root, effect=args.effect)
        print(json.dumps({"state": "READY", "task": TASK, "sample_id": SAMPLE}))
        return
    svc = Service(args.root)
    if svc.namespace != "test":
        parser.error("the lab accepts only a test ledger")
    if args.operation == "evaluate":
        obj, exp, refs = prepare(svc, args.label, args.source.read_text())
        attempt = reserve(svc, args.label, [(obj, exp, refs)])
        result = svc.call(RESEARCH, "dispatch", {"attempt_id": attempt})
        output = (
            evaluation_output(svc, result, exp["id"])
            if result.get("evaluations")
            else None
        )
        value = {"run": result, "experiment_id": exp["id"], "evidence": output}
    elif args.operation == "note":
        value = svc.call(
            RESEARCH,
            "record_experiment_outcome",
            {
                "task_id": TASK,
                "experiment_id": f"exp-{args.label}",
                "feedback": args.feedback,
                "conclusion": args.conclusion,
            },
        )
    elif args.operation == "close":
        value = svc.call(
            RESEARCH,
            "close_research",
            {"task_id": TASK, "why": "technical study complete"},
        )
    elif args.operation == "handoff":
        value = handoff(svc, args.label)
    else:
        value = svc.call(RESEARCH, "status", {"task_id": TASK})
    print(json.dumps(value, ensure_ascii=False))


if __name__ == "__main__":
    cli()
