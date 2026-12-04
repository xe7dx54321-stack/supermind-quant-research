"""Brokered research state, intentions, resources and custody."""

import base64
import binascii
from functools import partial
import json
import os
import pwd
import uuid
from decimal import Decimal
from pathlib import Path
import sqlite3

from audit.contracts_v11 import check_record
from control import admission, confirmation_executor, confirmation_registry, development_audit, development_workflow, dynamic, ledger, qualification, store, supermind_development as development
from control.canonical import (
    ControlError,
    canonical,
    digest,
    file_digest,
    identifier,
    now,
    timestamp,
)
from control.contracts import checked
from control.remote import EXPORTS

ROOT = Path(__file__).resolve().parents[1]
ACTIONS = {
    "RESEARCH": "RESEARCH",
    "AUDIT": "AUDIT",
    "FINAL_EXECUTION": "AUDIT",
    "FINAL_DISCLOSE": "AUDIT",
    "EXECUTE_REVIEWED_NATIVE": "RESEARCH",
    "ADMIT_TEST": "COMMANDER",
    dynamic.ACTION: "RESEARCH",
    development.ACTION: "RESEARCH",
}
RESOURCE_COLUMNS = (
    "hypotheses",
    "candidates",
    "remote_runs",
    "backtests",
    "compute_seconds",
    "fees_minor",
    "data_units",
    "storage_bytes",
    "freezes",
)
REMOTE_RESOURCES = (
    "remote_runs",
    "backtests",
    "compute_seconds",
    "fees_minor",
    "data_units",
    "storage_bytes",
)
RESEARCH_KINDS = (
    "hypothesis",
    "factor",
    "experiment",
    "experiment_result",
    "research_decision",
    "strategy",
    "portfolio",
)
TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
READ_ONLY = {
    "checkpoint", "status", "qualification_status", "mean_confirmation_status",
    "pending_development_audits", "development_audit_status",
}
SCOPES = {
    "SIMULATED": "synthetic",
    dynamic.RECIPE: dynamic.SCOPE,
    development.RECIPE: development.SCOPE,
    "NATIVE_SMOKE_FIXED": "stock:000001.SZ:2023-01-03:2023-02-10",
}


def reason(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ControlError("a bounded change reason is required")
    return value


def quantities(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields):
        raise ControlError("declare every required resource exactly once")
    if any(type(n) is not int or n < 0 or n > 10**14 for n in value.values()):
        raise ControlError("resources require bounded nonnegative integer counts")
    return value


def new_id(prefix):
    return f"{prefix}-{uuid.uuid4().hex}"


class Service:
    """Kernel-authenticated callers are mapped to a distinct configured role by UID."""

    def __init__(self, state_root, *, supermind_development_workspace=None):
        self.root = Path(state_root).resolve()
        self.db = self.root / "ledger.sqlite3"
        self.objects = self.root / "objects"
        with ledger.transaction(self.db, write=False) as db:
            self.namespace = db.execute(
                "SELECT value FROM metadata WHERE key='namespace'"
            ).fetchone()[0]
            actors = db.execute("SELECT uid,role FROM actors").fetchall()
        self.supermind_development_workspace = self.development_profile(
            supermind_development_workspace
        )
        private_peers = (
            all(a["uid"] != os.getuid() and a["uid"] != 0 for a in actors)
            and {a["role"] for a in actors} == {"COMMANDER", "RESEARCH", "AUDIT"}
            and self.root.stat().st_uid == os.getuid()
            and self.db.stat().st_uid == os.getuid()
            and self.root.stat().st_mode & 0o077 == 0
            and self.db.stat().st_mode & 0o077 == 0
        )
        self.control_boundary_ready = private_peers and self.namespace == "production"
        self.development_peer_boundary_ready = (
            self.real_development_ledger and private_peers
            and {a["uid"] for a in actors} <= {entry.pw_uid for entry in pwd.getpwall()}
        )
        if self.namespace == "production" and not self.control_boundary_ready:
            raise ControlError(
                "production requires distinct non-root peer UIDs and broker-private custody"
            )

    def development_profile(self, workspace):
        if workspace is not None:
            workspace = development.workspace_name(workspace)
            if self.namespace != "test" or self.root.stat().st_mode & 0o077:
                raise ControlError("real development requires a private technical test ledger")
        with ledger.transaction(self.db, write=workspace is not None) as db:
            profile = db.execute(
                "SELECT value FROM metadata WHERE key='supermind_development_workspace'"
            ).fetchone()
            if profile:
                if workspace is not None and workspace != profile["value"]:
                    raise ControlError("registered development workspace cannot be changed")
                self.real_development_ledger = True
                return workspace
            self.real_development_ledger = workspace is not None
            if workspace is not None:
                ledger.require_active(db, self.db)
                if db.execute("SELECT 1 FROM tasks LIMIT 1").fetchone():
                    raise ControlError("enable real development only on a fresh test ledger")
                db.execute(
                    "INSERT INTO metadata VALUES ('supermind_development_workspace', ?)",
                    (workspace,),
                )
            return workspace

    def call(self, uid, operation, arguments):
        if operation == "dispatch":
            return self.dispatch(uid, **arguments)
        methods = {
            "create_task": self.create_task,
            "grant": self.grant,
            "revoke": self.revoke,
            "adjust_budget": self.adjust_budget,
            "resume_research": self.resume_research,
            "verify_retry_repair": self.verify_retry_repair,
            "register": self.register,
            "register_batch": self.register_batch,
            "record_experiment_outcome": self.record_experiment_outcome,
            "register_development": partial(development_workflow.register, self),
            "handoff_development": partial(development_workflow.handoff, self),
            "lock_development_audit": partial(development_audit.lock, self),
            "finish_development_audit": partial(development_audit.finish, self),
            "pending_development_audits": partial(development_audit.pending, self),
            "development_audit_status": partial(development_audit.status, self),
            "reserve": self.reserve,
            "cancel": self.cancel,
            "reconcile": self.reconcile,
            "upload": self.upload,
            "read_artifact": self.read_artifact,
            "freeze": self.freeze,
            "submit": self.submit,
            "register_sample": self.register_sample,
            "access_sample": self.access_sample,
            "lock_plan": self.lock_plan,
            "execute_final": self.execute_final,
            "disclose": self.disclose,
            "record_finding": self.record_finding,
            "test_method": self.test_method,
            "admit": self.admit,
            "status": self.status,
            "checkpoint": self.checkpoint,
            "recover_attempt": self.recover_attempt,
            "close_audit": self.close_audit,
            "audit_package": self.audit_package,
            "record_sample_exposure": self.record_sample_exposure,
            "close_research": self.close_research,
            "qualification_status": self.qualification_status,
            "invalidate_qualification": self.invalidate_qualification,
            "register_confirmation_campaign": self.register_confirmation_campaign,
            "reserve_confirmation_family": self.reserve_confirmation_family,
            "register_confirmation_holm": self.register_confirmation_holm,
            "bind_research_objectives": self.bind_research_objectives,
            "lock_mean_confirmation": partial(confirmation_executor.lock, self),
            "execute_mean_confirmation": partial(confirmation_executor.execute, self),
            "mean_confirmation_status": partial(confirmation_executor.status, self),
        }
        if operation not in methods or not isinstance(arguments, dict):
            raise ControlError("unknown broker operation")
        identity = None
        write = operation not in READ_ONLY
        try:
            with ledger.transaction(self.db, write=write) as db:
                if write:
                    ledger.require_active(db, self.db)
                identity = self.actor(db, uid)
                return methods[operation](db, identity, **arguments)
        except (
            ControlError,
            sqlite3.IntegrityError,
            TypeError,
            ValueError,
            KeyError,
        ) as exc:
            if identity and write:
                with ledger.transaction(self.db) as db:
                    try:
                        ledger.require_active(db, self.db)
                    except ControlError:
                        pass  # A concurrent custody cutover has frozen the journal.
                    else:
                        ledger.event(
                            db,
                            identity["id"],
                            "DENIED",
                            "broker",
                            {"operation": operation, "error": type(exc).__name__},
                        )
            if isinstance(exc, ControlError):
                raise
            raise ControlError(
                f"broker rejected malformed or conflicting {operation} input"
            ) from exc

    @staticmethod
    def actor(db, uid):
        found = db.execute("SELECT * FROM actors WHERE uid=?", (uid,)).fetchone()
        if not found:
            raise ControlError("peer UID is not provisioned")
        return found

    @staticmethod
    def role(actor, role):
        if actor["role"] != role:
            raise ControlError(f"{role} role required")

    def permitted(self, db, actor, task_id, action, scope=None):
        self.role(actor, ACTIONS[action])
        rows = db.execute(
            "SELECT * FROM authorizations WHERE actor=? AND task_id=? AND action=? ORDER BY created_at DESC",
            (actor["id"], task_id, action),
        ).fetchall()
        for item in rows:
            if item["scope"] not in {"*", scope} and scope is not None:
                continue
            if scope is None and item["scope"] != "*":
                continue
            if timestamp(item["expires_at"]) <= timestamp(now()):
                continue
            if not db.execute(
                "SELECT 1 FROM revocations WHERE authorization_id=?", (item["id"],)
            ).fetchone():
                return item
        raise ControlError("active task/role/scope authorization required")

    def create_task(self, db, actor, payload, *, extensions, approval_ref):
        self.role(actor, "COMMANDER")
        checked(payload, "research_task")
        if payload["status"] != "READY":
            raise ControlError("task must be defined and READY")
        task = identifier(payload["id"])
        for previous in db.execute("SELECT id,payload FROM tasks"):
            old = json.loads(previous["payload"])
            if (
                ledger.state(db, "task", previous["id"]) == "STOPPED"
                and old["scope"] == payload["scope"]
                and all(
                    old["sample_policy"][key]["window"]
                    == payload["sample_policy"][key]["window"]
                    for key in ("development", "validation")
                )
            ):
                raise ControlError(
                    "equivalent stopped research must be resumed under its original task"
                )
        budget = payload["budget"]["limits"]
        fee = Decimal(str(budget["cost"])) * 100
        if fee != fee.to_integral_value():
            raise ControlError("fee cap must use exact minor units")
        if payload["budget"]["currency"] != "CNY":
            raise ControlError("current broker supports CNY fee accounting")
        counts = {
            key: budget[key]
            for key in (
                "candidates",
                "remote_runs",
                "backtests",
                "compute_seconds",
                "freezes",
            )
        }
        counts.update(quantities(extensions, ("data_units", "storage_bytes")))
        counts["fees_minor"] = int(fee)
        quantities(counts, set(RESOURCE_COLUMNS) - {"hypotheses"})
        if "hypotheses" in budget:
            counts.update(
                quantities({"hypotheses": budget["hypotheses"]}, ("hypotheses",))
            )
        db.execute(
            "INSERT INTO tasks VALUES (?,?,?,?)",
            (task, now(), canonical(payload), digest(payload)),
        )
        for key, value in counts.items():
            db.execute(
                "INSERT INTO limits(task_id,resource,new_limit,approval,reason,created_at) VALUES(?,?,?,?,?,?)",
                (
                    task,
                    key,
                    value,
                    reason(approval_ref),
                    "initial authorized budget",
                    now(),
                ),
            )
        ledger.transition(
            db, actor["id"], "task", task, None, "ACTIVE", "approved task"
        )
        ledger.event(
            db,
            actor["id"],
            "TASK_REGISTERED",
            task,
            {"sha256": digest(payload), "approval_ref": approval_ref},
        )
        return {"task_id": task}

    def grant(self, db, actor, task_id, subject, action, scope, expires_at, why):
        self.role(actor, "COMMANDER")
        ledger.row(db, "tasks", task_id)
        recipient = ledger.row(db, "actors", subject)
        if (
            ACTIONS.get(action) != recipient["role"]
            or not isinstance(scope, str)
            or not scope
        ):
            raise ControlError("action does not match recipient role or valid scope")
        if (
            action
            in {
                "FINAL_EXECUTION",
                "FINAL_DISCLOSE",
                "EXECUTE_REVIEWED_NATIVE",
                "ADMIT_TEST",
                dynamic.ACTION,
                development.ACTION,
            }
            and scope == "*"
        ):
            raise ControlError("sensitive permissions require an exact scope")
        if action in {"ADMIT_TEST", dynamic.ACTION} and self.namespace != "test":
            raise ControlError("test release cannot apply to production")
        if action == development.ACTION and (
            self.supermind_development_workspace is None or scope != development.SCOPE
        ):
            raise ControlError("real development grant requires the explicit test broker")
        if self.real_development_ledger and action in {
            "ADMIT_TEST", "FINAL_EXECUTION", "FINAL_DISCLOSE", dynamic.ACTION,
        }:
            raise ControlError("real development has no sample release or admission authorization")
        end = timestamp(expires_at)
        if end <= timestamp(now()):
            raise ControlError("authorization expires before use")
        key = new_id("auth")
        db.execute(
            "INSERT INTO authorizations VALUES(?,?,?,?,?,?,?,?,?)",
            (
                key,
                subject,
                task_id,
                actor["id"],
                action,
                scope,
                now(),
                end.isoformat(),
                reason(why),
            ),
        )
        ledger.event(
            db,
            actor["id"],
            "GRANT",
            key,
            {"subject": subject, "action": action, "task": task_id, "scope": scope},
        )
        return {"authorization_id": key}

    def revoke(self, db, actor, authorization_id, why):
        self.role(actor, "COMMANDER")
        ledger.row(db, "authorizations", authorization_id)
        db.execute(
            "INSERT INTO revocations VALUES (?,?,?,?)",
            (authorization_id, actor["id"], now(), reason(why)),
        )
        ledger.event(db, actor["id"], "REVOKE", authorization_id, {"reason": why})
        return {"status": "REVOKED"}

    def adjust_budget(self, db, actor, task_id, resource, new_limit, approval_ref, why):
        self.role(actor, "COMMANDER")
        current = ledger.resource_state(db, task_id, resource)
        quantities({resource: new_limit}, (resource,))
        if new_limit < current["used"] + current["reserved"]:
            raise ControlError("new limit cannot erase existing usage or holds")
        db.execute(
            "INSERT INTO limits(task_id,resource,new_limit,approval,reason,created_at) VALUES(?,?,?,?,?,?)",
            (task_id, resource, new_limit, reason(approval_ref), reason(why), now()),
        )
        ledger.event(
            db,
            actor["id"],
            "BUDGET_LIMIT",
            task_id,
            dict(
                resource=resource,
                before=current["limit"],
                after=new_limit,
                approval=approval_ref,
                reason=why,
            ),
        )
        return ledger.resource_state(db, task_id, resource)

    def resume_research(self, db, actor, task_id, approval_ref, why):
        self.role(actor, "COMMANDER")
        ledger.row(db, "tasks", task_id)
        ledger.transition(
            db, actor["id"], "task", task_id, "STOPPED", "ACTIVE", reason(why)
        )
        ledger.event(
            db,
            actor["id"],
            "RESEARCH_RESUMED",
            task_id,
            {
                "approval_ref": reason(approval_ref),
                "reason": why,
            },
        )
        return {"task_id": task_id, "state": "ACTIVE"}

    @staticmethod
    def insert_record(db, actor, task, payload, parent=None):
        key = identifier(payload["id"])
        if parent is not None:
            ledger.record(db, parent, task_id=task)
        db.execute(
            "INSERT INTO records VALUES (?,?,?,?,?,?,?,?)",
            (
                key,
                task,
                payload["kind"],
                actor["id"],
                parent,
                now(),
                canonical(payload),
                digest(payload),
            ),
        )
        ledger.event(
            db,
            actor["id"],
            "RECORD",
            key,
            {"task": task, "kind": payload["kind"], "sha256": digest(payload)},
        )
        return key

    @staticmethod
    def link(db, record_id, entries):
        for name, ids in entries.items():
            for related in sorted(set(ids)):
                db.execute(
                    "INSERT INTO record_links VALUES (?,?,?)",
                    (record_id, related, name),
                )

    def register(self, db, actor, payload):
        checked(payload, *RESEARCH_KINDS)
        task = payload["task_id"]
        self.permitted(db, actor, task, "RESEARCH")
        ident = payload["id"]
        kind = payload["kind"]
        task_record = json.loads(ledger.row(db, "tasks", task)["payload"])
        if (
            payload["schema_version"] == "1.1"
            and task_record["schema_version"] != "1.1"
        ):
            raise ControlError("V1.1 exploration requires a V1.1 task")
        task_state = ledger.state(db, "task", task)
        if task_state == "CLOSED":
            raise ControlError("research task has closed")
        if task_state == "STOPPED" and kind not in {
            "experiment_result",
            "research_decision",
        }:
            raise ControlError("research task is stopped")
        parent = payload.get("parent_id")
        if parent == task:
            parent = None
        references = {}
        for field, kinds in {
            "hypothesis_id": ("hypothesis",),
            "hypothesis_ids": ("hypothesis",),
            "independent_mechanism_id": ("hypothesis",),
            "subject_id": ("factor", "strategy", "portfolio"),
            "experiment_id": ("experiment",),
            "previous_experiment_id": ("experiment",),
            "factor_ids": ("factor",),
            "components": ("factor", "strategy"),
            "linked_ids": RESEARCH_KINDS,
        }.items():
            value = payload.get(field)
            if value is not None:
                references[field] = []
                for target in value if isinstance(value, list) else [value]:
                    if target == ident and field == "independent_mechanism_id":
                        continue
                    ledger.record(db, target, *kinds, task_id=task)
                    references[field].append(target)
        mechanism = payload.get("independent_mechanism_id")
        if kind == "hypothesis" and mechanism and mechanism != ident:
            _, root = ledger.record(db, mechanism, "hypothesis", task_id=task)
            if (
                payload["schema_version"] == "1.1"
                and root.get("independent_mechanism_id") != mechanism
            ):
                raise ControlError(
                    "mechanism reference must identify its registered root"
                )
        if kind == "hypothesis" and mechanism == ident:
            if ledger.state(db, "task", task) != "ACTIVE":
                raise ControlError("task is stopped")
            hold = ledger.resource_state(db, task, "hypotheses", optional=True)
            if hold["remaining"] is not None and hold["remaining"] < 1:
                return self.stop_if_exhausted(db, actor, task, "hypotheses", hold)
            ledger.post_budget(
                db, task, None, "hypotheses", 0, 1, "REGISTER", "independent hypothesis"
            )
        if kind == "experiment":
            outcome = self.check_experiment(db, actor, task, payload, task_record)
            if outcome:
                return outcome
        elif kind == "experiment_result":
            experiment = payload["experiment_id"]
            _, spec = ledger.record(db, experiment, "experiment", task_id=task)
            if db.execute(
                "SELECT 1 FROM records WHERE task_id=? AND kind='experiment_result' "
                "AND json_extract(body,'$.experiment_id')=?",
                (task, experiment),
            ).fetchone():
                raise ControlError("an outcome is already recorded for this experiment")
            if any(
                payload[key] != spec[key] for key in ("code_version", "config_version")
            ):
                raise ControlError(
                    "result versions differ from the registered experiment"
                )
            facts = self.experiment_execution_facts(db, experiment)
            if payload["schema_version"] == "1.0":
                facts["remote_call_ids"] = [
                    f"call-{key}" for key in facts["remote_call_ids"]
                ]
            if payload["currency"] != task_record["budget"]["currency"] or any(
                payload[key] != value for key, value in facts.items()
            ):
                raise ControlError(
                    "result execution facts or currency differ from the ledger"
                )
        elif kind == "research_decision":
            decision = self.research_decision_facts(db, task, task_record, payload)
        key = self.insert_record(db, actor, task, payload, parent)
        self.link(db, key, references)
        registered = {"id": key, "status": "REGISTERED"}
        if kind == "research_decision":
            ledger.event(db, actor["id"], "RESEARCH_DECISION", key, decision)
            if payload["action"] == "STOP" and task_state == "ACTIVE":
                ledger.transition(
                    db,
                    actor["id"],
                    "task",
                    task,
                    "ACTIVE",
                    "STOPPED",
                    payload["reason"],
                )
            if payload["action"] == "REJECT":
                experiment = decision["previous_experiment_id"]
                ledger.transition(
                    db,
                    actor["id"],
                    "branch",
                    experiment,
                    None,
                    "REJECTED",
                    payload["reason"],
                )
            registered["ledger_facts"] = decision
        return registered

    def research_decision_facts(self, db, task, task_record, payload):
        experiment = payload["previous_experiment_id"]
        result_ref = None
        if experiment:
            result = db.execute(
                "SELECT id,sha256 FROM records WHERE task_id=? AND kind='experiment_result' "
                "AND json_extract(body,'$.experiment_id')=?",
                (task, experiment),
            ).fetchone()
            if not result:
                raise ControlError(
                    "feedback requires the recorded result of the previous experiment"
                )
            result_ref = dict(result)
        if (
            payload.get("result_ref") is not None
            and payload["result_ref"] != result_ref
            or payload["action"] == "REJECT"
            and result_ref is None
        ):
            raise ControlError("feedback result reference is missing or mismatched")
        budget = self.budget_state(db, task)
        snapshot = payload.get("budget")
        if snapshot is not None:
            if snapshot["currency"] != task_record["budget"]["currency"]:
                raise ControlError("decision currency differs from the ledger")
            depth = db.execute(
                "SELECT COALESCE(MAX(json_extract(body,'$.iteration_depth')),0) FROM records "
                "WHERE kind='experiment' AND task_id=?",
                (task,),
            ).fetchone()[0]
            limit = task_record["budget"]["limits"].get("iteration_depth")
            reported = {
                **budget,
                "iteration_depth": {
                    "used": depth,
                    "remaining": None if limit is None else limit - depth,
                },
                "cost": {
                    field: budget["fees_minor"][field] / 100
                    for field in ("used", "remaining")
                },
            }
            for field in ("used", "remaining"):
                for key, value in snapshot[field].items():
                    if value != reported[key][field]:
                        raise ControlError(
                            f"decision {key} {field} differs from the ledger"
                        )
        unknown = {
            row["id"]: self.reservation(db, row["id"])
            for row in db.execute(
                "SELECT id FROM attempts WHERE task_id=? ORDER BY id", (task,)
            )
            if ledger.state(db, "attempt", row["id"]) == "UNKNOWN"
        }
        return {
            "task_id": task,
            "previous_experiment_id": experiment,
            "result_ref": result_ref,
            "budget": budget,
            "unknown_reserved_by_attempt": unknown,
            "currency": task_record["budget"]["currency"],
        }

    @staticmethod
    def budget_state(db, task):
        return {
            key: ledger.resource_state(db, task, key, optional=key == "hypotheses")
            for key in RESOURCE_COLUMNS
        }

    def register_batch(self, db, actor, task_id, records, reservation=None):
        """Register an ordered batch and optionally reserve its run in one transaction."""
        self.permitted(db, actor, task_id, "RESEARCH")
        if not isinstance(records, list) or not 1 <= len(records) <= 100:
            raise ControlError("batch requires 1 to 100 records")
        ids = [identifier(record["id"]) for record in records]
        if len(set(ids)) != len(ids):
            raise ControlError("batch contains duplicate record IDs")
        db.execute("SAVEPOINT research_batch")
        for key, payload in zip(ids, records):
            if payload["task_id"] != task_id:
                raise ControlError("batch records must belong to the authorized task")
            checked(payload, *RESEARCH_KINDS)
            existing = db.execute(
                "SELECT owner,sha256 FROM records WHERE id=?", (key,)
            ).fetchone()
            if existing:
                if existing["owner"] != actor["id"] or existing["sha256"] != digest(
                    payload
                ):
                    raise ControlError("batch conflicts with an immutable record")
                continue
            outcome = self.register(db, actor, payload)
            if outcome["status"] == "STOP":
                return self.rollback_batch_stop(db, actor, task_id, outcome["resource"])
        result = {"status": "REGISTERED", "record_ids": ids}
        if reservation is not None:
            experiments = [
                record["id"] for record in records if record["kind"] == "experiment"
            ]
            outcome = self.reserve(
                db, actor, task_id, experiment_ids=experiments, **reservation
            )
            if outcome.get("status") == "STOP":
                return self.rollback_batch_stop(db, actor, task_id, outcome["resource"])
            result["reservation"] = outcome
        db.execute("RELEASE research_batch")
        return result

    def rollback_batch_stop(self, db, actor, task_id, resource):
        db.execute("ROLLBACK TO research_batch")
        db.execute("RELEASE research_batch")
        hold = ledger.resource_state(db, task_id, resource)
        return self.stop_if_exhausted(db, actor, task_id, resource, hold)

    def execution_state(self, db, attempt_id):
        """Project a captured real completion without changing resource settlement."""
        state = ledger.state(db, "attempt", attempt_id)
        if state != "UNKNOWN" or not self.real_development_ledger:
            return state
        receipt = self.development_receipt(db, ledger.row(db, "attempts", attempt_id))
        if receipt and receipt["observed_execution"] == "COMPLETED":
            return "SUCCEEDED"
        if receipt and receipt["observed_execution"] == "FAILED":
            return "FAILED"
        return state

    def development_receipt(self, db, attempt):
        if attempt["recipe"] != development.RECIPE:
            return None
        original = db.execute(
            "SELECT json_extract(payload,'$.artifact_id') AS artifact FROM events "
            "WHERE action='RUN_FILE' AND entity=? AND json_extract(payload,'$.file')='capture.json'",
            (attempt["id"],),
        ).fetchone()
        if original is None:
            return None
        receipt = self.artifact(db, original["artifact"], attempt["task_id"])
        observed = json.loads(store.path_for(self.objects, receipt["sha256"]).read_bytes())
        manifest = db.execute(
            "SELECT payload FROM events WHERE action='SUPERMIND_DEVELOPMENT_MANIFEST' AND entity=?",
            (attempt["id"],),
        ).fetchone()
        remote = db.execute("SELECT run_id FROM remote_runs WHERE attempt_id=?", (attempt["id"],)).fetchone()
        if (
            receipt["attempt_id"] != attempt["id"]
            or observed["attempt_id"] != attempt["id"]
            or observed["namespace"] != "REAL_DEVELOPMENT_TECHNICAL"
            or manifest is None
            or observed["manifest_sha256"] != digest(json.loads(manifest["payload"]))
            or observed["provider_run_id"] != (remote["run_id"] if remote else None)
        ):
            raise ControlError("real development completion does not match canonical custody")
        return observed

    def experiment_execution_facts(self, db, experiment):
        attempt = db.execute(
            "SELECT attempt_id FROM attempt_experiments WHERE experiment_id=?",
            (experiment,),
        ).fetchone()
        if not attempt:
            return dict(
                execution_status="NOT_RUN",
                remote_call_ids=[],
                native_backtest_ids=[],
                compute_seconds=0,
                cost=0,
            )
        attempt_id = attempt["attempt_id"]
        status = self.execution_state(db, attempt_id)
        if status not in TERMINAL:
            raise ControlError("experiment outcome needs a settled execution or verified terminal receipt")
        specific = db.execute(
            "SELECT payload FROM events WHERE action='DYNAMIC_EVALUATION' AND entity=? "
            "AND json_extract(payload,'$.attempt_id')=?",
            (experiment, attempt_id),
        ).fetchone()
        if specific:
            status = json.loads(specific["payload"])["status"]
        run = db.execute(
            "SELECT run_id FROM remote_runs WHERE attempt_id=?", (attempt_id,)
        ).fetchone()
        if self.real_development_ledger and self.development_receipt(
            db, ledger.row(db, "attempts", attempt_id)
        ):
            return dict(
                execution_status=status,
                remote_call_ids=[attempt_id],
                native_backtest_ids=[run["run_id"]] if run else [],
                compute_seconds=None,
                cost=None,
            )
        members = db.execute(
            "SELECT COUNT(*) FROM attempt_experiments WHERE attempt_id=?", (attempt_id,)
        ).fetchone()[0]
        spent = {
            row["resource"]: row["used_delta"]
            for row in db.execute(
                "SELECT resource,used_delta FROM budget_events WHERE attempt_id=? AND event='SETTLE'",
                (attempt_id,),
            )
        }
        if spent.keys() != set(REMOTE_RESOURCES):
            raise ControlError("experiment outcome needs complete settlement records")
        return dict(
            execution_status=status,
            remote_call_ids=[attempt_id],
            native_backtest_ids=[run["run_id"]] if run else [],
            compute_seconds=spent["compute_seconds"] if members == 1 else None,
            cost=spent["fees_minor"] / 100 if members == 1 else None,
        )

    def record_experiment_outcome(
        self,
        db,
        actor,
        task_id,
        experiment_id,
        feedback,
        conclusion,
        metrics=None,
    ):
        self.permitted(db, actor, task_id, "RESEARCH")
        task = json.loads(ledger.row(db, "tasks", task_id)["payload"])
        _, experiment = ledger.record(db, experiment_id, "experiment", task_id=task_id)
        facts = self.experiment_execution_facts(db, experiment_id)
        evidence = [
            {
                "ref": f"ledger://attempt/{key}",
                "sha256": None,
                "description": "Broker execution",
            }
            for key in facts["remote_call_ids"]
        ]
        version = task["schema_version"]
        if version == "1.0":
            facts["remote_call_ids"] = [
                f"call-{key}" for key in facts["remote_call_ids"]
            ]
        at = now()
        return self.register(
            db,
            actor,
            {
                **facts,
                "kind": "experiment_result",
                "id": new_id("res"),
                "task_id": task_id,
                "parent_id": experiment_id,
                "linked_ids": [],
                "schema_version": version,
                "protocol_version": version,
                "created_at": at,
                "updated_at": at,
                "code_version": experiment["code_version"],
                "config_version": experiment["config_version"],
                "evidence": evidence,
                "status": "RECORDED",
                "reason": "Research feedback attached to ledger execution",
                "changes": [],
                "experiment_id": experiment_id,
                "research_conclusion": conclusion,
                "observed_feedback": feedback,
                "limitations": (
                    ["Verified execution from retained provider output"]
                    if self.real_development_ledger and facts["compute_seconds"] is None
                    else ["Resources recorded once on the shared batch execution"]
                    if facts["compute_seconds"] is None else []
                ),
                "metrics": [] if metrics is None else metrics,
                "currency": task["budget"]["currency"],
            },
        )

    def check_experiment(self, db, actor, task, payload, task_record):
        if (
            ledger.state(db, "task", task) != "ACTIVE"
            or payload["status"] != "REGISTERED"
        ):
            raise ControlError(
                "experiment must be registered on an active task before running"
            )
        policy = task_record["sample_policy"][payload["sample"]["purpose"].lower()]
        window = payload["sample"]["window"]
        if (
            payload["sample"]["version"] != policy["version"]
            or not policy["window"]["start"]
            <= window["start"]
            <= window["end"]
            <= policy["window"]["end"]
        ):
            raise ControlError("experiment sample outside authorized research window")
        limits = task_record["budget"]["limits"]
        depth_limit = limits.get("iteration_depth")
        if depth_limit is not None and payload["iteration_depth"] > depth_limit:
            raise ControlError("iteration depth exceeds task authorization")
        if task_record["schema_version"] == "1.1" and "hypotheses" in limits:
            hypotheses = [
                ledger.record(db, key, "hypothesis", task_id=task)[1]
                for key in payload["hypothesis_ids"]
            ]
            if not any(item.get("independent_mechanism_id") for item in hypotheses):
                raise ControlError(
                    "task with an explicit mechanism limit requires a classified hypothesis"
                )
        _, subject = ledger.record(
            db, payload["subject_id"], "factor", "strategy", "portfolio", task_id=task
        )
        if payload["attempt_type"] == "CANDIDATE" and any(
            payload[key] != subject[key] for key in ("code_version", "config_version")
        ):
            raise ControlError(
                "experiment versions differ from the registered research object"
            )
        parent_id = payload["parent_id"]
        self.require_open_branch(db, task, payload)
        if parent_id is None and payload["iteration_depth"] != 0:
            raise ControlError("root experiment requires depth zero")
        if parent_id is not None:
            _, parent = ledger.record(db, parent_id, "experiment", task_id=task)
            if payload["iteration_depth"] != parent["iteration_depth"] + 1:
                raise ControlError("experiment depth differs from parent")
            if payload["attempt_type"] in {"RETRY", "REPRODUCTION"}:
                self.check_followup(db, task, payload, parent)
        if payload["attempt_type"] == "CANDIDATE":
            found = db.execute(
                "SELECT 1 FROM records WHERE task_id=? AND kind='experiment' "
                "AND json_extract(body,'$.subject_id')=? AND json_extract(body,'$.attempt_type')='CANDIDATE'",
                (task, payload["subject_id"]),
            ).fetchone()
            if found:
                raise ControlError("substantive candidate already registered")
            hold = ledger.resource_state(db, task, "candidates")
            if hold["remaining"] < 1:
                return self.stop_if_exhausted(db, actor, task, "candidates", hold)
            ledger.post_budget(
                db, task, None, "candidates", 0, 1, "REGISTER", "substantive candidate"
            )

    @staticmethod
    def require_open_branch(db, task, spec):
        subject = spec["subject_id"]
        rejected = db.execute(
            "SELECT 1 FROM state_transitions s JOIN records r ON r.id=s.object_id "
            "WHERE s.object_type='branch' AND s.next='REJECTED' AND r.task_id=? "
            "AND json_extract(r.body,'$.subject_id')=? LIMIT 1",
            (task, subject),
        ).fetchone()
        parent = spec["parent_id"]
        while not rejected and parent:
            rejected = ledger.state(db, "branch", parent) == "REJECTED"
            _, origin = ledger.record(db, parent, "experiment", task_id=task)
            parent = origin["parent_id"]
        if rejected:
            raise ControlError("research branch has been rejected")

    def check_followup(self, db, task, payload, parent):
        stable = (
            "subject_id",
            "sample",
            "config_version",
            "hypothesis_ids",
            "baseline",
            "comparison_plan",
            "falsification_criterion",
        )
        if any(payload.get(key) != parent.get(key) for key in stable):
            raise ControlError(
                "retry or reproduction changed substantive research inputs"
            )
        states = self.experiment_attempts(db, parent["id"])
        changed = payload["code_version"] != parent["code_version"]
        if payload["attempt_type"] == "REPRODUCTION":
            if states != ["SUCCEEDED"] or changed:
                raise ControlError(
                    "reproduction requires a successful original and identical code"
                )
            return
        if states not in (["FAILED"], ["CANCELLED"]):
            raise ControlError(
                "technical retry requires a settled failed or cancelled original"
            )
        if (
            changed
            and not db.execute(
                "SELECT 1 FROM events WHERE action='RETRY_REPAIR_VERIFIED' AND entity=? "
                "AND json_extract(payload,'$.new_code_sha256')=? AND json_extract(payload,'$.task_id')=?",
                (parent["id"], payload["code_version"], task),
            ).fetchone()
        ):
            raise ControlError(
                "changed code requires independent technical repair evidence or a new candidate"
            )

    def verify_retry_repair(
        self, db, actor, task_id, experiment_id, code_sha256, evidence_id, why
    ):
        self.role(actor, "COMMANDER")
        _, parent = ledger.record(db, experiment_id, "experiment", task_id=task_id)
        evidence = self.artifact(db, evidence_id, task_id)
        if (
            self.experiment_attempts(db, experiment_id)
            not in (["FAILED"], ["CANCELLED"])
            or evidence["visibility"] != "CONTROL"
            or evidence["owner"] != actor["id"]
            or not db.execute(
                "SELECT 1 FROM artifacts WHERE task_id=? AND purpose='code' "
                "AND visibility='RESEARCH' AND sha256=?",
                (task_id, code_sha256),
            ).fetchone()
        ):
            raise ControlError(
                "technical repair review needs a settled failure, new code and independent evidence"
            )
        seq, sha = ledger.event(
            db,
            actor["id"],
            "RETRY_REPAIR_VERIFIED",
            experiment_id,
            {
                "task_id": task_id,
                "old_code_version": parent["code_version"],
                "new_code_sha256": code_sha256,
                "evidence_id": evidence_id,
                "evidence_sha256": evidence["sha256"],
                "reason": reason(why),
            },
        )
        return {"event_seq": seq, "event_sha256": sha}

    @staticmethod
    def stop_if_exhausted(db, actor, task, resource, hold):
        if hold["used"] >= hold["limit"] and ledger.state(db, "task", task) == "ACTIVE":
            ledger.transition(
                db,
                actor["id"],
                "task",
                task,
                "ACTIVE",
                "STOPPED",
                f"budget exhausted: {resource}",
            )
        ledger.event(
            db,
            actor["id"],
            "BUDGET_STOP",
            task,
            {"resource": resource, "remaining": hold["remaining"]},
        )
        return {"status": "STOP", "resource": resource, "remaining": hold["remaining"]}

    def close_research(self, db, actor, task_id, why):
        self.permitted(db, actor, task_id, "RESEARCH")
        state = ledger.state(db, "task", task_id)
        if state not in {"ACTIVE", "STOPPED"}:
            raise ControlError("research task is not open")
        experiments, _, complete = self.task_history(db, task_id)
        if experiments and not complete:
            raise ControlError(
                "all registered experiments need outcomes before closure"
            )
        if any(
            self.execution_state(db, attempt["id"]) not in TERMINAL
            for attempt in db.execute(
                "SELECT id FROM attempts WHERE task_id=?", (task_id,)
            )
        ):
            raise ControlError("unsettled attempts remain")
        ledger.transition(
            db, actor["id"], "task", task_id, state, "CLOSED", reason(why)
        )
        return {"task_id": task_id, "status": "CLOSED", "experiments": len(experiments)}

    def experiment_attempts(self, db, experiment):
        return [
            self.execution_state(db, r["attempt_id"])
            for r in db.execute(
                "SELECT attempt_id FROM attempt_experiments WHERE experiment_id=?",
                (experiment,),
            )
        ]

    def reserve(
        self, db, actor, task_id, request_id, experiment_ids, recipe, scope, resources,
        sample_id=None,
    ):
        self.permitted(db, actor, task_id, "RESEARCH")
        identifier(request_id)
        if recipe not in SCOPES or SCOPES[recipe] != scope:
            raise ControlError("unknown recipe or unauthorized data scope")
        if recipe == "SIMULATED" and self.namespace != "test":
            raise ControlError("mock execution is restricted to the test namespace")
        if self.real_development_ledger and recipe != development.RECIPE:
            raise ControlError("real technical ledger accepts only SuperMind development runs")
        if recipe == development.RECIPE:
            self.permitted(db, actor, task_id, development.ACTION, scope)
            identifier(sample_id)
        elif recipe == dynamic.RECIPE:
            if self.namespace != "test":
                raise ControlError("dynamic provider execution awaits verified independent permissions")
            self.permitted(db, actor, task_id, dynamic.ACTION, scope)
            identifier(sample_id)
        elif sample_id is not None:
            raise ControlError("only dynamic research binds an input sample here")
        if recipe == "NATIVE_SMOKE_FIXED":
            if self.namespace != "production" or len(experiment_ids) != 1:
                raise ControlError(
                    "fixed native recipe needs the isolated broker and a single experiment"
                )
            self.permitted(db, actor, task_id, "EXECUTE_REVIEWED_NATIVE", scope)
        amounts = quantities(resources, REMOTE_RESOURCES)
        minima = {"remote_runs": 1, "backtests": 0, "compute_seconds": 1}
        if recipe == dynamic.RECIPE:
            minima["remote_runs"] = 0
        if recipe == "NATIVE_SMOKE_FIXED":
            minima.update(
                remote_runs=2,
                backtests=1,
                compute_seconds=60,
                data_units=1,
                storage_bytes=65536,
            )
        if any(amounts[k] < v for k, v in minima.items()) or amounts["fees_minor"] != 0:
            raise ControlError(
                "reservation does not cover fixed recipe or requests fees"
            )
        if (
            not experiment_ids
            or len(set(experiment_ids)) != len(experiment_ids)
            or len(experiment_ids) > 100
        ):
            raise ControlError("explicit unique experiment IDs required for each batch")
        fingerprint = digest(
            dict(
                experiments=sorted(experiment_ids),
                recipe=recipe,
                scope=scope,
                resources=resources,
                actor=actor["id"],
                **({"sample_id": sample_id} if sample_id is not None else {}),
            )
        )
        previous = db.execute(
            "SELECT * FROM attempts WHERE task_id=? AND request_id=?",
            (task_id, request_id),
        ).fetchone()
        if previous:
            if previous["request_sha"] != fingerprint:
                raise ControlError(
                    "request ID reused for a different recipe, actor, candidate or budget"
                )
            return {
                "attempt_id": previous["id"],
                "state": ledger.state(db, "attempt", previous["id"]),
                "duplicate": True,
            }
        if ledger.state(db, "task", task_id) != "ACTIVE":
            raise ControlError("task is stopped")
        for exp in experiment_ids:
            _, spec = ledger.record(db, exp, "experiment", task_id=task_id)
            self.require_open_branch(db, task_id, spec)
            if spec["attempt_type"] in {"RETRY", "REPRODUCTION"}:
                original = db.execute(
                    "SELECT a.recipe,a.scope FROM attempts a JOIN attempt_experiments e "
                    "ON e.attempt_id=a.id WHERE e.experiment_id=?",
                    (spec["parent_id"],),
                ).fetchone()
                if not original or (original["recipe"], original["scope"]) != (
                    recipe,
                    scope,
                ):
                    raise ControlError(
                        "retry or reproduction changed the execution recipe or scope"
                    )
            if db.execute(
                "SELECT 1 FROM records WHERE task_id=? AND kind='experiment_result' "
                "AND json_extract(body,'$.experiment_id')=?",
                (task_id, exp),
            ).fetchone():
                raise ControlError(
                    "an experiment with a recorded outcome cannot be dispatched"
                )
            if recipe == "NATIVE_SMOKE_FIXED":
                from control.remote import recipe_pin

                code, configuration, registered = recipe_pin()
                window = spec["sample"]["window"]
                params = registered["parameters"]
                if (
                    spec["code_version"] != file_digest(code)
                    or spec["config_version"] != file_digest(configuration)
                    or window
                    != {"start": params["start_date"], "end": params["end_date"]}
                ):
                    raise ControlError(
                        "experiment code, configuration or dates differ from the fixed native recipe"
                    )
            if spec["schema_version"] == "1.1":
                for field, purpose in (
                    ("code_version", "code"),
                    ("config_version", "config"),
                ):
                    item = db.execute(
                        "SELECT id FROM artifacts WHERE task_id=? AND owner=? AND "
                        "visibility='RESEARCH' AND purpose=? AND sha256=? LIMIT 1",
                        (task_id, actor["id"], purpose, spec[field]),
                    ).fetchone()
                    if not item:
                        raise ControlError(
                            "experiment needs the actual registered code and config bytes"
                        )
                    self.artifact(db, item["id"], task_id)
            attempts = self.experiment_attempts(db, exp)
            if any(status not in TERMINAL for status in attempts):
                raise ControlError(
                    "unresolved execution exists; reservation is not safe"
                )
            equivalents = db.execute(
                "SELECT e.attempt_id FROM attempt_experiments e JOIN records r ON r.id=e.experiment_id "
                "JOIN attempts a ON a.id=e.attempt_id WHERE a.task_id=? AND a.recipe=? AND a.scope=? "
                "AND json_extract(r.body,'$.code_version')=? AND json_extract(r.body,'$.config_version')=? "
                "AND json_extract(r.body,'$.sample')=?",
                (
                    task_id,
                    recipe,
                    scope,
                    spec["code_version"],
                    spec["config_version"],
                    canonical(spec["sample"]),
                ),
            )
            if any(
                self.execution_state(db, hit["attempt_id"]) in {"STARTED", "UNKNOWN"}
                for hit in equivalents
            ):
                raise ControlError(
                    "unresolved equivalent execution exists under another experiment"
                )
            parent_must_finish = spec["parent_id"] is not None and (
                spec["schema_version"] == "1.0" or spec["attempt_type"] != "CANDIDATE"
            )
            if attempts or parent_must_finish:
                # Technical retries and deterministic reproduction require their own linked experiment record.
                if attempts or any(
                    status not in TERMINAL
                    for status in self.experiment_attempts(db, spec["parent_id"])
                ):
                    raise ControlError(
                        "retry needs a separate registered attempt lineage and resolved parent"
                    )
        for key, value in amounts.items():
            hold = ledger.resource_state(db, task_id, key)
            if value > hold["remaining"]:
                return self.stop_if_exhausted(db, actor, task_id, key, hold)
        locked = None
        if recipe == dynamic.RECIPE:
            locked = dynamic.manifest(self, db, actor, task_id, sample_id, experiment_ids, amounts)
        elif recipe == development.RECIPE:
            locked = development.manifest(self, db, actor, task_id, sample_id, experiment_ids, amounts)
        attempt = new_id("exec")
        db.execute(
            "INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?)",
            (
                attempt,
                task_id,
                actor["id"],
                request_id,
                fingerprint,
                recipe,
                scope,
                now(),
            ),
        )
        for exp in experiment_ids:
            db.execute("INSERT INTO attempt_experiments VALUES(?,?)", (attempt, exp))
        for key, value in amounts.items():
            ledger.post_budget(
                db, task_id, attempt, key, value, 0, "RESERVE", "registered batch"
            )
        ledger.transition(
            db, actor["id"], "attempt", attempt, None, "RESERVED", "resources held"
        )
        ledger.event(
            db,
            actor["id"],
            "RESERVATION",
            attempt,
            dict(
                task=task_id,
                request_id=request_id,
                fingerprint=fingerprint,
                experiments=sorted(experiment_ids),
                resources=amounts,
                scope=scope,
            ),
        )
        if locked is not None:
            action = "DYNAMIC_MANIFEST" if recipe == dynamic.RECIPE else "SUPERMIND_DEVELOPMENT_MANIFEST"
            ledger.event(db, actor["id"], action, attempt, locked)
        return {"attempt_id": attempt, "state": "RESERVED", "duplicate": False}

    @staticmethod
    def reservation(db, attempt_id):
        return {
            r["resource"]: r["reserved_delta"]
            for r in db.execute(
                "SELECT resource,reserved_delta FROM budget_events WHERE attempt_id=? AND event='RESERVE'",
                (attempt_id,),
            )
        }

    def settle(self, db, actor, attempt, status, actual, start, why, remote_id=None):
        amounts = quantities(actual, REMOTE_RESOURCES)
        declared = self.reservation(db, attempt["id"])
        if remote_id:
            identifier(remote_id)
            known = db.execute(
                "SELECT run_id FROM remote_runs WHERE attempt_id=?", (attempt["id"],)
            ).fetchone()
            if known and known["run_id"] != remote_id:
                raise ControlError(
                    "reconciled provider ID differs from the original receipt"
                )
            if not known:
                db.execute(
                    "INSERT INTO remote_runs VALUES(?,?,?,?)",
                    (
                        attempt["id"],
                        "SIMULATED" if attempt["recipe"] == "SIMULATED" else "SUPERMIND",
                        remote_id,
                        now(),
                    ),
                )
        retained = db.execute(
            "SELECT COALESCE(SUM(size),0) FROM artifacts WHERE attempt_id=?",
            (attempt["id"],),
        ).fetchone()[0]
        amounts = {**amounts, "storage_bytes": max(amounts["storage_bytes"], retained)}
        for key, value in amounts.items():
            ledger.post_budget(
                db,
                attempt["task_id"],
                attempt["id"],
                key,
                -declared[key],
                value,
                "SETTLE",
                reason(why),
            )
        ledger.transition(db, actor["id"], "attempt", attempt["id"], start, status, why)
        overruns = [key for key, value in amounts.items() if value > declared[key]]
        if overruns and ledger.state(db, "task", attempt["task_id"]) == "ACTIVE":
            ledger.transition(
                db,
                actor["id"],
                "task",
                attempt["task_id"],
                "ACTIVE",
                "STOPPED",
                "actual resource overrun",
            )
        ledger.event(
            db,
            actor["id"],
            "SETTLEMENT",
            attempt["id"],
            {"actual": amounts, "overruns": overruns, "remote_id": remote_id},
        )
        return {"attempt_id": attempt["id"], "state": status, "overruns": overruns}

    def cancel(self, db, actor, attempt_id, why):
        attempt = ledger.row(db, "attempts", attempt_id)
        self.permitted(db, actor, attempt["task_id"], "RESEARCH")
        if actor["id"] != attempt["actor"]:
            raise ControlError("attempt belongs to another research identity")
        return self.settle(
            db,
            actor,
            attempt,
            "CANCELLED",
            dict.fromkeys(REMOTE_RESOURCES, 0),
            "RESERVED",
            why,
        )

    def recover_attempt(self, db, actor, attempt_id, why):
        self.role(actor, "COMMANDER")
        attempt = ledger.row(db, "attempts", attempt_id)
        ledger.transition(
            db, actor["id"], "attempt", attempt["id"], "STARTED", "UNKNOWN", reason(why)
        )
        return {"attempt_id": attempt_id, "state": "UNKNOWN"}

    def reconcile(
        self, db, actor, attempt_id, status, actual, evidence_id, why, remote_id=None
    ):
        self.role(actor, "COMMANDER")
        attempt = ledger.row(db, "attempts", attempt_id)
        artifact = self.artifact(db, evidence_id, attempt["task_id"])
        if artifact["visibility"] != "CONTROL" or artifact["owner"] != actor["id"]:
            raise ControlError(
                "remote reconciliation needs commander-custodied evidence"
            )
        if attempt["recipe"] == development.RECIPE:
            observed = self.execution_state(db, attempt_id)
            if observed in TERMINAL and status != observed:
                raise ControlError("reconciliation cannot rewrite observed execution")
            if status == "SUCCEEDED" and observed != status:
                raise ControlError("successful real development needs broker-captured completion")
        elif status == "SUCCEEDED" and not remote_id:
            raise ControlError("successful reconciliation requires a provider ID")
        if status not in TERMINAL:
            raise ControlError(
                "terminal state and actual provider ID required for successful reconciliation"
            )
        if (
            db.execute(
                "SELECT 1 FROM remote_runs WHERE attempt_id=?", (attempt_id,)
            ).fetchone()
            and not remote_id
        ):
            raise ControlError(
                "reconciliation must preserve the observed provider run ID"
            )
        outcome = self.settle(
            db, actor, attempt, status, actual, "UNKNOWN", why, remote_id
        )
        ledger.event(
            db,
            actor["id"],
            "RECONCILIATION_EVIDENCE",
            attempt_id,
            {"artifact_id": evidence_id, "sha256": artifact["sha256"]},
        )
        return outcome

    def artifact(self, db, key, task):
        item = ledger.row(db, "artifacts", key)
        if item["task_id"] != task:
            raise ControlError("artifact belongs to another task")
        store.verify(self.objects, item["sha256"], item["size"])
        return item

    def store_artifact(
        self, db, actor, task, data, visibility, purpose, attempt=None, *, charge=True
    ):
        if charge:
            hold = ledger.resource_state(db, task, "storage_bytes")
            if len(data) > hold["remaining"]:
                raise ControlError("artifact exceeds storage budget")
        code = store.put(self.objects, data)
        key = new_id("artifact")
        db.execute(
            "INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?)",
            (
                key,
                task,
                actor["id"],
                attempt,
                identifier(purpose),
                visibility,
                code,
                len(data),
                now(),
            ),
        )
        if charge:
            ledger.post_budget(
                db,
                task,
                None,
                "storage_bytes",
                0,
                len(data),
                "STORE",
                "retained raw evidence",
            )
        ledger.event(
            db,
            actor["id"],
            "ARTIFACT",
            key,
            {"task": task, "sha256": code, "size": len(data), "visibility": visibility},
        )
        return {"artifact_id": key, "sha256": code, "size": len(data)}

    def upload(self, db, actor, task_id, body_base64, purpose, visibility):
        ledger.row(db, "tasks", task_id)
        allowed = {
            "RESEARCH": {"RESEARCH"},
            "AUDIT": {"AUDIT"},
            "COMMANDER": {"CONTROL", "HOLDOUT"},
        }
        if visibility not in allowed[actor["role"]]:
            raise ControlError("artifact custody does not match peer role")
        if actor["role"] != "COMMANDER":
            self.permitted(db, actor, task_id, actor["role"])
        if not isinstance(body_base64, str) or len(body_base64) > 4 * (
            (store.MAX_ARTIFACT_BYTES + 2) // 3
        ):
            raise ControlError("artifact upload exceeds size limit")
        try:
            raw = base64.b64decode(body_base64, validate=True)
        except binascii.Error as exc:
            raise ControlError("malformed artifact transfer") from exc
        return self.store_artifact(db, actor, task_id, raw, visibility, purpose)

    def read_artifact(self, db, actor, task_id, artifact_id):
        item = ledger.row(db, "artifacts", artifact_id)
        allowed = {
            "RESEARCH": {"RESEARCH", "DISCLOSURE"},
            "AUDIT": {"RESEARCH", "AUDIT", "DISCLOSURE"},
            "COMMANDER": {"RESEARCH", "CONTROL", "AUDIT", "DISCLOSURE"},
        }
        if item["visibility"] not in allowed[actor["role"]]:
            raise ControlError("artifact unavailable for this role and access path")
        if actor["role"] != "COMMANDER":
            self.permitted(db, actor, task_id, actor["role"])
        item = self.artifact(db, artifact_id, task_id)
        # Sample bytes must traverse the exposure ledger, even via a duplicate artifact hash.
        if db.execute(
            "SELECT 1 FROM samples JOIN artifacts AS a ON a.id=samples.artifact_id WHERE a.sha256=?",
            (item["sha256"],),
        ).fetchone():
            raise ControlError(
                "registered samples must be accessed through sample controls"
            )
        raw = store.verify(self.objects, item["sha256"], item["size"]).read_bytes()
        ledger.event(db, actor["id"], "ARTIFACT_READ", artifact_id, {"task": task_id})
        return {
            "artifact_id": artifact_id,
            "body_base64": base64.b64encode(raw).decode("ascii"),
        }

    @staticmethod
    def task_history(db, task):
        rows = db.execute(
            "SELECT id,kind,body FROM records WHERE task_id=? AND kind IN ('experiment','experiment_result')",
            (task,),
        ).fetchall()
        experiments = {r["id"] for r in rows if r["kind"] == "experiment"}
        result_map = {}
        for r in rows:
            if r["kind"] == "experiment_result":
                payload = json.loads(r["body"])
                result_map.setdefault(payload["experiment_id"], []).append(r["id"])
        complete = (
            bool(experiments)
            and set(result_map) == experiments
            and all(len(v) == 1 for v in result_map.values())
        )
        result_ids = {key for values in result_map.values() for key in values}
        return experiments, result_ids, complete

    def research_snapshot(self, db, task):
        task_row = ledger.row(db, "tasks", task)
        records = {
            entry["id"]: {
                "sha256": entry["sha256"],
                "record": json.loads(entry["body"]),
            }
            for entry in db.execute(
                "SELECT id,sha256,body,kind FROM records WHERE task_id=? ORDER BY id",
                (task,),
            )
            if entry["kind"] in RESEARCH_KINDS
        }
        attempts = {}
        for item in db.execute(
            "SELECT * FROM attempts WHERE task_id=? ORDER BY id", (task,)
        ):
            key = item["id"]
            run = db.execute(
                "SELECT * FROM remote_runs WHERE attempt_id=?", (key,)
            ).fetchone()
            attempts[key] = {
                **dict(item),
                "state": ledger.state(db, "attempt", key),
                "remote_run": dict(run) if run else None,
                "experiment_ids": [
                    row["experiment_id"]
                    for row in db.execute(
                        "SELECT experiment_id FROM attempt_experiments WHERE attempt_id=? ORDER BY experiment_id",
                        (key,),
                    )
                ],
            }
            if item["recipe"] in {dynamic.RECIPE, development.RECIPE}:
                manifest = db.execute(
                    "SELECT payload FROM events WHERE entity=? "
                    "AND action IN ('DYNAMIC_MANIFEST','SUPERMIND_DEVELOPMENT_MANIFEST')", (key,)
                ).fetchone()
                attempts[key]["locked_inputs"] = json.loads(manifest["payload"]) if manifest else None
                if item["recipe"] == development.RECIPE:
                    attempts[key]["execution_state"] = self.execution_state(db, key)
        artifacts = [
            dict(item)
            for item in db.execute(
                "SELECT id,sha256,size,purpose,attempt_id FROM artifacts "
                "WHERE task_id=? AND visibility='RESEARCH' ORDER BY id",
                (task,),
            )
        ]
        experiments, results, complete = self.task_history(db, task)
        outcomes = {}
        for key in results:
            outcome = records[key]["record"]
            outcomes.setdefault(outcome["experiment_id"], []).append(outcome)
        archived_attempts = set()
        gaps = []
        for artifact in artifacts:
            if not artifact["attempt_id"]:
                continue
            try:
                store.verify(self.objects, artifact["sha256"], artifact["size"])
            except ControlError:
                gaps.append(
                    {"artifact_id": artifact["id"], "reason": "RUN_ORIGINAL_UNVERIFIED"}
                )
            else:
                archived_attempts.add(artifact["attempt_id"])
        for key in sorted(experiments):
            trial_outcomes = outcomes.get(key, [])
            if len(trial_outcomes) != 1:
                gaps.append(
                    {"experiment_id": key, "reason": "RESULT_MISSING_OR_DUPLICATE"}
                )
                continue
            outcome = trial_outcomes[0]
            try:
                facts = self.experiment_execution_facts(db, key)
            except ControlError:
                gaps.append({"experiment_id": key, "reason": "UNSETTLED_EXECUTION"})
                continue
            calls = facts["remote_call_ids"]
            if outcome["schema_version"] == "1.0":
                facts["remote_call_ids"] = [f"call-{item}" for item in calls]
            if any(outcome[field] != value for field, value in facts.items()):
                gaps.append({"experiment_id": key, "reason": "RESULT_FACTS_UNVERIFIED"})
            if facts[
                "execution_status"
            ] == "SUCCEEDED" and not archived_attempts.intersection(calls):
                gaps.append({"experiment_id": key, "reason": "RUN_ORIGINAL_MISSING"})
        return {
            "task_id": task,
            "task_sha256": task_row["sha256"],
            "task_state": ledger.state(db, "task", task),
            "event_seq": db.execute(
                "SELECT COALESCE(MAX(seq),0) FROM events"
            ).fetchone()[0],
            "records": records,
            "links": [
                dict(item)
                for item in db.execute(
                    "SELECT l.* FROM record_links l JOIN records r ON r.id=l.record_id "
                    "WHERE r.task_id=? ORDER BY l.record_id,l.relation,l.related_id",
                    (task,),
                )
                if item["record_id"] in records and item["related_id"] in records
            ],
            "attempts": attempts,
            "artifacts": artifacts,
            "budget_limits": [
                dict(item)
                for item in db.execute(
                    "SELECT * FROM limits WHERE task_id=? ORDER BY seq", (task,)
                )
            ],
            "budget_events": [
                dict(item)
                for item in db.execute(
                    "SELECT * FROM budget_events WHERE task_id=? ORDER BY seq", (task,)
                )
            ],
            "decisions": [
                dict(item) | {"payload": json.loads(item["payload"])}
                for item in db.execute(
                    "SELECT e.* FROM events e JOIN records r ON r.id=e.entity "
                    "WHERE r.task_id=? AND e.action='RESEARCH_DECISION' ORDER BY e.seq",
                    (task,),
                )
            ],
            "search_coverage": {
                "recorded_history": "RECORDED_OUTCOMES_PRESENT"
                if complete and not gaps
                else "INCOMPLETE",
                "experiment_count": len(experiments),
                "result_count": len(results),
                "unobserved_search": "INCONCLUSIVE",
                "gaps": gaps,
            },
        }

    def freeze(self, db, actor, payload, files):
        task = payload["task_id"]
        self.permitted(db, actor, task, "RESEARCH")
        if payload["status"] != "DRAFT":
            raise ControlError(
                "broker creates FROZEN state from an explicit candidate draft"
            )
        checked(payload, "candidate")
        task_record = json.loads(ledger.row(db, "tasks", task)["payload"])
        _, subject = ledger.record(
            db, payload["subject_id"], "strategy", "portfolio", task_id=task
        )
        if any(
            subject[key] != payload[key] for key in ("code_version", "config_version")
        ):
            raise ControlError(
                "candidate source versions differ from the registered subject"
            )
        needed = {
            "CODE",
            "CONFIG",
            "DATA_DECLARATION",
            "EXPERIMENT_INDEX",
            "NATIVE_BACKTEST",
        }
        local = payload.get("evidence_scope") == "LOCAL_TECHNICAL"
        if local:
            if (
                self.namespace != "test" or payload["native_backtest_ids"]
                or payload["parent_id"] != payload["subject_id"]
            ):
                raise ControlError("local research freeze must link its subject without a native or production claim")
            needed.remove("NATIVE_BACKTEST")
            needed.add("OTHER")
        if task_record["schema_version"] == "1.1":
            needed.remove("EXPERIMENT_INDEX")
        if any(
            Path(row["path"]) == Path("ledger/research_history.json") for row in files
        ):
            raise ControlError("ledger history path is reserved for the broker")
        if needed - {item["role"] for item in files}:
            raise ControlError("freeze is missing required evidence roles")
        file_manifest = []
        native_files = set()
        local_proof = False
        for item in files:
            artifact = self.artifact(db, item["artifact_id"], task)
            if artifact["visibility"] != "RESEARCH":
                raise ControlError(
                    "only research artifacts can form a frozen candidate"
                )
            path = Path(item["path"])
            if (
                path.is_absolute()
                or ".." in path.parts
                or not path.parts
                or "\\" in item["path"]
            ):
                raise ControlError("frozen file path must be package-relative")
            if (
                item["role"] in {"CODE", "CONFIG"}
                and payload[f"{item['role'].lower()}_version"] != artifact["sha256"]
            ):
                raise ControlError(
                    "code and config versions must be their actual artifact digests"
                )
            if item["role"] == "NATIVE_BACKTEST":
                purpose = (
                    "native-export"
                    if self.namespace == "production" or self.real_development_ledger
                    else "synthetic-run"
                )
                if artifact["purpose"] != purpose or not artifact["attempt_id"]:
                    raise ControlError("native evidence must be captured by the broker")
                native_files.add(artifact["attempt_id"])
            if local and item["role"] == "OTHER" and artifact["purpose"] == "dynamic-synthetic-result":
                verified = db.execute(
                    "SELECT 1 FROM events e JOIN records r ON r.id=e.entity "
                    "JOIN attempts a ON a.id=json_extract(e.payload,'$.attempt_id') "
                    "WHERE e.action='DYNAMIC_EVALUATION' AND r.task_id=? AND a.recipe=? "
                    "AND json_extract(e.payload,'$.artifact_id')=? "
                    "AND json_extract(e.payload,'$.status')='SUCCEEDED' "
                    "AND json_extract(r.body,'$.subject_id')=? AND json_extract(r.body,'$.code_version')=? "
                    "AND json_extract(r.body,'$.config_version')=?",
                    (task, dynamic.RECIPE, artifact["id"], payload["subject_id"],
                     payload["code_version"], payload["config_version"]),
                ).fetchone()
                local_proof |= bool(verified)
            file_manifest.append(
                {"role": item["role"], "path": str(path), "sha256": artifact["sha256"]}
            )
        experiments, results, complete = self.task_history(db, task)
        if local and not local_proof:
            raise ControlError("local technical freeze requires successful broker evaluation evidence")
        if (
            not complete
            or set(payload["experiment_ids"]) != experiments
            or set(payload["result_ids"]) != results
        ):
            raise ControlError(
                "freeze must preserve the entire recorded research history including failed trials"
            )
        native_runs = {
            r["attempt_id"]: r["run_id"]
            for r in db.execute(
                "SELECT remote_runs.attempt_id,remote_runs.run_id FROM remote_runs JOIN attempts ON attempts.id=remote_runs.attempt_id "
                "JOIN attempt_experiments ae ON ae.attempt_id=attempts.id JOIN records r ON r.id=ae.experiment_id "
                "WHERE attempts.task_id=? AND json_extract(r.body,'$.subject_id')=? "
                "AND json_extract(r.body,'$.code_version')=? AND json_extract(r.body,'$.config_version')=?",
                (
                    task,
                    payload["subject_id"],
                    payload["code_version"],
                    payload["config_version"],
                ),
            )
            if self.execution_state(db, r["attempt_id"]) == "SUCCEEDED"
        }
        if not native_files <= native_runs.keys() or set(
            payload["native_backtest_ids"]
        ) != {native_runs[a] for a in native_files}:
            raise ControlError(
                "native artifacts must link to the declared successful runs for this subject version"
            )
        if any(
            v not in TERMINAL
            for exp in experiments
            for v in self.experiment_attempts(db, exp)
        ):
            raise ControlError("cannot freeze with unsettled executions")
        latest = db.execute(
            "SELECT candidate_id,version FROM freezes WHERE subject_id=? ORDER BY version DESC LIMIT 1",
            (payload["subject_id"],),
        ).fetchone()
        if latest:
            if (
                payload["supersedes_id"] != latest["candidate_id"]
                or payload["candidate_version"] != latest["version"] + 1
            ):
                raise ControlError(
                    "new freeze must supersede the current immutable version"
                )
        elif payload["supersedes_id"] is not None:
            old = db.execute(
                "SELECT * FROM freezes WHERE candidate_id=?",
                (payload["supersedes_id"],),
            ).fetchone()
            _, prior = ledger.record(
                db, payload["supersedes_id"], "candidate", task_id=task
            )
            if (
                not old
                or prior["candidate_version"] + 1 != payload["candidate_version"]
            ):
                raise ControlError("superseded candidate has no valid lineage")
        limit = ledger.resource_state(db, task, "freezes")
        if limit["remaining"] < 1:
            return self.stop_if_exhausted(db, actor, task, "freezes", limit)
        snapshot = canonical(self.research_snapshot(db, task)).encode()
        artifact = self.store_artifact(
            db, actor, task, snapshot, "RESEARCH", "ledger-research-snapshot"
        )
        entry = {"role": "EXPERIMENT_INDEX", "path": "ledger/research_history.json"}
        files = [*files, {**entry, "artifact_id": artifact["artifact_id"]}]
        file_manifest.append({**entry, "sha256": artifact["sha256"]})
        at = now()
        frozen = {
            **payload,
            "status": "FROZEN",
            "file_manifest": file_manifest,
            "frozen_at": at,
            "updated_at": at,
        }
        checked(frozen, "candidate")
        key = self.insert_record(db, actor, task, frozen, payload["subject_id"])
        db.execute(
            "INSERT INTO freezes VALUES(?,?,?,?,?,?)",
            (
                key,
                payload["subject_id"],
                payload["candidate_version"],
                payload["supersedes_id"],
                digest(frozen),
                at,
            ),
        )
        for item in files:
            db.execute(
                "INSERT INTO freeze_files VALUES(?,?,?,?)",
                (key, item["role"], str(Path(item["path"])), item["artifact_id"]),
            )
        self.link(db, key, {"experiment": experiments, "result": results})
        ledger.post_budget(
            db, task, None, "freezes", 0, 1, "FREEZE", "immutable candidate version"
        )
        ledger.transition(
            db,
            actor["id"],
            "candidate",
            key,
            None,
            "FROZEN",
            "registered artifact hashes",
        )
        if latest or payload["supersedes_id"]:
            prior = payload["supersedes_id"]
            old_state = ledger.state(db, "candidate", prior)
            if old_state not in {"FROZEN", "REJECTED", "AUDIT_CLOSED", "TEST_APPROVED"}:
                raise ControlError(
                    "superseding requires the prior handoff to be closed"
                )
            ledger.transition(
                db,
                actor["id"],
                "candidate",
                prior,
                old_state,
                "SUPERSEDED",
                "new immutable version registered",
            )
            prior_approval = qualification.current(db, prior)["admission_seq"]
            if prior_approval is not None:
                trigger, _ = ledger.event(
                    db,
                    actor["id"],
                    "QUALIFICATION_SUPERSESSION",
                    prior,
                    {"replacement": key},
                )
                qualification.invalidate(
                    db,
                    actor["id"],
                    prior_approval,
                    "EXPIRED",
                    "SUPERSEDED",
                    trigger,
                    "new immutable candidate version registered",
                )
        return {"candidate_id": key, "sha256": digest(frozen), "frozen_at": at}

    def submit(self, db, actor, payload):
        checked(payload, "audit_submission")
        task = payload["task_id"]
        self.permitted(db, actor, task, "RESEARCH")
        candidate = payload["candidate_id"]
        _, frozen = ledger.record(db, candidate, "candidate", task_id=task)
        if payload.get("evidence_scope") != frozen.get("evidence_scope"):
            raise ControlError("submission evidence scope differs from the freeze")
        if (
            payload["status"] != "SUBMITTED"
            or ledger.state(db, "candidate", candidate) != "FROZEN"
        ):
            raise ControlError("only an active frozen candidate can be submitted")
        for key in (
            "code_version",
            "config_version",
            "experiment_ids",
            "result_ids",
            "native_backtest_ids",
        ):
            if (
                set(payload[key]) != set(frozen[key])
                if isinstance(payload[key], list)
                else payload[key] != frozen[key]
            ):
                raise ControlError("submission conflicts with the freeze")
        registered = json.loads(ledger.row(db, "tasks", task)["payload"])[
            "sample_policy"
        ]["final_test"]
        expected = (
            "STRATEGY" if frozen["subject_id"].startswith("str-") else "PORTFOLIO"
        )
        if (
            payload["audited_subject_type"] != expected
            or payload["final_test_definition_ref"] != registered["definition_ref"]
        ):
            raise ControlError(
                "submission scope or final sample definition differs from research task"
            )
        at = now()
        payload = {**payload, "submitted_at": at, "updated_at": at}
        checked(payload, "audit_submission")
        key = self.insert_record(db, actor, task, payload, candidate)
        ledger.transition(
            db,
            actor["id"],
            "candidate",
            candidate,
            "FROZEN",
            "SUBMITTED",
            "independent audit requested",
        )
        return {"submission_id": key, "sha256": digest(payload), "submitted_at": at}

    def audit_package(self, db, actor, candidate_id):
        row, candidate = ledger.record(db, candidate_id, "candidate")
        task = row["task_id"]
        self.permitted(db, actor, task, "AUDIT")
        state = ledger.state(db, "candidate", candidate_id)
        if state == "FROZEN":
            raise ControlError("audit handoff is not submitted")
        submission = db.execute(
            "SELECT * FROM records WHERE task_id=? AND parent_id=? AND kind='audit_submission'",
            (task, candidate_id),
        ).fetchone()
        if not submission:
            raise ControlError("audit submission is missing")
        task_row = ledger.row(db, "tasks", task)
        manifest = [
            dict(item)
            for item in db.execute(
                "SELECT role,path,artifact_id FROM freeze_files WHERE candidate_id=? ORDER BY path",
                (candidate_id,),
            )
        ]
        history = {}
        for key in (*candidate["experiment_ids"], *candidate["result_ids"]):
            _, history[key] = ledger.record(db, key, task_id=task)
        integrity = self.verify_freeze(db, candidate_id, task)
        index = next(
            (
                entry
                for entry in manifest
                if entry["path"] == "ledger/research_history.json"
            ),
            None,
        )
        frozen_research = None
        if index and integrity == "VERIFIED":
            artifact = self.artifact(db, index["artifact_id"], task)
            if artifact["purpose"] == "ledger-research-snapshot":
                frozen_research = json.loads(
                    store.verify(
                        self.objects, artifact["sha256"], artifact["size"]
                    ).read_bytes()
                )
        current_research = self.research_snapshot(db, task)
        frozen_ids = (
            set(frozen_research["records"])
            if frozen_research
            else set(candidate["experiment_ids"])
        )
        later = [
            key
            for key, entry in current_research["records"].items()
            if entry["record"]["kind"] == "experiment" and key not in frozen_ids
        ]
        objectives, families = self.audit_research_scope(db, task, candidate_id)
        exposure = [
            dict(item)
            for item in db.execute(
                "SELECT e.*,s.kind,s.dataset_identity,s.start_date,s.end_date,s.version "
                "FROM sample_events e JOIN samples s ON s.id=e.sample_id "
                "WHERE s.task_id=? OR EXISTS (SELECT 1 FROM samples t "
                "JOIN artifacts ta ON ta.id=t.artifact_id JOIN artifacts sa ON sa.id=s.artifact_id "
                "WHERE t.task_id=? AND (ta.sha256=sa.sha256 OR (t.dataset_identity=s.dataset_identity "
                "AND t.start_date<=s.end_date AND t.end_date>=s.start_date))) ORDER BY e.seq",
                (task, task),
            )
        ]
        ledger.event(
            db, actor["id"], "AUDIT_PACKAGE_READ", candidate_id, {"task": task}
        )
        return {
            "candidate": candidate,
            "submission": json.loads(submission["body"]),
            "task": json.loads(task_row["payload"]),
            "files": manifest,
            "history": history,
            "research_lineage": {
                "frozen": frozen_research,
                "freeze_integrity": integrity,
                "frozen_snapshot_status": "VERIFIED"
                if frozen_research
                else "UNAVAILABLE",
                "current_task": current_research,
                "later_same_task_experiment_ids": later,
                "structured_objectives": objectives,
                "confirmation_families": families,
                "sample_exposures": exposure,
                "cross_task_search_coverage": "INCONCLUSIVE",
            },
            "state": state,
            "snapshot": {
                "task_id": task,
                "candidate_id": candidate_id,
                "submission_id": submission["id"],
                "task_sha256": task_row["sha256"],
                "candidate_sha256": row["sha256"],
                "submission_sha256": submission["sha256"],
            },
        }

    def bind_research_objectives(self, db, actor, docket):
        self.role(actor, "COMMANDER")
        check_record(docket, "research_objectives_v11")
        task = ledger.row(db, "tasks", docket["task_id"])
        campaign = db.execute(
            "SELECT 1 FROM events WHERE entity=? AND action='CONFIRMATION_CAMPAIGN'",
            (docket["research_campaign_id"],),
        ).fetchone()
        if task["sha256"] != docket["task_sha256"] or not campaign:
            raise ControlError(
                "objectives require the authorized task digest and campaign"
            )
        previous = db.execute(
            "SELECT payload FROM events WHERE entity=? AND action='RESEARCH_OBJECTIVES_BOUND'",
            (task["id"],),
        ).fetchone()
        if previous:
            if json.loads(previous["payload"]) != docket:
                raise ControlError("task objectives were already bound")
            return {"sha256": digest(docket), "duplicate": True}
        ledger.event(db, actor["id"], "RESEARCH_OBJECTIVES_BOUND", task["id"], docket)
        return {"sha256": digest(docket), "duplicate": False}

    @staticmethod
    def audit_research_scope(db, task, candidate_id):
        bound = db.execute(
            "SELECT payload FROM events WHERE entity=? AND action='RESEARCH_OBJECTIVES_BOUND'",
            (task,),
        ).fetchone()
        objectives = json.loads(bound["payload"]) if bound else None
        families = []
        for family in confirmation_registry.reserved_families(db):
            members = family["family_members"]
            if any(
                member["candidate"]["candidate_id"] == candidate_id
                for member in members
            ) or (
                objectives
                and family["research_campaign_id"] == objectives["research_campaign_id"]
            ):
                families.append(
                    {
                        "confirmation_family_id": family["confirmation_family_id"],
                        "research_campaign_id": family["research_campaign_id"],
                        "family_sha256": digest(family),
                        "family_members": members,
                        "family_error_rate": family["family_error_rate"],
                        "multiplicity_method": family["multiplicity_method"],
                    }
                )
        return objectives, families

    def close_audit(self, db, actor, candidate_id, why):
        self.role(actor, "COMMANDER")
        ledger.record(db, candidate_id, "candidate")
        state = ledger.state(db, "candidate", candidate_id)
        if state not in {"SUBMITTED", "AUDITING"}:
            raise ControlError("only a submitted or active audit can be closed")
        ledger.transition(
            db,
            actor["id"],
            "candidate",
            candidate_id,
            state,
            "AUDIT_CLOSED",
            reason(why),
        )
        return {"candidate_id": candidate_id, "state": "AUDIT_CLOSED"}

    def register_confirmation_campaign(self, db, actor, campaign):
        self.role(actor, "COMMANDER")
        if self.namespace != "test":
            raise ControlError(
                "V1.1 campaign registration is limited to synthetic verification"
            )
        return confirmation_registry.register_campaign(db, actor["id"], campaign)

    def reserve_confirmation_family(self, db, actor, family):
        self.role(actor, "COMMANDER")
        if self.namespace != "test":
            raise ControlError(
                "V1.1 family allocation is limited to synthetic verification"
            )
        check_record(family, "confirmation_family_v11")
        sample = ledger.row(
            db, "samples", family["planned_looks"][0]["sample"]["sample_id"]
        )
        if self.sample_seen(db, sample):
            raise ControlError("confirmation family requires an unseen final sample")
        proof = self.artifact(
            db, family["exposure_history_ref"]["review_artifact_id"], sample["task_id"]
        )
        if proof["visibility"] != "CONTROL" or proof["owner"] != actor["id"]:
            raise ControlError(
                "sample independence requires commander-custodied review evidence"
            )
        for member in family["family_members"]:
            candidate = member["candidate"]
            record, _ = ledger.record(db, candidate["candidate_id"], "candidate")
            if (
                record["sha256"] != candidate["freeze_sha256"]
                or self.verify_freeze(
                    db,
                    record["id"],
                    record["task_id"],
                )
                != "VERIFIED"
            ):
                raise ControlError(
                    "confirmation family member is not bound to verified frozen bytes"
                )
        artifact = self.artifact(db, sample["artifact_id"], sample["task_id"])
        return confirmation_registry.reserve_family(
            db,
            actor["id"],
            family,
            sample,
            artifact["sha256"],
        )

    def register_confirmation_holm(self, db, actor, family_id, claims, direction, raw_members):
        self.role(actor, "COMMANDER")
        if self.namespace != "test":
            raise ControlError("Holm family recomputation is limited to synthetic verification")
        return confirmation_registry.register_holm(db, actor["id"], family_id, claims, direction, raw_members)

    def register_sample(
        self,
        db,
        actor,
        task_id,
        sample_id,
        dataset_identity,
        version,
        kind,
        start_date,
        end_date,
        artifact_id,
    ):
        from datetime import date

        self.role(actor, "COMMANDER")
        identifier(sample_id)
        identifier(dataset_identity)
        if kind not in {"FINAL_TEST", "DEVELOPMENT", "VALIDATION", "FORWARD"}:
            raise ControlError("unrecognized sample role")
        if (
            date.fromisoformat(start_date).isoformat() != start_date
            or date.fromisoformat(end_date).isoformat() != end_date
            or end_date < start_date
        ):
            raise ControlError("invalid calendar sample range")
        item = self.artifact(db, artifact_id, task_id)
        if self.real_development_ledger and kind != "DEVELOPMENT":
            raise ControlError("real development ledger only accepts development samples")
        if kind == "FINAL_TEST" and item["visibility"] != "HOLDOUT":
            raise ControlError("final sample bytes must be commander-custodied holdout")
        task = json.loads(ledger.row(db, "tasks", task_id)["payload"])
        policy = task["sample_policy"]
        key = kind.lower()
        window = policy[key].get("window")
        if window is not None and (
            start_date != window["start"] or end_date != window["end"]
        ):
            raise ControlError(
                "sample window differs from the authorized task definition"
            )
        if key != "forward" and policy[key]["version"] != version:
            raise ControlError(
                "sample version differs from the authorized task definition"
            )
        if kind == "FINAL_TEST":
            for name in ("development", "validation"):
                overlap = policy[name]["window"]
                if start_date <= overlap["end"] and end_date >= overlap["start"]:
                    raise ControlError(
                        "final sample overlaps an authorized development or validation interval"
                    )
        db.execute(
            "INSERT INTO samples VALUES(?,?,?,?,?,?,?,?)",
            (
                sample_id,
                task_id,
                dataset_identity,
                version,
                kind,
                start_date,
                end_date,
                artifact_id,
            ),
        )
        ledger.event(
            db,
            actor["id"],
            "SAMPLE_REGISTERED",
            sample_id,
            {
                "kind": kind,
                "dataset": dataset_identity,
                "version": version,
                "start": start_date,
                "end": end_date,
            },
        )
        return {"sample_id": sample_id}

    @staticmethod
    def sample_seen(db, sample):
        return (
            db.execute(
                "SELECT 1 FROM sample_events e JOIN samples s ON s.id=e.sample_id "
                "JOIN artifacts a ON a.id=s.artifact_id JOIN artifacts target ON target.id=? "
                "WHERE e.action IN ('RESEARCH_READ','AUDIT_READ','FINAL_EXECUTED','DISCLOSED','EXTERNAL_EXPOSURE') "
                "AND (a.sha256=target.sha256 OR (s.dataset_identity=? AND s.start_date<=? AND s.end_date>=?)) LIMIT 1",
                (
                    sample["artifact_id"],
                    sample["dataset_identity"],
                    sample["end_date"],
                    sample["start_date"],
                ),
            ).fetchone()
            is not None
            or db.execute(
                "SELECT 1 FROM events e JOIN artifacts a ON a.id=e.entity JOIN artifacts t ON t.id=? "
                "WHERE e.action='ARTIFACT_READ' AND a.sha256=t.sha256 LIMIT 1",
                (sample["artifact_id"],),
            ).fetchone()
            is not None
        )

    @staticmethod
    def sample_event(
        db, actor, sample, action, scope, candidate=None, plan=None, auth=None
    ):
        db.execute(
            "INSERT INTO sample_events(sample_id,actor,candidate_id,plan_id,authorization_id,action,scope,at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (sample, actor["id"], candidate, plan, auth, action, scope, now()),
        )
        ledger.event(
            db,
            actor["id"],
            action,
            sample,
            {
                "candidate": candidate,
                "plan": plan,
                "authorization": auth,
                "scope": scope,
            },
        )

    def record_sample_exposure(
        self, db, actor, sample_id, observed_at, evidence_id, why
    ):
        self.role(actor, "COMMANDER")
        sample = ledger.row(db, "samples", sample_id)
        proof = self.artifact(db, evidence_id, sample["task_id"])
        if proof["visibility"] != "CONTROL" or timestamp(observed_at) > timestamp(
            now()
        ):
            raise ControlError(
                "external exposure needs custodied evidence and a past timestamp"
            )
        observed_at = timestamp(observed_at).isoformat()
        reason(why)
        existing = db.execute(
            "SELECT seq FROM events WHERE action='EXPOSURE_EVIDENCE' AND entity=? "
            "AND json_extract(payload,'$.evidence_id')=? "
            "AND json_extract(payload,'$.observed_at')=?",
            (sample_id, evidence_id, observed_at),
        ).fetchone()
        if existing:
            trigger = existing["seq"]
        else:
            self.sample_event(
                db, actor, sample_id, "EXTERNAL_EXPOSURE", "outside broker"
            )
            trigger, _ = ledger.event(
                db,
                actor["id"],
                "EXPOSURE_EVIDENCE",
                sample_id,
                {"observed_at": observed_at, "evidence_id": evidence_id, "reason": why},
            )
        affected = db.execute(
            "SELECT a.seq FROM admissions a JOIN audit_plans p ON p.plan_id=a.plan_id "
            "JOIN samples s ON s.id=p.sample_id JOIN artifacts b ON b.id=s.artifact_id "
            "WHERE b.sha256=(SELECT sha256 FROM artifacts WHERE id=?) "
            "OR (s.dataset_identity=? AND s.start_date<=? AND s.end_date>=?)",
            (
                sample["artifact_id"],
                sample["dataset_identity"],
                sample["end_date"],
                sample["start_date"],
            ),
        ).fetchall()
        for approval in affected:
            qualification.invalidate(
                db,
                actor["id"],
                approval["seq"],
                "REVOKED",
                "SAMPLE_EXPOSURE",
                trigger,
                why,
            )
        return {"sample_id": sample_id, "status": "SEEN"}

    def access_sample(self, db, actor, sample_id):
        sample = ledger.row(db, "samples", sample_id)
        if actor["role"] not in {"RESEARCH", "AUDIT"} or sample["kind"] == "FINAL_TEST":
            raise ControlError("final sample uses independent one-time authorization")
        # Aliases must not turn sealed bytes or overlapping registered intervals into research data.
        found = db.execute(
            "SELECT 1 FROM samples s JOIN artifacts a ON a.id=s.artifact_id JOIN artifacts t ON t.id=? "
            "WHERE s.kind='FINAL_TEST' AND (a.sha256=t.sha256 OR "
            "(s.dataset_identity=? AND s.start_date<=? AND s.end_date>=?)) LIMIT 1",
            (
                sample["artifact_id"],
                sample["dataset_identity"],
                sample["end_date"],
                sample["start_date"],
            ),
        ).fetchone()
        if found:
            raise ControlError(
                "sample bytes or source window overlap a sealed final sample"
            )
        auth = self.permitted(db, actor, sample["task_id"], actor["role"])
        self.sample_event(
            db,
            actor,
            sample_id,
            f"{actor['role']}_READ",
            "sample bytes",
            auth=auth["id"],
        )
        item = self.artifact(db, sample["artifact_id"], sample["task_id"])
        raw = store.verify(self.objects, item["sha256"], item["size"]).read_bytes()
        return {
            "sample_id": sample_id,
            "body_base64": base64.b64encode(raw).decode("ascii"),
        }

    def lock_plan(self, db, actor, payload, sample_id):
        checked(payload, "audit_plan")
        snap = payload["snapshot"]
        task = snap["task_id"]
        process = self.permitted(db, actor, task, "AUDIT")
        cand = snap["candidate_id"]
        row, frozen = ledger.record(db, cand, "candidate", task_id=task)
        if frozen.get("evidence_scope") == "LOCAL_TECHNICAL":
            raise ControlError("local technical candidates use the V1.1 technical review path")
        sub, submitted = ledger.record(
            db, snap["submission_id"], "audit_submission", task_id=task
        )
        task_row = ledger.row(db, "tasks", task)
        if (
            submitted["candidate_id"] != cand
            or snap["candidate_sha256"] != row["sha256"]
            or snap["submission_sha256"] != sub["sha256"]
            or snap["task_sha256"] != task_row["sha256"]
        ):
            raise ControlError(
                "locked plan snapshot differs from broker-canonical research records"
            )
        if ledger.state(db, "candidate", cand) != "SUBMITTED" or actor["id"] in {
            row["owner"],
            sub["owner"],
        }:
            raise ControlError("independent audit requires a submitted candidate")
        if (
            payload["auditor_id"] != actor["id"]
            or row["owner"] not in payload["research_actor_ids"]
            or actor["id"] in payload["research_actor_ids"]
            or payload["process_authorization_ref"] != process["id"]
        ):
            raise ControlError("plan actor or process authorization is inconsistent")
        if payload["status"] != "DRAFT" or payload["purpose"] != (
            "SYNTHETIC" if self.namespace == "test" else "INDEPENDENT_AUDIT"
        ):
            raise ControlError("broker only locks a draft in the matching namespace")
        keys = [
            (i["module"], i["dimension"])
            for i in payload["planned_checks"]
            if i["required"]
        ]
        all_checks = [i["check_key"] for i in payload["planned_checks"]]
        if (
            set(keys) != admission.REQUIRED
            or len(keys) != len(set(keys))
            or len(set(all_checks)) != len(all_checks)
        ):
            raise ControlError(
                "mandatory audit modules and unique plan checks required"
            )
        if not next(
            spec
            for spec in payload["planned_checks"]
            if spec["module"] == "A4" and spec["required"]
        )["statistical_design"]:
            raise ControlError("A4 requires a registered primary statistical design")
        sample = ledger.row(db, "samples", sample_id)
        if confirmation_registry.used_by_v11(db, sample):
            raise ControlError(
                "V1.1 reserved final sample cannot use a legacy audit plan"
            )
        final = payload["final_sample"]
        approved = json.loads(task_row["payload"])["sample_policy"]["final_test"]
        if (
            sample["task_id"] != task
            or sample["kind"] != "FINAL_TEST"
            or sample["version"] != final["version"]
            or final["definition_ref"] != approved["definition_ref"]
            or final["exposure_at_lock"] != "UNSEEN"
            or approved["exposure"] != "UNSEEN"
            or self.sample_seen(db, sample)
        ):
            raise ControlError(
                "independent final sample is unavailable or was already seen"
            )
        at = now()
        locked = {**payload, "status": "LOCKED", "created_at": at, "locked_at": at}
        checked(locked, "audit_plan")
        key = self.insert_record(db, actor, task, locked, cand)
        db.execute(
            "INSERT INTO audit_plans VALUES(?,?,?,?,?,?)",
            (key, cand, sample_id, actor["id"], at, digest(locked)),
        )
        ledger.transition(
            db,
            actor["id"],
            "candidate",
            cand,
            "SUBMITTED",
            "AUDITING",
            "independent audit plan locked",
        )
        return {"plan_id": key, "locked_at": at, "sha256": digest(locked)}

    def execute_final(self, db, actor, plan_id):
        plan = db.execute(
            "SELECT * FROM audit_plans WHERE plan_id=?", (plan_id,)
        ).fetchone()
        if not plan or plan["auditor"] != actor["id"]:
            raise ControlError("locked plan belongs to another auditor")
        sample = ledger.row(db, "samples", plan["sample_id"])
        self.permitted(db, actor, sample["task_id"], "AUDIT")
        if self.namespace == "production":
            raise ControlError(
                "production holdout requires an approved isolated audit worker"
            )
        if confirmation_registry.used_by_v11(db, sample):
            raise ControlError("V1.1 reserved final sample cannot use legacy execution")
        auth = self.permitted(db, actor, sample["task_id"], "FINAL_EXECUTION", plan_id)
        if ledger.state(
            db, "candidate", plan["candidate_id"]
        ) != "AUDITING" or self.sample_seen(db, sample):
            raise ControlError("final sample overlap or repeat execution")
        self.sample_event(
            db,
            actor,
            sample["id"],
            "FINAL_EXECUTED",
            "one authorized bytes release",
            candidate=plan["candidate_id"],
            plan=plan_id,
            auth=auth["id"],
        )
        item = self.artifact(db, sample["artifact_id"], sample["task_id"])
        raw = store.verify(self.objects, item["sha256"], item["size"]).read_bytes()
        return {
            "sample_id": sample["id"],
            "body_base64": base64.b64encode(raw).decode("ascii"),
        }

    def disclose(self, db, actor, plan_id, summary):
        plan = db.execute(
            "SELECT * FROM audit_plans WHERE plan_id=?", (plan_id,)
        ).fetchone()
        if not plan or actor["id"] != plan["auditor"]:
            raise ControlError("audit identity does not match plan")
        sample = ledger.row(db, "samples", plan["sample_id"])
        self.permitted(db, actor, sample["task_id"], "AUDIT")
        auth = self.permitted(db, actor, sample["task_id"], "FINAL_DISCLOSE", plan_id)
        if not db.execute(
            "SELECT 1 FROM sample_events WHERE plan_id=? AND action='FINAL_EXECUTED'",
            (plan_id,),
        ).fetchone():
            raise ControlError("cannot disclose an unexecuted sample")
        if set(summary) != {"disposition"} or summary["disposition"] not in {
            "PENDING_EVIDENCE",
            "OBSERVATION",
            "REJECTED",
        }:
            raise ControlError(
                "disclosure supports only restricted disposition metadata"
            )
        self.sample_event(
            db,
            actor,
            sample["id"],
            "DISCLOSED",
            "disposition only",
            candidate=plan["candidate_id"],
            plan=plan_id,
            auth=auth["id"],
        )
        return self.store_artifact(
            db,
            actor,
            sample["task_id"],
            canonical(summary).encode(),
            "DISCLOSURE",
            "audit-disclosure",
        )

    def _assigned_plan(self, db, actor, plan_id, kind="audit_plan"):
        plan = db.execute(
            "SELECT * FROM audit_plans WHERE plan_id=?", (plan_id,)
        ).fetchone()
        if not plan or plan["auditor"] != actor["id"]:
            raise ControlError("audit operation requires the assigned independent peer")
        rec, payload = ledger.record(db, plan_id, kind)
        self.permitted(db, actor, rec["task_id"], "AUDIT")
        if ledger.state(db, "candidate", plan["candidate_id"]) != "AUDITING":
            raise ControlError("audit has closed")
        return plan, rec, payload

    @staticmethod
    def test_matrix():
        matrix = admission.load_matrix()
        params = {"alpha": 0.05, "fixture": "synthetic"}
        matrix["methods"]["synthetic-confirmation"] = {
            "method_id": "synthetic-confirmation",
            "policy_version": "1.0",
            "implementation_version": "test-1",
            "dependencies": {},
            "numeric_validation": "REFERENCE_VERIFIED",
            "applicability_validation": "VERIFIED",
            "uses": ["CONFIRMATORY"],
            "data_types": ["SYNTHETIC"],
            "approvals": [
                {
                    "namespace": "test",
                    "policy_version": "1.0",
                    "config_sha256": digest(params),
                    "commander_approval_ref": "synthetic approval",
                    "independent_verification_ref": "fixture",
                    "calibration_ref": "fixture",
                }
            ],
        }
        return matrix

    def test_method(self, db, actor, plan_id, method_id):
        if self.namespace != "test":
            raise ControlError("synthetic receipts cannot be produced in production")
        plan, record, body = self._assigned_plan(db, actor, plan_id)
        matrix = self.test_matrix()
        if method_id not in {*admission.NUMERIC_ONLY, "synthetic-confirmation"}:
            raise ControlError("unknown test method")
        if not any(
            check["method"] == method_id
            and (check["statistical_design"] or {}).get("alpha") == 0.05
            for check in body["planned_checks"]
        ):
            raise ControlError(
                "synthetic receipt requires the matching locked fixture configuration"
            )
        if not db.execute(
            "SELECT 1 FROM sample_events WHERE plan_id=? AND action='FINAL_EXECUTED'",
            (plan_id,),
        ).fetchone():
            raise ControlError("no authorized final sample release for this plan")
        method = matrix["methods"][method_id]
        item = self.store_artifact(
            db,
            actor,
            record["task_id"],
            canonical(
                {"test": True, "method_id": method_id, "plan_id": plan_id}
            ).encode(),
            "AUDIT",
            "synthetic-method",
        )
        receipt = {
            "method_id": method_id,
            "implementation_version": method["implementation_version"],
            "dependencies": method["dependencies"],
            "parameters": {"alpha": 0.05, "fixture": "synthetic"},
            "data_type": "SYNTHETIC",
            "provenance": "BROKER_RUN",
            "execution_status": "SUCCEEDED",
        }
        key = new_id("method")
        db.execute(
            "INSERT INTO method_receipts VALUES(?,?,?,?,?,?)",
            (
                key,
                record["task_id"],
                plan_id,
                actor["id"],
                item["artifact_id"],
                canonical(receipt),
            ),
        )
        ledger.event(
            db,
            actor["id"],
            "TEST_METHOD",
            key,
            {"method": method_id, "plan": plan_id, "sha256": digest(receipt)},
        )
        return {"receipt_id": key, "artifact_id": item["artifact_id"]}

    def record_finding(
        self,
        db,
        actor,
        payload,
        evidence_map,
        confirmatory_receipts,
        objective_checks=None,
    ):
        checked(payload, "audit_check")
        plan, record, body = self._assigned_plan(db, actor, payload["plan_id"])
        task = record["task_id"]
        expected = next(
            (
                item
                for item in body["planned_checks"]
                if item["check_key"] == payload["check_key"]
            ),
            None,
        )
        if (
            not expected
            or not expected["required"]
            or (expected["module"], expected["dimension"], expected["method"])
            != (payload["module"], payload["dimension"], payload["method_used"])
        ):
            raise ControlError(
                "finding is outside the locked method and required audit check"
            )
        if payload["purpose"] != body["purpose"] or set(evidence_map) != set(
            payload["evidence_ids"]
        ):
            raise ControlError(
                "evidence references or purpose differ from the Phase 03 record"
            )
        for evidence_id, location in evidence_map.items():
            artifact = self.artifact(db, location, task)
            if artifact["visibility"] == "HOLDOUT":
                raise ControlError(
                    "raw final samples do not belong in the audit evidence package"
                )
        for key in confirmatory_receipts:
            item = ledger.row(db, "method_receipts", key)
            if item["actor"] != actor["id"] or item["plan_id"] != plan["plan_id"]:
                raise ControlError("method receipt does not belong to the audit plan")
            if item["evidence_id"] not in evidence_map.values():
                raise ControlError("method receipt evidence absent from the finding")
            if json.loads(item["body"])["method_id"] != payload["method_used"]:
                raise ControlError("method receipt conflicts with the locked finding")
        if payload["first_results_access_at"] and timestamp(
            payload["first_results_access_at"]
        ) < timestamp(plan["locked_at"]):
            raise ControlError("finding relies on pre-lock results")
        if payload["status"] in {"PASS", "FAIL"} and expected["statistical_design"]:
            if not payload["first_results_access_at"] or not payload["measurements"]:
                raise ControlError("confirmatory finding needs dated measurements")
        task_row = ledger.row(db, "tasks", task)
        objectives = None
        if payload["module"] == "A8":
            task_payload = json.loads(task_row["payload"])
            expected_keys = {
                "return_objective",
                "risk_objective",
                "trade_frequency",
                "capital",
            } | {
                f"user_constraint:{i}"
                for i in range(len(task_payload["user_constraints"]))
            }
            if objective_checks is not None:
                if (
                    set(objective_checks) != {"task_sha256", "checks"}
                    or objective_checks["task_sha256"] != task_row["sha256"]
                    or set(objective_checks["checks"]) != expected_keys
                ):
                    raise ControlError(
                        "objective verdict must cover every locked task constraint"
                    )
                if set(objective_checks["checks"].values()) - {
                    "PASS",
                    "FAIL",
                    "INCONCLUSIVE",
                }:
                    raise ControlError("invalid constraint verdict")
                objectives = objective_checks
        elif objective_checks is not None:
            raise ControlError("task objectives must be recorded in A8")
        check_id = self.insert_record(db, actor, task, payload, plan["plan_id"])
        finding = {
            "evidence_map": evidence_map,
            "confirmatory_receipts": confirmatory_receipts,
            "objectives": objectives,
        }
        db.execute(
            "INSERT INTO audit_findings VALUES (?,?,?,?,?,?,?)",
            (
                plan["plan_id"],
                payload["module"],
                payload["dimension"],
                actor["id"],
                check_id,
                canonical(finding),
                now(),
            ),
        )
        return {"check_id": check_id}

    def verify_freeze(self, db, candidate, task):
        row, record = ledger.record(db, candidate, "candidate", task_id=task)
        frozen = db.execute(
            "SELECT * FROM freezes WHERE candidate_id=?", (candidate,)
        ).fetchone()
        if (
            not frozen
            or frozen["index_sha"] != digest(record)
            or row["sha256"] != digest(record)
        ):
            return "MISMATCH"
        expected = {
            entry["path"]: (entry["role"], entry["sha256"])
            for entry in record["file_manifest"]
        }
        rows = db.execute(
            "SELECT * FROM freeze_files WHERE candidate_id=?", (candidate,)
        ).fetchall()
        if set(expected) != {entry["path"] for entry in rows}:
            return "MISSING"
        for item in rows:
            try:
                artifact = self.artifact(db, item["artifact_id"], task)
                if (item["role"], artifact["sha256"]) != expected[item["path"]]:
                    return "MISMATCH"
            except ControlError as exc:
                return "MISMATCH" if "hash mismatch" in str(exc) else "MISSING"
        return "VERIFIED"

    @staticmethod
    def admission_history(db, task, frozen):
        experiments, results, _ = Service.task_history(db, task)
        frozen_experiments = set(frozen["experiment_ids"])
        frozen_results = set(frozen["result_ids"])
        original_results = [
            ledger.record(db, key, "experiment_result", task_id=task)[1]["experiment_id"]
            for key in sorted(frozen_results & results)
        ]
        later = sorted(experiments - frozen_experiments)
        return {
            "frozen_records_complete": (
                bool(frozen_experiments)
                and frozen_experiments <= experiments
                and len(original_results) == len(frozen_results) == len(frozen_experiments)
                and set(original_results) == frozen_experiments
            ),
            "later_same_task_experiment_ids": later,
            "status": (
                "REVIEW_REQUIRED" if later or results - frozen_results else "NO_ADDITIONAL_WITHIN_TASK"
            ),
            "cross_task_search": "INCONCLUSIVE",
        }

    def admit(self, db, actor, plan_id):
        if self.real_development_ledger:
            raise ControlError("real technical development candidates have no admission path")
        self.role(actor, "COMMANDER")
        plan = db.execute(
            "SELECT * FROM audit_plans WHERE plan_id=?", (plan_id,)
        ).fetchone()
        if not plan:
            raise ControlError("audit plan required")
        cand = plan["candidate_id"]
        row, plan_body = ledger.record(db, plan_id, "audit_plan")
        task = row["task_id"]
        if ledger.state(db, "candidate", cand) != "AUDITING":
            raise ControlError("candidate audit is not active")
        frozen_actor, frozen = ledger.record(db, cand, "candidate", task_id=task)
        _, subject = ledger.record(
            db, frozen["subject_id"], "strategy", "portfolio", task_id=task
        )
        components = qualification.component_approvals(db, subject)
        auditor = ledger.row(db, "actors", plan["auditor"])
        independent = (
            auditor["role"] == "AUDIT" and auditor["id"] != frozen_actor["owner"]
        )
        try:
            permit = self.permitted(db, auditor, task, "AUDIT")
            independent = (
                independent and permit["id"] == plan_body["process_authorization_ref"]
            )
        except ControlError:
            independent = False
        snapshot = {
            "namespace": self.namespace,
            "policy_version": plan_body["policy_version"],
            "integrity": self.verify_freeze(db, cand, task),
            "checks": [],
            "independent_authorized": independent,
            "release_authorized": False,
            "task_objectives_satisfied": False,
            "component_qualifications": components is not None,
        }
        if self.namespace == "test":
            try:
                self.permitted(db, actor, task, "ADMIT_TEST", cand)
                snapshot["release_authorized"] = True
            except ControlError:
                pass
        history = self.admission_history(db, task, frozen)
        snapshot["history_complete"] = history["frozen_records_complete"]
        snapshot["continuing_search_review_required"] = history["status"] == "REVIEW_REQUIRED"
        final_event = db.execute(
            "SELECT seq FROM sample_events WHERE plan_id=? AND actor=? AND candidate_id=? AND action='FINAL_EXECUTED'",
            (plan_id, auditor["id"], cand),
        ).fetchone()
        final_sample = ledger.row(db, "samples", plan["sample_id"])
        external_exposure = db.execute(
            "SELECT 1 FROM sample_events e JOIN samples s ON s.id=e.sample_id "
            "JOIN artifacts a ON a.id=s.artifact_id JOIN artifacts f ON f.id=? "
            "WHERE e.action='EXTERNAL_EXPOSURE' AND (a.sha256=f.sha256 OR "
            "(s.dataset_identity=? AND s.start_date<=? AND s.end_date>=?)) LIMIT 1",
            (
                final_sample["artifact_id"],
                final_sample["dataset_identity"],
                final_sample["end_date"],
                final_sample["start_date"],
            ),
        ).fetchone()
        snapshot["final_sample_verified"] = (
            final_event is not None and external_exposure is None
        )
        specs = {item["check_key"]: item for item in plan_body["planned_checks"]}
        for finding in db.execute(
            "SELECT * FROM audit_findings WHERE plan_id=?", (plan_id,)
        ):
            _, check = ledger.record(
                db, finding["check_record_id"], "audit_check", task_id=task
            )
            detail = json.loads(finding["body"])
            spec = specs[check["check_key"]]
            verified = bool(detail["evidence_map"])
            for key in detail["evidence_map"].values():
                try:
                    self.artifact(db, key, task)
                except ControlError:
                    verified = False
            independent_check = finding["actor"] == auditor["id"]
            receipts = [
                json.loads(ledger.row(db, "method_receipts", key)["body"])
                for key in detail["confirmatory_receipts"]
            ]
            na = (
                check["module"] == "A3"
                and subject["kind"] == "strategy"
                and not subject["factor_ids"]
                and spec["non_applicability_rule"] == "NO_FACTOR_COMPONENT_OR_CLAIM"
                or check["module"] == "A7"
                and subject["kind"] == "strategy"
                and spec["non_applicability_rule"]
                == "STANDALONE_STRATEGY_NO_PORTFOLIO_CLAIM"
            )
            snapshot["checks"].append(
                {
                    "module": check["module"],
                    "dimension": check["dimension"],
                    "finding": check["status"],
                    "verified_evidence": verified,
                    "independent": independent_check,
                    "requires_confirmation": (
                        spec["statistical_design"] is not None
                        or check["method_used"] in admission.NUMERIC_ONLY
                    ),
                    "applicability_proven": na,
                    "method_receipts": receipts,
                }
            )
            if (
                check["module"] == "A8"
                and detail["objectives"]
                and verified
                and independent_check
            ):
                snapshot["task_objectives_satisfied"] = set(
                    detail["objectives"]["checks"].values()
                ) == {"PASS"}
        matrix = (
            self.test_matrix() if self.namespace == "test" else admission.load_matrix()
        )
        outcome = admission.decide(snapshot, matrix)
        outcome["matrix_sha256"] = digest(matrix)
        outcome["candidate_id"] = cand
        outcome["plan_id"] = plan_id
        outcome["freeze_integrity"] = snapshot["integrity"]
        outcome["research_history"] = history
        approval = db.execute(
            "INSERT INTO admissions(candidate_id,plan_id,actor,body,at) VALUES(?,?,?,?,?)",
            (cand, plan_id, actor["id"], canonical(outcome), now()),
        ).lastrowid
        if outcome["status"] in {"REJECTED", "TEST_APPROVED"}:
            ledger.transition(
                db,
                actor["id"],
                "candidate",
                cand,
                "AUDITING",
                outcome["status"],
                "admission gate",
            )
        trigger, _ = ledger.event(
            db, actor["id"], "ADMISSION", cand, outcome | {"admission_seq": approval}
        )
        if outcome["status"] in {"TEST_APPROVED", "ELIGIBLE"}:
            qualification.append(db, actor["id"], approval, "ACTIVE", trigger)
            db.executemany(
                "INSERT INTO qualification_components VALUES(?,?)",
                [(approval, component) for component in components],
            )
        return outcome

    def qualification_status(self, db, actor, candidate_id):
        row, _ = ledger.record(db, candidate_id, "candidate")
        if actor["role"] != "COMMANDER":
            self.permitted(db, actor, row["task_id"], actor["role"])
        result = qualification.current(db, candidate_id)
        active_instance = (
            ledger.operating_status(ledger.instance(db), self.db) == "ACTIVE"
        )
        return result | {
            "effective": (
                active_instance
                and result["status"] == "ACTIVE"
                and (self.namespace == "test" or admission.PRODUCTION_RELEASED)
            ),
            "namespace": self.namespace,
        }

    def invalidate_qualification(
        self, db, actor, candidate_id, status, cause, evidence_id, why
    ):
        self.role(actor, "COMMANDER")
        candidate, _ = ledger.record(db, candidate_id, "candidate")
        proof = self.artifact(db, evidence_id, candidate["task_id"])
        if (
            status not in qualification.INACTIVE
            or cause not in qualification.EVIDENCE_CAUSES
        ):
            raise ControlError("unknown qualification disposition or evidence cause")
        if proof["visibility"] != "CONTROL":
            raise ControlError(
                "qualification invalidation requires commander-custodied evidence"
            )
        reason(why)
        current = qualification.current(db, candidate_id)
        if current["status"] in {"ACTIVE", "SUSPENDED"} and current["status"] != status:
            trigger, _ = ledger.event(
                db,
                actor["id"],
                "QUALIFICATION_EVIDENCE",
                candidate_id,
                {
                    "cause": cause,
                    "evidence_id": evidence_id,
                    "sha256": proof["sha256"],
                    "reason": why,
                },
            )
            qualification.invalidate(
                db, actor["id"], current["admission_seq"], status, cause, trigger, why
            )
        return self.qualification_status(db, actor, candidate_id)

    def status(self, db, actor, task_id):
        if actor["role"] != "COMMANDER":
            self.permitted(db, actor, task_id, actor["role"])
        ledger.row(db, "tasks", task_id)
        counts = self.budget_state(db, task_id)
        attempts = {
            r["id"]: ledger.state(db, "attempt", r["id"])
            for r in db.execute("SELECT id FROM attempts WHERE task_id=?", (task_id,))
        }
        return {
            "namespace": self.namespace,
            "task": task_id,
            **({"execution_states": {key: self.execution_state(db, key) for key in attempts}}
               if self.real_development_ledger else {}),
            "state": ledger.state(db, "task", task_id),
            "budget": counts,
            "attempts": attempts,
            "production_release": admission.PRODUCTION_RELEASED,
            "instance_status": ledger.operating_status(ledger.instance(db), self.db),
        }

    def checkpoint(self, db, actor):
        self.role(actor, "COMMANDER")
        return {
            "namespace": self.namespace,
            "head": ledger.verify_chain(db),
            "custody": "retain independently",
        }

    def dispatch(self, uid, attempt_id, scenario=None):
        """Commit the single claim before execution; uncertainty leaves all holds in place."""
        if scenario is not None and scenario not in {"SUCCEEDED", "FAILED", "UNKNOWN"}:
            raise ControlError("unknown synthetic scenario")
        evaluation_status = {}
        with ledger.transaction(self.db) as db:
            ledger.require_active(db, self.db)
            actor = self.actor(db, uid)
            attempt = ledger.row(db, "attempts", attempt_id)
            self.permitted(db, actor, attempt["task_id"], "RESEARCH")
            if attempt["actor"] != actor["id"]:
                raise ControlError("attempt owner mismatch")
            current = ledger.state(db, "attempt", attempt_id)
            if current != "RESERVED":
                existing = {"attempt_id": attempt_id, "state": current, "duplicate": True}
                if attempt["recipe"] == development.RECIPE:
                    existing["execution_state"] = self.execution_state(db, attempt_id)
                return existing
            if ledger.state(db, "task", attempt["task_id"]) != "ACTIVE":
                raise ControlError("task cannot dispatch while stopped")
            for member in db.execute(
                "SELECT experiment_id FROM attempt_experiments WHERE attempt_id=?",
                (attempt_id,),
            ):
                _, experiment = ledger.record(db, member["experiment_id"], "experiment")
                self.require_open_branch(db, attempt["task_id"], experiment)
            if attempt["recipe"] == "NATIVE_SMOKE_FIXED":
                self.permitted(
                    db,
                    actor,
                    attempt["task_id"],
                    "EXECUTE_REVIEWED_NATIVE",
                    attempt["scope"],
                )
                if scenario is not None or not self.control_boundary_ready:
                    raise ControlError(
                        "native recipe requires real isolated broker custody"
                    )
            elif self.namespace != "test":
                raise ControlError("synthetic execution prohibited in production")
            reserved = self.reservation(db, attempt_id)
            if attempt["recipe"] == development.RECIPE:
                if scenario is not None:
                    raise ControlError("synthetic outcomes cannot drive real provider execution")
                job = development.load_job(self, db, actor, attempt, reserved)
                locked = job[0]
                self.sample_event(
                    db, actor, locked["sample_id"], "RESEARCH_READ", f"development {attempt_id}",
                    auth=locked["authorization_id"],
                )
            if attempt["recipe"] == dynamic.RECIPE:
                if scenario is not None:
                    raise ControlError("dynamic outcomes are produced by the worker")
                sample, locked, job = dynamic.load_job(self, db, actor, attempt, reserved)
                self.sample_event(
                    db, actor, sample["id"], "RESEARCH_READ", f"dynamic {attempt_id}",
                    auth=locked["authorization_id"],
                )
            ledger.transition(
                db,
                actor["id"],
                "attempt",
                attempt_id,
                "RESERVED",
                "STARTED",
                "dispatch claimed once",
            )
        if attempt["recipe"] == "SIMULATED":
            execution = scenario or "SUCCEEDED"
            raw = {
                "synthetic-output.txt": f"synthetic attempt {attempt_id} {execution}".encode()
            }
            actual = {
                **reserved,
                "storage_bytes": sum(map(len, raw.values())),
                "compute_seconds": 1,
                "fees_minor": 0,
                "data_units": 0,
            }
            remote_id = new_id("simrun") if execution == "SUCCEEDED" else None
        elif attempt["recipe"] == dynamic.RECIPE:
            execution, raw, actual, evaluation_status = dynamic.execute(job, locked, reserved)
            remote_id = None
        else:
            from control.remote import run_native

            try:
                runner = partial(development.run, job=job) if attempt["recipe"] == development.RECIPE else run_native
                execution, remote_id, raw, actual = runner(self.root, attempt_id, reserved)
            except (ControlError, ValueError, OSError) as exc:
                # A failure might occur after a provider request; only a separately grounded reconciliation releases holds.
                execution, remote_id, actual = "UNKNOWN", None, reserved
                raw = {
                    "worker-error.txt": f"worker state not established: {type(exc).__name__}".encode()
                }
        with ledger.transaction(self.db) as db:
            ledger.require_active(db, self.db)
            if ledger.state(db, "attempt", attempt_id) != "STARTED":
                # Recovery took ownership while the provider was still responding.
                state = ledger.state(db, "attempt", attempt_id)
                for name, data in raw.items():
                    charged = state in TERMINAL
                    self.store_artifact(
                        db,
                        actor,
                        attempt["task_id"],
                        data,
                        "CONTROL",
                        "late-receipt",
                        attempt_id,
                        charge=False,
                    )
                    if charged:
                        ledger.post_budget(
                            db,
                            attempt["task_id"],
                            attempt_id,
                            "storage_bytes",
                            0,
                            len(data),
                            "LATE_STORE",
                            "retained a post-settlement receipt",
                        )
                        if ledger.resource_state(
                            db, attempt["task_id"], "storage_bytes"
                        )["remaining"] < 0 and (
                            ledger.state(db, "task", attempt["task_id"]) == "ACTIVE"
                        ):
                            ledger.transition(
                                db,
                                actor["id"],
                                "task",
                                attempt["task_id"],
                                "ACTIVE",
                                "STOPPED",
                                "late receipt exceeds storage limit",
                            )
                    ledger.event(
                        db,
                        actor["id"],
                        "LATE_RECEIPT",
                        attempt_id,
                        {"file": name, "remote_id": remote_id},
                    )
                return {"attempt_id": attempt_id, "state": state, "late_receipt": True}
            artifacts = {}
            for name, data in raw.items():
                purpose = (
                    ("native-export" if name in EXPORTS else "native-receipt")
                    if attempt["recipe"] in {"NATIVE_SMOKE_FIXED", development.RECIPE}
                    else "dynamic-synthetic-result" if attempt["recipe"] == dynamic.RECIPE
                    else "synthetic-run"
                )
                item = self.store_artifact(
                    db,
                    actor,
                    attempt["task_id"],
                    data,
                    "RESEARCH",
                    purpose,
                    attempt_id,
                    charge=False,
                )
                artifacts[name] = item["artifact_id"]
                ledger.event(
                    db,
                    actor["id"],
                    "RUN_FILE",
                    attempt_id,
                    {"file": name, "artifact_id": item["artifact_id"]},
                )
            if execution == "UNKNOWN":
                if remote_id:
                    db.execute(
                        "INSERT INTO remote_runs VALUES (?,?,?,?)",
                        (attempt_id, "SUPERMIND", remote_id, now()),
                    )
                ledger.transition(
                    db,
                    actor["id"],
                    "attempt",
                    attempt_id,
                    "STARTED",
                    "UNKNOWN",
                    "provider state or usage unresolved",
                )
                return {
                    "attempt_id": attempt_id,
                    "state": "UNKNOWN",
                    **({"execution_state": self.execution_state(db, attempt_id)}
                       if attempt["recipe"] == development.RECIPE else {}),
                    "artifacts": artifacts,
                    "remote_id": remote_id,
                }
            for experiment, status in evaluation_status.items():
                ledger.event(
                    db, actor["id"], "DYNAMIC_EVALUATION", experiment, {
                        "attempt_id": attempt_id, "status": status,
                        "artifact_id": artifacts[f"{experiment}.json"],
                    },
                )
            verdict = self.settle(
                db,
                actor,
                attempt,
                execution,
                actual,
                "STARTED",
                "bounded worker finished",
                remote_id,
            )
            return {
                **verdict, "artifacts": artifacts, "remote_id": remote_id,
                **({"evaluations": evaluation_status} if evaluation_status else {}),
            }
