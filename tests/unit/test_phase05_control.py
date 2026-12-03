from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import base64
import json
import os
import re
import socket
import sqlite3
import threading

import pytest

from control import continuity, custody, ledger, qualification, store
from control.canonical import ControlError, digest, now
from control.service import Service
from control.socket_server import Broker, peer_uid, request
from scripts.validate_research_contract import read_record

ROOT = Path(__file__).resolve().parents[2]
RESEARCH_TEMPLATE = ROOT / "tasks/templates"
AUDIT_TEMPLATE = ROOT / "tests/fixtures/audit"
ADMIN, RESEARCH, AUDIT = 10010, 10011, 10012
EXPIRES = "2099-01-01T00:00:00Z"
RESOURCES = dict(
    remote_runs=1,
    backtests=1,
    compute_seconds=10,
    fees_minor=0,
    data_units=1,
    storage_bytes=1024,
)


def template(name):
    return read_record(RESEARCH_TEMPLATE / f"{name}.template.yaml")


class Fixture:
    def __init__(self, root, *, remote_limit=3, service=None, suffix=""):
        if service is None:
            root.mkdir(mode=0o700)
            ledger.initialize(
                root / "ledger.sqlite3",
                "test",
                [
                    ("commander", ADMIN, "COMMANDER"),
                    ("research", RESEARCH, "RESEARCH"),
                    ("auditor", AUDIT, "AUDIT"),
                ],
            )
            service = Service(root)
        self.service = service
        self.suffix = suffix
        self.task = self.namespaced(template("research_task"))
        self.task["budget"]["limits"].update(
            remote_runs=remote_limit, candidates=8, freezes=2
        )
        self.task_id = self.task["id"]
        self.call(
            ADMIN,
            "create_task",
            payload=self.task,
            extensions={"data_units": 20, "storage_bytes": 200_000},
            approval_ref="approved synthetic task",
        )
        self.research_grant = self.grant("research", "RESEARCH", "*")
        self.audit_grant = self.grant("auditor", "AUDIT", "*")
        self.call(RESEARCH, "register", payload=self.namespaced(template("hypothesis")))
        self.call(RESEARCH, "register", payload=self.namespaced(template("factor")))
        self.code = self.upload(
            RESEARCH, b"frozen synthetic strategy", "RESEARCH", "code"
        )
        self.config = self.upload(
            RESEARCH, b"frozen synthetic configuration", "RESEARCH", "config"
        )
        self.strategy = self.namespaced(template("strategy"))
        self.strategy.update(
            code_version=self.code["sha256"], config_version=self.config["sha256"]
        )
        self.call(RESEARCH, "register", payload=self.strategy)
        self.exp = self.make_experiment(
            self.strategy["id"], self.namespaced("exp-sim-strategy")
        )

    def namespaced(self, value):
        if not self.suffix:
            return value
        if isinstance(value, dict):
            return {key: self.namespaced(element) for key, element in value.items()}
        if isinstance(value, list):
            return [self.namespaced(element) for element in value]
        if isinstance(value, str) and re.fullmatch(
            r"(?:task|hyp|fac|str|exp|res|cand|audsub|aplan|acheck|aev)-[a-z0-9-]+",
            value,
        ):
            return f"{value}-{self.suffix}"
        return value

    def call(self, uid, operation, **args):
        return self.service.call(uid, operation, args)

    def grant(self, who, action, scope):
        return self.call(
            ADMIN,
            "grant",
            task_id=self.task_id,
            subject=who,
            action=action,
            scope=scope,
            expires_at=EXPIRES,
            why="synthetic authorized scope",
        )["authorization_id"]

    def upload(self, uid, raw, visibility, purpose):
        return self.call(
            uid,
            "upload",
            task_id=self.task_id,
            body_base64=base64.b64encode(raw).decode(),
            purpose=purpose,
            visibility=visibility,
        )

    def make_experiment(self, subject, exp_id):
        experiment = self.namespaced(template("experiment"))
        experiment.update(
            id=exp_id,
            subject_id=subject,
            status="REGISTERED",
            code_version=self.code["sha256"],
            config_version=self.config["sha256"],
        )
        self.call(RESEARCH, "register", payload=experiment)
        return experiment

    def reserve(self, request_id="request-first", experiment_ids=None):
        return self.call(
            RESEARCH,
            "reserve",
            task_id=self.task_id,
            request_id=request_id,
            experiment_ids=experiment_ids or [self.exp["id"]],
            recipe="SIMULATED",
            scope="synthetic",
            resources=RESOURCES,
        )

    def complete(self):
        reserved = self.reserve()
        self.completed = self.call(
            RESEARCH, "dispatch", attempt_id=reserved["attempt_id"]
        )
        result = self.namespaced(template("experiment_result"))
        result.update(
            code_version=self.exp["code_version"],
            config_version=self.exp["config_version"],
            remote_call_ids=[f"call-{self.completed['attempt_id']}"],
            native_backtest_ids=[self.completed["remote_id"]],
            compute_seconds=1,
        )
        self.call(RESEARCH, "register", payload=result)
        self.result = result
        return self.completed

    def freeze(self):
        self.complete()
        self.document = self.namespaced(template("candidate"))
        self.document.update(
            status="DRAFT",
            frozen_at=None,
            code_version=self.code["sha256"],
            config_version=self.config["sha256"],
            experiment_ids=[self.exp["id"]],
            result_ids=[self.result["id"]],
            native_backtest_ids=[self.completed["remote_id"]],
        )
        inputs = [
            ("CODE", "code.py", self.code["artifact_id"]),
            ("CONFIG", "config.json", self.config["artifact_id"]),
            (
                "DATA_DECLARATION",
                "data.json",
                self.upload(
                    RESEARCH, b"synthetic data declaration", "RESEARCH", "data"
                )["artifact_id"],
            ),
            (
                "EXPERIMENT_INDEX",
                "index.json",
                self.upload(
                    RESEARCH, b"synthetic experiment index", "RESEARCH", "index"
                )["artifact_id"],
            ),
            (
                "NATIVE_BACKTEST",
                "results.txt",
                self.completed["artifacts"]["synthetic-output.txt"],
            ),
        ]
        self.files = [
            dict(role=role, path=path, artifact_id=evid) for role, path, evid in inputs
        ]
        self.frozen = self.call(
            RESEARCH, "freeze", payload=self.document, files=self.files
        )
        return self.frozen

    def submit(self):
        self.freeze()
        submission = self.namespaced(template("audit_submission"))
        for key in (
            "experiment_ids",
            "result_ids",
            "native_backtest_ids",
            "code_version",
            "config_version",
        ):
            submission[key] = self.document[key]
        self.submission = self.call(RESEARCH, "submit", payload=submission)
        return self.submission

    def sample(
        self,
        sample_id="sample-final",
        artifact=None,
        dataset="dataset-abc",
        start="2001-01-02",
        end="2001-06-29",
    ):
        sample_id = f"{sample_id}-{self.suffix}" if self.suffix else sample_id
        if artifact is None:
            artifact = self.upload(
                ADMIN,
                f"artificial final sample bytes{self.suffix}".encode(),
                "HOLDOUT",
                "synthetic-sample",
            )
        self.call(
            ADMIN,
            "register_sample",
            task_id=self.task_id,
            sample_id=sample_id,
            artifact_id=artifact["artifact_id"],
            kind="FINAL_TEST",
            dataset_identity=dataset,
            version="sim-holdout-v1",
            start_date=start,
            end_date=end,
        )
        self.sample_artifact = artifact
        return sample_id

    def lock(self, method="synthetic-confirmation", *, sample_options=None):
        self.submit()
        sample = self.sample(**(sample_options or {}))
        plan = self.namespaced(read_record(AUDIT_TEMPLATE / "plan.yaml"))
        plan.update(
            status="DRAFT",
            locked_at=None,
            auditor_id="auditor",
            research_actor_ids=["research"],
            process_authorization_ref=self.audit_grant,
        )
        plan["snapshot"].update(
            task_sha256=digest(self.task),
            candidate_sha256=self.frozen["sha256"],
            submission_sha256=self.submission["sha256"],
        )
        a4 = next(spec for spec in plan["planned_checks"] if spec["module"] == "A4")
        a4["method"] = method
        self.plan = self.call(AUDIT, "lock_plan", payload=plan, sample_id=sample)
        return self.plan["plan_id"]

    def findings(self, method="synthetic-confirmation", *, sample_options=None):
        plan = self.lock(method, sample_options=sample_options)
        self.grant("auditor", "FINAL_EXECUTION", plan)
        self.call(AUDIT, "execute_final", plan_id=plan)
        proof = self.upload(
            AUDIT, b"synthetic audited original data", "AUDIT", "audit-proof"
        )
        method_info = self.call(AUDIT, "test_method", plan_id=plan, method_id=method)
        for path in sorted(AUDIT_TEMPLATE.glob("check-*.yaml")):
            check = self.namespaced(read_record(path))
            check["created_at"] = now()
            if check["first_results_access_at"]:
                check["first_results_access_at"] = now()
            check["plan_id"] = plan
            receipts = []
            evidence_id = proof["artifact_id"]
            objective_checks = None
            if check["module"] == "A4":
                check["method_used"] = method
                receipts = [method_info["receipt_id"]]
                evidence_id = method_info["artifact_id"]
            elif check["module"] == "A7":
                # Use an applicable synthetic finding here; A7 N/A has its own separate test.
                check.update(
                    status="PASS",
                    execution_status="SUCCEEDED",
                    applicability_basis=None,
                )
            elif check["module"] == "A8":
                objective_checks = {
                    "task_sha256": digest(self.task),
                    "checks": dict.fromkeys(
                        [
                            "return_objective",
                            "risk_objective",
                            "trade_frequency",
                            "capital",
                            "user_constraint:0",
                            "user_constraint:1",
                            "user_constraint:2",
                        ],
                        "PASS",
                    ),
                }
            self.call(
                AUDIT,
                "record_finding",
                payload=check,
                evidence_map={check["evidence_ids"][0]: evidence_id},
                confirmatory_receipts=receipts,
                objective_checks=objective_checks,
            )
        self.grant("commander", "ADMIT_TEST", self.frozen["candidate_id"])
        return plan


@pytest.fixture
def env(tmp_path):
    return Fixture(tmp_path / "state")


def test_transaction_idempotency_and_budget(env):
    a = env.reserve()
    retry = env.reserve()
    assert retry["attempt_id"] == a["attempt_id"] and retry["duplicate"]
    with pytest.raises(ControlError, match="request ID reused"):
        env.call(
            RESEARCH,
            "reserve",
            task_id=env.task_id,
            request_id="request-first",
            experiment_ids=[env.exp["id"]],
            recipe="SIMULATED",
            scope="synthetic",
            resources={**RESOURCES, "compute_seconds": 11},
        )
    expected = env.call(RESEARCH, "status", task_id=env.task_id)["budget"][
        "remote_runs"
    ]
    assert expected == {"limit": 3, "reserved": 1, "used": 0, "remaining": 2}
    done = env.call(RESEARCH, "dispatch", attempt_id=a["attempt_id"])
    assert (
        done["state"] == "SUCCEEDED"
        and env.call(RESEARCH, "dispatch", attempt_id=a["attempt_id"])["duplicate"]
    )
    status = env.call(RESEARCH, "status", task_id=env.task_id)
    assert status["budget"]["remote_runs"]["used"] == 1
    assert status["budget"]["remote_runs"]["reserved"] == 0


def test_parallel_quota_reservations_admit_one(tmp_path):
    env = Fixture(tmp_path / "state", remote_limit=1)
    other = deepcopy(env.strategy)
    other["id"] = "str-another"
    env.call(RESEARCH, "register", payload=other)
    exp = env.make_experiment(other["id"], "exp-another")
    with ThreadPoolExecutor(2) as pool:
        a = pool.submit(env.reserve, "request-a", [env.exp["id"]])
        b = pool.submit(env.reserve, "request-b", [exp["id"]])
        results = (a.result(), b.result())
    assert sorted(x.get("status") or x.get("state") for x in results) == [
        "RESERVED",
        "STOP",
    ]
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["remote_runs"][
            "reserved"
        ]
        == 1
    )


def test_unknown_keeps_hold_requires_independent_reconciliation(env):
    attempt = env.reserve()["attempt_id"]
    result = env.call(RESEARCH, "dispatch", attempt_id=attempt, scenario="UNKNOWN")
    assert result["state"] == "UNKNOWN"
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["remote_runs"][
            "reserved"
        ]
        == 1
    )
    with pytest.raises(ControlError, match="unresolved"):
        env.reserve("request-substitute")
    evidence = env.upload(
        ADMIN, b"synthetic provider recovery conclusion", "CONTROL", "recovery"
    )
    with pytest.raises(ControlError, match="COMMANDER"):
        env.call(
            RESEARCH,
            "reconcile",
            attempt_id=attempt,
            status="FAILED",
            actual=RESOURCES,
            evidence_id=evidence["artifact_id"],
            why="fake self release",
        )
    done = env.call(
        ADMIN,
        "reconcile",
        attempt_id=attempt,
        status="FAILED",
        actual=RESOURCES,
        evidence_id=evidence["artifact_id"],
        why="confirmed failure and consumed call",
    )
    assert done["state"] == "FAILED"
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["remote_runs"][
            "used"
        ]
        == 1
    )


def test_batch_preserves_search_count_and_resource_distinction(env):
    other = dict(env.strategy, id="str-other")
    env.call(RESEARCH, "register", payload=other)
    exp = env.make_experiment(other["id"], "exp-other")
    attempt = env.reserve("request-batch", [env.exp["id"], exp["id"]])["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=attempt)
    counts = env.call(RESEARCH, "status", task_id=env.task_id)["budget"]
    assert counts["candidates"]["used"] == 2 and counts["remote_runs"]["used"] == 1
    with ledger.transaction(env.service.db, write=False) as db:
        assert db.execute("SELECT COUNT(*) FROM attempt_experiments").fetchone()[0] == 2


def test_no_identity_authorization_or_direct_recipe_override(env):
    with pytest.raises(ControlError, match="peer UID"):
        env.call(99430, "status", task_id=env.task_id)
    with pytest.raises(ControlError, match="COMMANDER"):
        env.call(
            RESEARCH,
            "adjust_budget",
            task_id=env.task_id,
            resource="remote_runs",
            new_limit=50,
            approval_ref="fake",
            why="fake",
        )
    with pytest.raises(ControlError, match="unauthorized data scope"):
        env.call(
            RESEARCH,
            "reserve",
            task_id=env.task_id,
            request_id="request-scope",
            experiment_ids=[env.exp["id"]],
            recipe="SIMULATED",
            scope="foreign",
            resources=RESOURCES,
        )
    env.call(
        ADMIN, "revoke", authorization_id=env.research_grant, why="test revocation"
    )
    with pytest.raises(ControlError, match="authorization"):
        env.reserve()


def test_freeze_is_content_addressed_and_linked(env):
    candidate = env.freeze()
    with ledger.transaction(env.service.db) as db:
        _, frozen = ledger.record(db, candidate["candidate_id"], "candidate")
        assert frozen["file_manifest"][0]["sha256"] == env.code["sha256"]
        assert (
            env.service.verify_freeze(db, candidate["candidate_id"], env.task_id)
            == "VERIFIED"
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute(
                "UPDATE records SET body='{}' WHERE id=?", (candidate["candidate_id"],)
            )
    with pytest.raises(ControlError):
        env.call(RESEARCH, "freeze", payload=env.document, files=env.files)
    path = store.path_for(env.service.objects, env.code["sha256"])
    path.chmod(0o600)
    path.write_bytes(b"changed")
    with ledger.transaction(env.service.db, write=False) as db:
        assert (
            env.service.verify_freeze(db, candidate["candidate_id"], env.task_id)
            == "MISMATCH"
        )


def test_independent_handoff_closure_and_new_version(env):
    env.submit()
    cid = env.frozen["candidate_id"]
    with pytest.raises(ControlError, match="AUDIT"):
        env.call(RESEARCH, "audit_package", candidate_id=cid)
    package = env.call(AUDIT, "audit_package", candidate_id=cid)
    assert package["snapshot"]["candidate_sha256"] == env.frozen["sha256"]
    assert set(package["history"]) == {env.exp["id"], env.result["id"]}
    updated = {
        **env.document,
        "id": "cand-sim-fixed-v2",
        "candidate_version": 2,
        "supersedes_id": cid,
    }
    with pytest.raises(ControlError, match="prior handoff"):
        env.call(RESEARCH, "freeze", payload=updated, files=env.files)
    with pytest.raises(ControlError, match="COMMANDER"):
        env.call(RESEARCH, "close_audit", candidate_id=cid, why="avoid audit")
    env.call(
        ADMIN,
        "close_audit",
        candidate_id=cid,
        why="authorization for a corrected version",
    )
    new = env.call(RESEARCH, "freeze", payload=updated, files=env.files)
    with ledger.transaction(env.service.db, write=False) as db:
        assert ledger.state(db, "candidate", cid) == "SUPERSEDED"
        assert ledger.state(db, "candidate", new["candidate_id"]) == "FROZEN"
        assert env.service.verify_freeze(db, cid, env.task_id) == "VERIFIED"
        assert ledger.resource_state(db, env.task_id, "freezes")["used"] == 2


def test_stop_with_registered_unrun_trial_without_erasing_search(env):
    outcome = template("experiment_result")
    outcome.update(
        code_version=env.exp["code_version"],
        config_version=env.exp["config_version"],
        execution_status="NOT_RUN",
        remote_call_ids=[],
        native_backtest_ids=[],
        compute_seconds=0,
    )
    env.call(RESEARCH, "register", payload=outcome)
    with pytest.raises(ControlError, match="recorded outcome"):
        env.reserve()
    closed = env.call(
        RESEARCH,
        "close_research",
        task_id=env.task_id,
        why="deliver zero frozen candidates",
    )
    assert closed["experiments"] == 1
    counts = env.call(RESEARCH, "status", task_id=env.task_id)["budget"]
    assert counts["candidates"]["used"] == 1 and counts["remote_runs"]["used"] == 0


def test_frozen_native_artifact_must_come_from_declared_attempt(env):
    env.freeze()
    unrelated = env.upload(
        RESEARCH, b"arbitrary evidence supplied by caller", "RESEARCH", "not-a-run"
    )
    files = [
        {**item, "artifact_id": unrelated["artifact_id"]}
        if item["role"] == "NATIVE_BACKTEST"
        else item
        for item in env.files
    ]
    updated = {
        **env.document,
        "id": "cand-sim-fixed-v2",
        "candidate_version": 2,
        "supersedes_id": env.frozen["candidate_id"],
    }
    with pytest.raises(ControlError, match="captured by the broker"):
        env.call(RESEARCH, "freeze", payload=updated, files=files)


def test_final_sample_after_lock_once_no_raw_disclosure(env):
    plan = env.lock()
    with pytest.raises(ControlError, match="authorization"):
        env.call(AUDIT, "execute_final", plan_id=plan)
    with pytest.raises(ControlError):
        env.call(RESEARCH, "access_sample", sample_id="sample-final")
    with pytest.raises(ControlError, match="access path"):
        env.call(
            RESEARCH,
            "read_artifact",
            task_id=env.task_id,
            artifact_id=env.sample_artifact["artifact_id"],
        )
    env.grant("auditor", "FINAL_EXECUTION", plan)
    execution = env.call(AUDIT, "execute_final", plan_id=plan)
    assert (
        base64.b64decode(execution["body_base64"]) == b"artificial final sample bytes"
    )
    with pytest.raises(ControlError, match="overlap or repeat"):
        env.call(AUDIT, "execute_final", plan_id=plan)
    with pytest.raises(ControlError, match="authorization"):
        env.call(
            AUDIT, "disclose", plan_id=plan, summary={"disposition": "PENDING_EVIDENCE"}
        )
    env.grant("auditor", "FINAL_DISCLOSE", plan)
    with pytest.raises(ControlError, match="restricted disposition"):
        env.call(
            AUDIT,
            "disclose",
            plan_id=plan,
            summary={"disposition": "PENDING_EVIDENCE", "raw": "sample"},
        )
    release = env.call(
        AUDIT, "disclose", plan_id=plan, summary={"disposition": "PENDING_EVIDENCE"}
    )
    item = env.call(
        RESEARCH,
        "read_artifact",
        task_id=env.task_id,
        artifact_id=release["artifact_id"],
    )
    assert json.loads(base64.b64decode(item["body_base64"])) == {
        "disposition": "PENDING_EVIDENCE"
    }


def test_final_alias_shared_source_cannot_reset_exposure(env):
    plan = env.lock()
    env.grant("auditor", "FINAL_EXECUTION", plan)
    env.call(AUDIT, "execute_final", plan_id=plan)
    env.sample("sample-renamed", dataset="label-changed")
    with ledger.transaction(env.service.db, write=False) as db:
        assert env.service.sample_seen(db, ledger.row(db, "samples", "sample-renamed"))


def test_later_discovery_of_external_exposure_disqualifies_final_evidence(env):
    plan = env.findings()
    proof = env.upload(
        ADMIN, b"synthetic signed external chronology", "CONTROL", "exposure-evidence"
    )
    env.call(
        ADMIN,
        "record_sample_exposure",
        sample_id="sample-final",
        observed_at="2001-07-01T00:00:00Z",
        evidence_id=proof["artifact_id"],
        why="discovered external contact",
    )
    verdict = env.call(ADMIN, "admit", plan_id=plan)
    assert (
        verdict["status"] == "PENDING_EVIDENCE" and "final_sample" in verdict["blocked"]
    )


@pytest.mark.parametrize(
    "method,status",
    [("synthetic-confirmation", "TEST_APPROVED"), ("hac", "PENDING_EVIDENCE")],
)
def test_full_workflow_admission(env, method, status):
    plan = env.findings(method)
    result = env.call(ADMIN, "admit", plan_id=plan)
    assert result["status"] == status
    if status == "TEST_APPROVED":
        assert set(result["dimensions"].values()) == {"PASS"}
    else:
        assert "unapproved_confirmation:A4/VALIDITY" in result["blocked"]


def test_verified_backup_and_restore_against_detached_checkpoint(env, tmp_path):
    env.freeze()
    source = tmp_path / "backup"
    checkpoint = custody.backup(env.service.root, source)
    restored = tmp_path / "restore"
    checked = custody.restore(source, restored, checkpoint["manifest_sha256"])
    assert checked == checkpoint
    assert (
        Service(restored).call(RESEARCH, "status", {"task_id": env.task_id})["budget"][
            "remote_runs"
        ]["used"]
        == 1
    )
    with pytest.raises(ControlError, match="new independent"):
        custody.restore(source, restored, checkpoint["manifest_sha256"])
    artifact = store.path_for(source / "objects", env.code["sha256"])
    artifact.chmod(0o600)
    artifact.write_bytes(b"corrupted")
    with pytest.raises(ControlError, match="hash mismatch"):
        custody.detached_checkpoint(source)


def test_concurrent_backup_never_replaces_destination(env, tmp_path):
    destination = tmp_path / "once"
    with ThreadPoolExecutor(2) as pool:
        futures = [
            pool.submit(custody.backup, env.service.root, destination) for _ in range(2)
        ]
    completed = [job.result() for job in futures if not job.exception()]
    assert completed == [custody.detached_checkpoint(destination)]


def test_uds_kernel_credentials_and_no_actor_in_payload(tmp_path):
    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    ledger.initialize(
        root / "ledger.sqlite3", "test", [("operator", os.getuid(), "COMMANDER")]
    )
    parent = tmp_path / "socket-dir"
    parent.mkdir(mode=0o700)
    # macOS has a short Unix socket path, so use a short private test directory in /tmp.
    import tempfile

    with tempfile.TemporaryDirectory(prefix="ph5-uds-", dir="/tmp") as folder:
        path = Path(folder) / "broker.sock"
        with Broker(path, Service(root)) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                outcome = request(path, "checkpoint", {})
                assert outcome["namespace"] == "test"
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                    conn.connect(str(path))
                    assert peer_uid(conn) == os.getuid()
                    conn.sendall(
                        b'{"operation":"checkpoint","arguments":{},"actor":"auditor"}\n'
                    )
                    assert not json.loads(conn.recv(1024))["ok"]
            finally:
                server.shutdown()
                thread.join()


def test_production_same_uid_is_refused(tmp_path):
    root = tmp_path / "unisolated"
    root.mkdir(mode=0o700)
    ledger.initialize(
        root / "ledger.sqlite3",
        "production",
        [
            ("commander", os.getuid(), "COMMANDER"),
            ("research", RESEARCH, "RESEARCH"),
            ("auditor", AUDIT, "AUDIT"),
        ],
    )
    with pytest.raises(ControlError, match="distinct"):
        Service(root)


def report_old_exposure(env, sample_id="sample-final", evidence_id=None):
    if evidence_id is None:
        evidence_id = env.upload(
            ADMIN, b"synthetic reviewed exposure chronology", "CONTROL", "old-exposure"
        )["artifact_id"]
    return env.call(
        ADMIN,
        "record_sample_exposure",
        sample_id=sample_id,
        evidence_id=evidence_id,
        observed_at="2005-01-01T00:00:00Z",
        why="verified prior contact",
    )


def approve(env, **sample_options):
    plan = env.findings(sample_options=sample_options)
    candidate = env.frozen["candidate_id"]
    assert env.call(ADMIN, "admit", plan_id=plan)["status"] == "TEST_APPROVED"
    assert env.call(ADMIN, "qualification_status", candidate_id=candidate)["effective"]
    return plan, candidate


def test_j01_a01_exposure_before_admission_blocks_approval(env):
    plan = env.findings()
    report_old_exposure(env)
    verdict = env.call(ADMIN, "admit", plan_id=plan)
    assert verdict["status"] == "PENDING_EVIDENCE"
    assert "final_sample" in verdict["blocked"]
    state = env.call(
        ADMIN, "qualification_status", candidate_id=env.frozen["candidate_id"]
    )
    assert state["status"] == "NOT_QUALIFIED" and not state["effective"]


def test_j01_a02_historical_approval_survives_qualification_revocation(env):
    plan, candidate = approve(env)
    with ledger.transaction(env.service.db, write=False) as db:
        original = dict(db.execute("SELECT * FROM admissions").fetchone())
    report_old_exposure(env)
    outcome = env.call(ADMIN, "qualification_status", candidate_id=candidate)
    assert outcome == {
        "status": "REVOKED",
        "effective": False,
        "plan_id": plan,
        "admission_seq": original["seq"],
        "namespace": "test",
    }
    with ledger.transaction(env.service.db, write=False) as db:
        assert dict(db.execute("SELECT * FROM admissions").fetchone()) == original
        invalidation = db.execute(
            "SELECT e.* FROM qualification_events q JOIN events e ON e.seq=q.trigger_event_seq "
            "WHERE q.status='REVOKED'"
        ).fetchone()
        details = json.loads(invalidation["payload"])
        trigger = db.execute(
            "SELECT * FROM events WHERE seq=?", (details["trigger_event_seq"],)
        ).fetchone()
        assert invalidation["actor"] == "commander" and invalidation["at"]
        assert (
            details["plan_id"] == plan and details["admission_seq"] == original["seq"]
        )
        assert details["cause"] == "SAMPLE_EXPOSURE" and details["reason"]
        assert trigger["action"] == "EXPOSURE_EVIDENCE"
        assert json.loads(trigger["payload"])["evidence_id"]


def test_j01_a03_overlapping_exposure_revokes_every_affected_approval(env):
    _, first = approve(env)
    later = Fixture(None, service=env.service, suffix="later")
    _, second = approve(later, start="2001-07-01", end="2001-12-31")
    exposure = env.upload(
        ADMIN, b"distinct spanning sample", "HOLDOUT", "spanning-sample"
    )
    env.sample(
        "sample-spanning", artifact=exposure, start="2001-06-29", end="2001-07-01"
    )
    report_old_exposure(env, "sample-spanning")
    for candidate in (first, second):
        assert (
            env.call(ADMIN, "qualification_status", candidate_id=candidate)["status"]
            == "REVOKED"
        )


def test_j01_a04_unrelated_approval_is_unchanged(env):
    _, exposed = approve(env)
    other = Fixture(None, service=env.service, suffix="separate")
    _, safe = approve(other, dataset="dataset-independent")
    report_old_exposure(env)
    assert (
        env.call(ADMIN, "qualification_status", candidate_id=exposed)["status"]
        == "REVOKED"
    )
    assert env.call(ADMIN, "qualification_status", candidate_id=safe)["effective"]


def test_j01_a05_duplicate_discovery_and_revocation_are_idempotent(env):
    _, candidate = approve(env)
    proof = env.upload(ADMIN, b"synthetic evidence", "CONTROL", "old-exposure")[
        "artifact_id"
    ]
    for _ in range(2):
        report_old_exposure(env, evidence_id=proof)
        env.call(
            ADMIN,
            "invalidate_qualification",
            candidate_id=candidate,
            status="REVOKED",
            cause="MATERIAL_EVIDENCE",
            evidence_id=proof,
            why="same evidence was reviewed",
        )
    with ledger.transaction(env.service.db, write=False) as db:
        assert (
            db.execute(
                "SELECT count(*) FROM sample_events WHERE action='EXTERNAL_EXPOSURE'"
            ).fetchone()[0]
            == 1
        )
        assert (
            db.execute(
                "SELECT count(*) FROM qualification_events WHERE status='REVOKED'"
            ).fetchone()[0]
            == 1
        )


def test_j01_a06_relabelled_seen_sample_cannot_secure_new_approval(env):
    plan, candidate = approve(env)
    report_old_exposure(env)
    assert not env.call(ADMIN, "qualification_status", candidate_id=candidate)[
        "effective"
    ]
    with pytest.raises(ControlError, match="overlap or repeat"):
        env.call(AUDIT, "execute_final", plan_id=plan)
    replacement = Fixture(None, service=env.service, suffix="replacement")
    with pytest.raises(ControlError, match="unavailable or was already seen"):
        replacement.lock(sample_options={"start": "2001-03-01", "end": "2001-09-01"})


def test_j01_component_suspension_and_revocation_propagate_to_linked_approval(env):
    _, component = approve(env)
    other = Fixture(None, service=env.service, suffix="dependent")
    _, dependent = approve(other, dataset="dataset-independent")
    subject = {"portfolio_type": "MULTI_STRATEGY", "components": [env.strategy["id"]]}
    # A test qualification acts as a linked portfolio approval here; the link is footprint of the admission gate.
    with ledger.transaction(env.service.db) as db:
        (parent,) = qualification.component_approvals(db, subject)
        child = qualification.current(db, dependent)["admission_seq"]
        db.execute("INSERT INTO qualification_components VALUES(?,?)", (child, parent))
    proof = env.upload(
        ADMIN, b"synthetic confirmed integrity error", "CONTROL", "integrity"
    )["artifact_id"]
    for status in ("SUSPENDED", "REVOKED"):
        env.call(
            ADMIN,
            "invalidate_qualification",
            candidate_id=component,
            status=status,
            cause="FREEZE_INTEGRITY",
            evidence_id=proof,
            why="component evidence invalid",
        )
        assert (
            env.call(ADMIN, "qualification_status", candidate_id=dependent)["status"]
            == status
        )
    with ledger.transaction(env.service.db, write=False) as db:
        assert qualification.component_approvals(db, subject) is None


def backup_restore(env, folder):
    backup = folder / "backup"
    manifest = custody.backup(env.service.root, backup)
    recovered = folder / "recovered"
    restored = custody.restore(backup, recovered, manifest["manifest_sha256"])
    return backup, restored, Service(recovered)


def seal_for_recovery(env, folder):
    trust = folder / "independent"
    trust.mkdir(mode=0o700)
    checkpoint = trust / "latest.json"
    receipt = continuity.seal(
        env.service.root,
        checkpoint,
        operator="custodian",
        why="authorized synthetic handoff",
    )
    return checkpoint, receipt["checkpoint_sha256"]


def activate_recovery(recovered, checkpoint, expected_sha):
    return continuity.activate(
        recovered.root, checkpoint, expected_sha, operator="custodian"
    )


def test_j01_b01_restore_bytes_and_business_snapshot_verify(env, tmp_path):
    env.freeze()
    backup, restored, recovered = backup_restore(env, tmp_path)
    assert restored == custody.detached_checkpoint(backup)
    assert (
        recovered.call(ADMIN, "status", {"task_id": env.task_id})["instance_status"]
        == "QUARANTINED"
    )
    with ledger.transaction(env.service.db, write=False) as db:
        original = continuity.snapshot(db, env.service.root)
    with ledger.transaction(recovered.db, write=False) as db:
        assert original == continuity.snapshot(db, recovered.root)
    # Even pointing a broker straight at backup bytes cannot bypass isolation.
    with pytest.raises(ControlError, match="active custody binding"):
        Service(backup).call(RESEARCH, "reserve", {})


def test_j01_b02_stale_backup_cannot_repeat_final_sample_read(env, tmp_path):
    plan = env.lock()
    env.grant("auditor", "FINAL_EXECUTION", plan)
    _, _, recovered = backup_restore(env, tmp_path)
    env.call(AUDIT, "execute_final", plan_id=plan)
    with pytest.raises(ControlError, match="active custody binding"):
        recovered.call(AUDIT, "execute_final", {"plan_id": plan})
    with pytest.raises(ControlError, match="differs from the latest trusted"):
        activate_recovery(recovered, *seal_for_recovery(env, tmp_path))


def reserve_on_recovered(env, recovered):
    return recovered.call(
        RESEARCH,
        "reserve",
        {
            "task_id": env.task_id,
            "request_id": "request-recovered",
            "experiment_ids": [env.exp["id"]],
            "recipe": "SIMULATED",
            "scope": "synthetic",
            "resources": RESOURCES,
        },
    )


def test_j01_b03_stale_backup_cannot_renew_consumed_budget(tmp_path):
    env = Fixture(tmp_path / "state", remote_limit=1)
    _, _, recovered = backup_restore(env, tmp_path)
    attempt = env.reserve()["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=attempt)
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["remote_runs"][
            "used"
        ]
        == 1
    )
    with pytest.raises(ControlError, match="active custody binding"):
        reserve_on_recovered(env, recovered)
    with pytest.raises(ControlError, match="differs from the latest trusted"):
        activate_recovery(recovered, *seal_for_recovery(env, tmp_path))


def test_j01_b04_stale_backup_cannot_revive_revoked_authorization(env, tmp_path):
    _, _, recovered = backup_restore(env, tmp_path)
    env.call(
        ADMIN,
        "revoke",
        authorization_id=env.research_grant,
        why="withdraw authorization",
    )
    with pytest.raises(ControlError, match="active custody binding"):
        reserve_on_recovered(env, recovered)
    with pytest.raises(ControlError, match="differs from the latest trusted"):
        activate_recovery(recovered, *seal_for_recovery(env, tmp_path))


def test_j01_b05_stale_reservation_cannot_redispatch_uncertain_worker(env, tmp_path):
    attempt = env.reserve()["attempt_id"]
    _, _, recovered = backup_restore(env, tmp_path)
    assert (
        env.call(RESEARCH, "dispatch", attempt_id=attempt, scenario="UNKNOWN")["state"]
        == "UNKNOWN"
    )
    with pytest.raises(ControlError, match="active custody binding"):
        recovered.call(RESEARCH, "dispatch", {"attempt_id": attempt})
    trusted = tmp_path / "trusted"
    trusted.mkdir(mode=0o700)
    with pytest.raises(ControlError, match="unresolved remote attempts"):
        continuity.seal(
            env.service.root,
            trusted / "latest.json",
            operator="custodian",
            why="handoff",
        )
    proof = env.upload(ADMIN, b"synthetic reconciled failure", "CONTROL", "reconcile")[
        "artifact_id"
    ]
    env.call(
        ADMIN,
        "reconcile",
        attempt_id=attempt,
        status="FAILED",
        actual=RESOURCES,
        evidence_id=proof,
        why="provider confirmed failure",
    )
    checkpoint = seal_for_recovery(env, tmp_path)
    latest = tmp_path / "latest"
    latest.mkdir()
    _, _, fresh = backup_restore(env, latest)
    with pytest.raises(ControlError, match="differs from the latest trusted"):
        activate_recovery(recovered, *checkpoint)
    activate_recovery(fresh, *checkpoint)
    assert fresh.call(RESEARCH, "dispatch", {"attempt_id": attempt}) == {
        "attempt_id": attempt,
        "state": "FAILED",
        "duplicate": True,
    }


def test_j01_b06_missing_latest_checkpoint_keeps_every_mutation_isolated(env, tmp_path):
    _, _, recovered = backup_restore(env, tmp_path)
    trust = tmp_path / "trust"
    trust.mkdir(mode=0o700)
    with pytest.raises(ControlError, match="checkpoint is unavailable"):
        activate_recovery(recovered, trust / "missing.json", "0" * 64)
    roles = {
        "register": RESEARCH,
        "reserve": RESEARCH,
        "reconcile": ADMIN,
        "freeze": RESEARCH,
        "admit": ADMIN,
        "execute_final": AUDIT,
        "record_sample_exposure": ADMIN,
        "upload": ADMIN,
    }
    for operation, uid in roles.items():
        with pytest.raises(ControlError, match="active custody binding"):
            recovered.call(uid, operation, {})


def test_j01_b07_only_one_concurrent_recovery_branch_can_activate(env, tmp_path):
    checkpoint = seal_for_recovery(env, tmp_path)
    backup, manifest, first = backup_restore(env, tmp_path)
    second_path = tmp_path / "second"
    custody.restore(backup, second_path, manifest["manifest_sha256"])
    second = Service(second_path)
    with ThreadPoolExecutor(2) as pool:
        futures = [
            pool.submit(activate_recovery, node, *checkpoint)
            for node in (first, second)
        ]
    won = [f.result() for f in futures if not f.exception()]
    lost = [f.exception() for f in futures if f.exception()]
    assert len(won) == len(lost) == 1
    assert isinstance(lost[0], ControlError) and "another instance" in str(lost[0])
    assert sorted(
        node.call(ADMIN, "status", {"task_id": env.task_id})["instance_status"]
        for node in (first, second)
    ) == ["ACTIVE", "QUARANTINED"]


def test_j01_b08_authorized_handoff_preserves_revocation_budget_and_seen_sample(
    env, tmp_path
):
    plan = env.lock()
    env.grant("auditor", "FINAL_EXECUTION", plan)
    env.call(AUDIT, "execute_final", plan_id=plan)
    env.call(
        ADMIN,
        "revoke",
        authorization_id=env.research_grant,
        why="independent withdrawal",
    )
    checkpoint, sha = seal_for_recovery(env, tmp_path)
    _, _, recovered = backup_restore(env, tmp_path)
    with pytest.raises(ControlError, match="digest does not match"):
        activate_recovery(recovered, checkpoint, "0" * 64)
    copied = checkpoint.with_name("copy.json")
    copied.write_bytes(checkpoint.read_bytes())
    with pytest.raises(ControlError, match="custody location"):
        activate_recovery(recovered, copied, sha)
    activated = activate_recovery(recovered, checkpoint, sha)
    assert activate_recovery(recovered, checkpoint, sha) == activated
    assert activated["status"] == "ACTIVE"
    with pytest.raises(ControlError, match="active custody binding"):
        env.grant("research", "RESEARCH", "*")
    with pytest.raises(ControlError, match="authorization"):
        recovered.call(RESEARCH, "status", {"task_id": env.task_id})
    with pytest.raises(ControlError, match="overlap or repeat"):
        recovered.call(AUDIT, "execute_final", {"plan_id": plan})
    recovered.call(
        ADMIN,
        "grant",
        {
            "task_id": env.task_id,
            "subject": "research",
            "action": "RESEARCH",
            "scope": "*",
            "expires_at": EXPIRES,
            "why": "new authorized scope on active instance",
        },
    )
    used = recovered.call(RESEARCH, "status", {"task_id": env.task_id})["budget"][
        "remote_runs"
    ]
    assert used["used"] == 1
    assert (
        recovered.call(
            RESEARCH,
            "upload",
            {
                "task_id": env.task_id,
                "body_base64": base64.b64encode(b"after cutover").decode(),
                "purpose": "after-cutover",
                "visibility": "RESEARCH",
            },
        )["size"]
        == 13
    )


def test_j01_v1_migration_preserves_history_and_fails_closed(tmp_path):
    root = tmp_path / "legacy"
    root.mkdir(mode=0o700)
    db_path = root / "ledger.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.executescript((ledger.MIGRATIONS / "001.sql").read_text())
        db.execute("INSERT INTO metadata VALUES ('namespace','test')")
        db.execute("INSERT INTO actors VALUES ('commander',?,'COMMANDER')", (ADMIN,))
        ledger.append_only(db, ("events",))
        old = ledger.event(db, "commander", "LEGACY_EVENT", "test", {"preserve": True})
        db.execute("PRAGMA user_version=1")
    db_path.chmod(0o600)
    backup = tmp_path / "old-backup"
    detached = custody.backup(root, backup)
    restored = tmp_path / "restored-v1"
    custody.restore(backup, restored, detached["manifest_sha256"])
    assert ledger.migrate(db_path)
    assert not ledger.migrate(db_path)
    for node in (Service(root), Service(restored)):
        assert node.call(ADMIN, "checkpoint", {})["head"] == {
            "seq": old[0],
            "sha256": old[1],
        }
        with pytest.raises(ControlError, match="active custody binding"):
            node.call(ADMIN, "create_task", {})


def test_j01_qualification_revocation_survives_recovery(env, tmp_path):
    _, candidate = approve(env)
    early = tmp_path / "early"
    early.mkdir()
    _, _, stale = backup_restore(env, early)
    historical = stale.call(ADMIN, "qualification_status", {"candidate_id": candidate})
    assert historical["status"] == "ACTIVE" and not historical["effective"]
    report_old_exposure(env)
    handoff = seal_for_recovery(env, tmp_path)
    _, _, latest = backup_restore(env, tmp_path)
    with pytest.raises(ControlError, match="differs from the latest trusted"):
        activate_recovery(stale, *handoff)
    activate_recovery(latest, *handoff)
    current = latest.call(ADMIN, "qualification_status", {"candidate_id": candidate})
    assert current["status"] == "REVOKED" and not current["effective"]
    assert current["admission_seq"] == historical["admission_seq"]


def test_j01_identical_pre_retirement_snapshot_cannot_activate(env, tmp_path):
    _, _, recovered = backup_restore(env, tmp_path)
    checkpoint = seal_for_recovery(env, tmp_path)
    with pytest.raises(ControlError, match="lacks the source retirement record"):
        activate_recovery(recovered, *checkpoint)


def test_j01_schema_tamper_with_intact_event_head_prevents_activation(env, tmp_path):
    checkpoint = seal_for_recovery(env, tmp_path)
    _, _, recovered = backup_restore(env, tmp_path)
    head = recovered.call(ADMIN, "checkpoint", {})["head"]
    with ledger.transaction(recovered.db) as db:
        db.execute("DROP TRIGGER immutable_revocations_delete")
    assert recovered.call(ADMIN, "checkpoint", {})["head"] == head
    with pytest.raises(ControlError, match="differs from the latest trusted"):
        activate_recovery(recovered, *checkpoint)


def test_j01_superseded_candidate_qualification_expires(env):
    _, candidate = approve(env)
    replacement = {
        **env.document,
        "id": "cand-sim-fixed-v2",
        "candidate_version": 2,
        "supersedes_id": candidate,
    }
    new = env.call(RESEARCH, "freeze", payload=replacement, files=env.files)
    historical = env.call(ADMIN, "qualification_status", candidate_id=candidate)
    assert historical["status"] == "EXPIRED" and not historical["effective"]
    assert (
        env.call(ADMIN, "qualification_status", candidate_id=new["candidate_id"])[
            "status"
        ]
        == "NOT_QUALIFIED"
    )
