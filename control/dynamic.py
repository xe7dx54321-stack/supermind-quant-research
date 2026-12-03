"""Immutable input binding and execution of the local synthetic research capability."""

from datetime import date
from importlib.metadata import version
import json
import math
from pathlib import Path
import re
import subprocess
import sys
import time

from control import ledger, store
from control.canonical import ControlError, canonical, digest, file_digest

RECIPE = "LOCAL_DYNAMIC"
SCOPE = "synthetic"
ACTION = "EXECUTE_DYNAMIC_TEST"
WORKER = Path(__file__).with_name("dynamic_worker.py")
MAX_EXPERIMENTS = 16
MAX_ROWS = 2000
MAX_INPUT = 128 * 1024
WORKER_VERSION = "quickjs-1.19.4"


def read_object(service, db, artifact_id, task_id, *, maximum=MAX_INPUT):
    item = service.artifact(db, artifact_id, task_id)
    if item["size"] > maximum:
        raise ControlError("local execution input exceeds the bounded worker interface")
    path = store.path_for(service.objects, item["sha256"])
    return item, path.read_bytes()


def sample_rows(raw, sample):
    rows = json.loads(raw)
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ControlError("expected a bounded synthetic data table")
    keys = set()
    for row in rows:
        day = date.fromisoformat(row["date"])
        available = date.fromisoformat(row["feature_available_on"])
        end = date.fromisoformat(row["label_end"])
        security = row["security_id"]
        if not isinstance(security, str) or not re.fullmatch(
            r"[a-zA-Z0-9_-]{1,32}", security
        ):
            raise ControlError("invalid synthetic security identifier")
        key = (day, security)
        if not (
            sample["start_date"]
            <= day.isoformat()
            < end.isoformat()
            <= sample["end_date"]
            and available <= day
            and key not in keys
        ):
            raise ControlError(
                "sample rows violate versioned window, availability or row identity"
            )
        keys.add(key)
    canonical(rows)
    return rows


def manifest(service, db, actor, task_id, sample_id, experiment_ids, amounts):
    if service.namespace != "test":
        raise ControlError(
            "dynamic provider execution awaits verified independent permissions"
        )
    auth = service.permitted(db, actor, task_id, ACTION, SCOPE)
    if not 1 <= len(experiment_ids) <= MAX_EXPERIMENTS:
        raise ControlError("expected 1 to 16 distinct dynamic evaluations")
    sample = ledger.row(db, "samples", sample_id)
    if (
        sample["task_id"] != task_id
        or sample["kind"] not in {"DEVELOPMENT", "VALIDATION"}
        or not sample["dataset_identity"].startswith("synthetic-")
    ):
        raise ControlError(
            "dynamic input requires an authorized synthetic development or validation sample"
        )
    item, raw = read_object(service, db, sample["artifact_id"], task_id)
    if (
        item["visibility"] != "CONTROL"
        or ledger.row(db, "actors", item["owner"])["role"] != "COMMANDER"
    ):
        raise ControlError("dynamic sample must be custodian supplied")
    # Same source/dates or same bytes as any sealed sample cannot be read by this path.
    if db.execute(
        "SELECT 1 FROM samples s JOIN artifacts a ON a.id=s.artifact_id "
        "WHERE s.kind='FINAL_TEST' AND (a.sha256=? OR "
        "(s.dataset_identity=? AND s.start_date<=? AND s.end_date>=?)) LIMIT 1",
        (
            item["sha256"],
            sample["dataset_identity"],
            sample["end_date"],
            sample["start_date"],
        ),
    ).fetchone():
        raise ControlError("registered dynamic sample overlaps a sealed final sample")
    rows = sample_rows(raw, sample)
    expected = {
        "purpose": sample["kind"],
        "version": sample["version"],
        "window": {"start": sample["start_date"], "end": sample["end_date"]},
    }
    experiments = {}
    symbols = sorted({row["security_id"] for row in rows})
    for exp in sorted(experiment_ids):
        rec, spec = ledger.record(db, exp, "experiment", task_id=task_id)
        if spec["schema_version"] != "1.1" or spec["sample"] != expected:
            raise ControlError(
                "dynamic evaluation must bind the exact V1.1 authorized sample"
            )
        compiled = {"experiment_sha256": rec["sha256"]}
        for purpose in ("code", "config"):
            artifact = db.execute(
                "SELECT id FROM artifacts WHERE task_id=? AND owner=? "
                "AND visibility='RESEARCH' AND purpose=? AND sha256=? ORDER BY id LIMIT 1",
                (task_id, actor["id"], purpose, spec[f"{purpose}_version"]),
            ).fetchone()
            if artifact is None:
                raise ControlError(
                    "dynamic code and config must be uploaded to the task"
                )
            source, data = read_object(service, db, artifact["id"], task_id)
            compiled[purpose] = {
                "artifact_id": source["id"],
                "sha256": source["sha256"],
            }
            text = data.decode("utf-8")
            if purpose == "config" and not isinstance(json.loads(text), dict):
                raise ControlError("dynamic evaluation config must be a JSON object")
        experiments[exp] = compiled

    if (
        amounts["data_units"] < len(rows) * len(experiments)
        or amounts["storage_bytes"] < 2048 * len(experiments)
        or amounts["compute_seconds"] < 2
        or any(amounts[key] != 0 for key in ("remote_runs", "backtests", "fees_minor"))
    ):
        raise ControlError(
            "dynamic local reservation must cover the actual data window and worker limits"
        )
    return {
        "worker": WORKER_VERSION,
        "worker_sha256": file_digest(WORKER),
        "task_id": task_id,
        "authorization_id": auth["id"],
        "sample_id": sample_id,
        "sample_sha256": item["sha256"],
        "sample_version": sample["version"],
        "window": expected["window"],
        "security_ids": symbols,
        "row_count": len(rows),
        "experiments": experiments,
        "search_coverage": "DECLARED_EVALUATIONS_ONLY",
    }


def load_job(service, db, actor, attempt, reserved):
    entry = db.execute(
        "SELECT payload FROM events WHERE action='DYNAMIC_MANIFEST' AND entity=?",
        (attempt["id"],),
    ).fetchone()
    if not entry:
        raise ControlError("dynamic attempt has no immutable execution manifest")
    old = json.loads(entry["payload"])
    current = manifest(
        service,
        db,
        actor,
        attempt["task_id"],
        old["sample_id"],
        list(old["experiments"]),
        reserved,
    )
    if old != current or version("quickjs") != WORKER_VERSION.removeprefix("quickjs-"):
        raise ControlError(
            "dynamic code, scope, worker or authorization changed before dispatch"
        )
    sample = ledger.row(db, "samples", old["sample_id"])
    _, raw = read_object(service, db, sample["artifact_id"], attempt["task_id"])
    evaluations = []
    for key, prepared in old["experiments"].items():
        _, code = read_object(
            service, db, prepared["code"]["artifact_id"], attempt["task_id"]
        )
        _, config = read_object(
            service, db, prepared["config"]["artifact_id"], attempt["task_id"]
        )
        evaluations.append(
            {"experiment_id": key, "code": code.decode(), "config": json.loads(config)}
        )
    return (
        sample,
        old,
        {
            "rows": sample_rows(raw, sample),
            "experiments": evaluations,
            "cpu_seconds": min(
                1.0, reserved["compute_seconds"] / (2 * len(evaluations))
            ),
            "max_bytes": min(
                65536, reserved["storage_bytes"] // len(evaluations) - 1024
            ),
        },
    )


def execute(job, locked, reserved):
    started = time.monotonic()
    evidence = {}
    outcomes = {}
    try:
        worker = subprocess.run(
            [sys.executable, "-I", str(WORKER)],
            input=canonical(job).encode(),
            env={},
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=reserved["compute_seconds"],
            check=False,
        )
        if worker.returncode:
            raise ControlError("synthetic worker did not report settlement")
        result = json.loads(worker.stdout)
        if result["worker"] != WORKER_VERSION or set(result["evaluations"]) != set(
            locked["experiments"]
        ):
            raise ControlError("unmatched dynamic worker outputs")
        for experiment, row in result["evaluations"].items():
            if row["status"] not in {"SUCCEEDED", "FAILED"}:
                raise ControlError("invalid dynamic evaluation status")
            evidence[f"{experiment}.json"] = canonical(
                {
                    "experiment_id": experiment,
                    "manifest_sha256": digest(locked),
                    "namespace": "LOCAL_SYNTHETIC",
                    "search_coverage": "DECLARED_EVALUATIONS_ONLY",
                    "worker": result["worker"],
                    **row,
                }
            ).encode()
            outcomes[experiment] = row["status"]
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return (
            "UNKNOWN",
            {"dynamic-worker.json": b'{"state":"UNKNOWN","scope":"LOCAL_SYNTHETIC"}'},
            reserved,
            {},
        )

    elapsed = max(1, math.ceil(time.monotonic() - started))
    measured = {
        **reserved,
        "compute_seconds": elapsed,
        "data_units": locked["row_count"] * len(outcomes),
        "storage_bytes": sum(map(len, evidence.values())),
    }
    state = (
        "SUCCEEDED" if all(s == "SUCCEEDED" for s in outcomes.values()) else "FAILED"
    )
    return state, evidence, measured, outcomes
