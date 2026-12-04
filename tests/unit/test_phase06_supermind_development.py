"""Regression cases for the official adapter and technical broker boundary."""

import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import json

import pytest

from control import ledger, supermind_development as development
from control.canonical import ControlError, canonical
from control.service import Service
from scripts import development_audit_worker
from scripts.validate_research_contract import read_record

ROOT = Path(__file__).resolve().parents[2]
TASK = "task-phase06-real-technical"
SAMPLE = "sample-phase06-real-development"
WINDOW = {"start": "2023-01-03", "end": "2023-04-28"}
WORKSPACE = "mcp/supermind_autonomous_research_phase06_technical"
SCOPE = {"dataset_identity": "supermind-a-share-daily", "window": WINDOW,
         "symbols": ["000001.SZ", "600519.SH", "601318.SH"]}
RESERVED = {"remote_runs": 1, "backtests": 0, "compute_seconds": 60,
            "fees_minor": 0, "data_units": 348, "storage_bytes": 65536}


def payload(kind):
    data = read_record(ROOT / f"tasks/templates/{kind}.template.yaml")
    at = datetime.now(timezone.utc).isoformat()
    data.update(
        task_id=TASK, schema_version="1.1", protocol_version="1.1",
        parent_id=None, linked_ids=[], evidence=[], created_at=at, updated_at=at,
    )
    return data


def upload(service, uid, value, purpose, visibility="RESEARCH"):
    return service.call(uid, "upload", {
        "task_id": TASK, "body_base64": base64.b64encode(value).decode(),
        "purpose": purpose, "visibility": visibility,
    })


def initialize(root, *, research_uid=4200, workspace=WORKSPACE, capital=100000):
    root.mkdir(mode=0o700)
    ledger.initialize(root / "ledger.sqlite3", "test", [
        ("commander-peer", 4100, "COMMANDER"), ("research-peer", research_uid, "RESEARCH"),
        ("audit-peer", 4300, "AUDIT"),
    ])
    service = Service(root, supermind_development_workspace=workspace)
    task = payload("research_task")
    task.update(
        id=TASK, title="SuperMind historical development technical path",
        scope={"market": "A股", "assets": "股票", "universe": ", ".join(SCOPE["symbols"]),
               "timezone": "Asia/Shanghai"},
        return_objective="技术路径与描述诊断", risk_objective="证据及样本边界",
        trade_frequency="日频", benchmark="登记时另行确定技术对照",
        user_constraints=["仅授权历史开发样本", "零费用", "禁止订单和准入"],
        agent_discretion=["自主选择探索假设和反馈方向"],
        approval_required=["样本范围或预算边界变化"],
        authorization_ref="phase06-real-technical-instruction", capital={"currency": "CNY", "amount": capital},
    )
    task["budget"]["limits"].pop("iteration_depth")
    task["budget"]["limits"].pop("hypotheses")
    task["budget"]["limits"].update(candidates=3, remote_runs=5, backtests=1, compute_seconds=480, cost=0)
    task["sample_policy"]["development"].update(window=WINDOW, version="sm-development-v1")
    task["sample_policy"]["validation"].update(
        window={"start": "2023-05-04", "end": "2023-05-05"}, version="outside-technical-scope",
    )
    task["sample_policy"]["final_test"].update(
        definition_ref="excluded-from-real-technical-task", version="none",
    )
    task["sample_policy"]["forward"]["plan"] = "No forward sample authorized"
    task["sample_policy"]["prior_exposure"]["details"] = [
        "Historical development observations are treated as potentially seen; no holdout is registered"
    ]
    service.call(4100, "create_task", {
        "payload": task, "approval_ref": "Phase 06 real path technical validation",
        "extensions": {"data_units": 1500, "storage_bytes": 1048576},
    })
    for subject, action, scope in (
        ("research-peer", "RESEARCH", "*"), ("research-peer", development.ACTION, development.SCOPE),
        ("audit-peer", "AUDIT", "*"),
    ):
        service.call(4100, "grant", {
            "task_id": TASK, "subject": subject, "action": action, "scope": scope,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            "why": "budgeted development data technical validation",
        })
    proof = upload(service, 4100, canonical(SCOPE).encode(), "development-scope", "CONTROL")
    service.call(4100, "register_sample", {
        "task_id": TASK, "sample_id": SAMPLE, "dataset_identity": SCOPE["dataset_identity"],
        "version": "sm-development-v1", "kind": "DEVELOPMENT", "start_date": WINDOW["start"],
        "end_date": WINDOW["end"], "artifact_id": proof["artifact_id"],
    })
    return service


def prepare(service, code, config, uid=4200, label="one", resources=None):
    source = upload(service, uid, code, "code")
    opts = upload(service, uid, config, "config")
    version = {"code_version": source["sha256"], "config_version": opts["sha256"]}
    strategy = payload("strategy")
    strategy.update(
        id=f"str-{label}", status="REGISTERED", factor_ids=[],
        reason="Technical only", **version,
    )
    strategy = {key: strategy[key] for key in (
        *version, "id", "task_id", "kind", "schema_version", "protocol_version",
        "parent_id", "linked_ids", "created_at", "updated_at", "evidence", "status",
        "reason", "changes", "factor_ids", "engine",
    )}
    experiment = payload("experiment")
    experiment.update(
        id=f"exp-{label}", status="REGISTERED", subject_id=strategy["id"], hypothesis_ids=[],
        sample={"purpose": "DEVELOPMENT", "version": "sm-development-v1", "window": WINDOW},
        reason="One declared system observation", **version,
    )
    for key in ("baseline", "comparison_plan", "falsification_criterion", "estimated_resources"):
        experiment.pop(key)
    result = service.call(uid, "register_batch", {
        "task_id": TASK, "records": [strategy, experiment],
        "reservation": {"request_id": f"request-{label}", "recipe": development.RECIPE,
                        "scope": development.SCOPE, "sample_id": SAMPLE,
                        "resources": RESERVED if resources is None else resources},
    })
    return result["reservation"]["attempt_id"]


def capture(service, outcome, name, uid=4200):
    data = service.call(uid, "read_artifact", {
        "task_id": TASK, "artifact_id": outcome["artifacts"][name],
    })
    return base64.b64decode(data["body_base64"])


def test_claim_retains_holds_and_official_receipt(tmp_path, monkeypatch):
    service = initialize(tmp_path / "ledger")
    attempt = prepare(service, b"print('authorized exploration')", b'{"kind":"research","outputs":[],"parameters":{}}')
    monkeypatch.setattr(development, "pinned_environment", lambda workspace: (
        Path("official/run.py"), {"JUPYTER_WORKDIR": workspace, "MGLLM_API_KEY": "test-credential"},
    ))
    commands = []

    def official(args, **kwargs):
        commands.append(args)
        result = json.dumps({"stdout": f"test-credential\nSM06_END_{attempt}\n", "error": None})
        return SimpleNamespace(returncode=0, stdout=(
            "supermind-mci 输出开始\n" + result + "\nsupermind-mci 输出结束\nexecute-temp 已完成"
        ).encode())

    monkeypatch.setattr(development.subprocess, "run", official)
    with pytest.raises(ControlError, match="synthetic outcomes"):
        service.dispatch(4200, attempt, scenario="SUCCEEDED")
    outcome = service.dispatch(4200, attempt)
    assert outcome["state"] == "UNKNOWN"
    assert service.dispatch(4200, attempt)["duplicate"]
    assert len(commands) == 1 and commands[0][2] == "execute"
    assert b"test-credential" not in capture(service, outcome, "execute.txt")
    receipt = json.loads(capture(service, outcome, "capture.json"))
    assert receipt["observed_execution"] == "COMPLETED" and receipt["provider_usage"] == "UNKNOWN"
    status = service.call(4200, "status", {"task_id": TASK})
    assert status["budget"]["remote_runs"]["reserved"] == 1
    assert status["budget"]["fees_minor"]["used"] == 0
    with pytest.raises(ControlError, match="no admission"):
        Service(service.root).call(4100, "admit", {"plan_id": "unregistered-plan"})


def test_revoked_scope_refuses_dispatch_before_credential_lookup(tmp_path, monkeypatch):
    service = initialize(tmp_path / "ledger")
    attempt = prepare(service, b"print('research')", b'{"kind":"research","outputs":[],"parameters":{}}')
    with ledger.transaction(service.db, write=False) as db:
        auth = db.execute("SELECT id FROM authorizations WHERE action=?", (development.ACTION,)).fetchone()[0]
    service.call(4100, "revoke", {"authorization_id": auth, "why": "scope expired for this exercise"})
    monkeypatch.setattr(development, "pinned_environment", lambda _: pytest.fail("unexpected worker access"))
    with pytest.raises(ControlError, match="not authorized|authorization"):
        service.dispatch(4200, attempt)


def test_native_sync_failure_does_not_dispatch_python(tmp_path, monkeypatch):
    service = initialize(tmp_path / "ledger")
    config = canonical({
        "kind": "backtest", "outputs": [],
        "parameters": {"start_date": WINDOW["start"], "end_date": WINDOW["end"],
                       "capital_base": 100000, "frequency": "DAILY", "stock_market": "STOCK"},
    }).encode()
    attempt = prepare(service, b"def init(context):\n    pass", config,
                      resources=RESERVED | {"remote_runs": 2, "backtests": 1})
    monkeypatch.setattr(development, "pinned_environment", lambda workspace: (
        Path("official/run.py"), {"JUPYTER_WORKDIR": workspace, "MGLLM_API_KEY": "test-credential"},
    ))
    commands = []

    def unavailable(args, **kwargs):
        commands.append(args[2])
        return SimpleNamespace(returncode=1, stdout=b"workspace rejected")

    monkeypatch.setattr(development.subprocess, "run", unavailable)
    outcome = service.dispatch(4200, attempt)
    assert outcome["state"] == "UNKNOWN"
    assert commands == ["sync-files"]
    assert json.loads(capture(service, outcome, "capture.json"))["provider_run_id"] is None


def test_mock_native_capture_reconciliation_and_freeze(tmp_path, monkeypatch):
    service = initialize(tmp_path / "ledger")
    config = canonical({
        "kind": "backtest", "outputs": [],
        "parameters": {"start_date": WINDOW["start"], "end_date": WINDOW["end"],
                       "capital_base": 100000, "frequency": "DAILY", "stock_market": "STOCK"},
    }).encode()
    resources = RESERVED | {"remote_runs": 2, "backtests": 1}
    attempt = prepare(service, b"def init(context):\n    pass", config, resources=resources)
    monkeypatch.setattr(development, "pinned_environment", lambda workspace: (
        Path("official/run.py"), {"JUPYTER_WORKDIR": workspace, "MGLLM_API_KEY": "test-credential"},
    ))
    run_id = "abcd012345678901"
    commands = []

    def official(args, **kwargs):
        commands.append(args[2])
        if args[2] == "sync-files":
            assert Path(args[-1]).read_bytes() == b"def init(context):\n    pass"
            return SimpleNamespace(returncode=0, stdout=b"sync")
        output = Path(args[args.index("--local-path") + 1])
        (output / "回测报告.md").write_text(f"回测 ID：{run_id}")
        (output / "净值曲线.csv").write_text("date,nav\n2023-01-03,1\n")
        (output / "交易记录.csv").write_text("date,shares\n")
        report = json.dumps({"stdout": f"回测 ID：{run_id}", "error": None}, ensure_ascii=False)
        return SimpleNamespace(returncode=0, stdout=(
            "supermind-mci 输出开始\n" + report + "\nsupermind-mci 输出结束\nexecute-temp 已完成"
        ).encode())

    monkeypatch.setattr(development.subprocess, "run", official)
    outcome = service.dispatch(4200, attempt)
    assert commands == ["sync-files", "execute"]
    assert outcome["state"] == "UNKNOWN" and outcome["remote_id"] == f"sm-{run_id}"
    assert json.loads(capture(service, outcome, "capture.json"))["observed_execution"] == "COMPLETED"
    proof = upload(service, 4100, b"fixture settlement evidence", "settlement-evidence", "CONTROL")
    settled = service.call(4100, "reconcile", {
        "attempt_id": attempt, "status": "SUCCEEDED", "remote_id": outcome["remote_id"],
        "actual": resources, "evidence_id": proof["artifact_id"], "why": "mock metering receipt",
    })
    assert settled["state"] == "SUCCEEDED"
    service.call(4200, "record_experiment_outcome", {
        "task_id": TASK, "experiment_id": "exp-one", "feedback": "Technical fixture receipt only.",
        "conclusion": "INCONCLUSIVE",
    })
    declaration = upload(service, 4200, b"development technical scope", "data")
    with ledger.transaction(service.db, write=False) as db:
        _, subject = ledger.record(db, "str-one", "strategy")
        experiments, results, _ = service.task_history(db, TASK)
        ids = {row["purpose"]: row["id"] for row in db.execute(
            "SELECT purpose,id FROM artifacts WHERE purpose IN ('code','config')"
        )}
    candidate = payload("candidate")
    candidate.update(
        id="cand-native-fixture", schema_version="1.0", protocol_version="1.0", subject_id="str-one", parent_id="str-one",
        status="DRAFT", frozen_at=None, file_manifest=[], reason="Fixture proof of technical freeze",
        evidence=[{"ref": f"ledger://attempt/{attempt}", "description": "Mock native receipt", "sha256": None}],
        experiment_ids=sorted(experiments), result_ids=sorted(results),
        native_backtest_ids=[outcome["remote_id"]],
        code_version=subject["code_version"], config_version=subject["config_version"],
    )
    frozen = service.call(4200, "freeze", {"payload": candidate, "files": [
        {"role": kind, "path": name, "artifact_id": artifact}
        for kind, name, artifact in (
            ("CODE", "strategy.py", ids["code"]),
            ("CONFIG", "config.json", ids["config"]),
            ("DATA_DECLARATION", "development.txt", declaration["artifact_id"]),
            ("NATIVE_BACKTEST", "report.md", outcome["artifacts"]["回测报告.md"]),
            ("NATIVE_BACKTEST", "nav.csv", outcome["artifacts"]["净值曲线.csv"]),
            ("NATIVE_BACKTEST", "trades.csv", outcome["artifacts"]["交易记录.csv"]),
        )
    ]})
    assert frozen["candidate_id"] == "cand-native-fixture"


def register_agent_file(service, name, code, config, resources=RESERVED):
    return service.call(4200, "register_development", {
        "task_id": TASK, "sample_id": SAMPLE, "experiment_id": f"exp-{name}",
        "code_base64": base64.b64encode(code).decode(),
        "config_base64": base64.b64encode(canonical(config).encode()).decode(),
        "resources": resources,
    })


def test_verified_dynamic_outcome_closes_without_inventing_measurements(tmp_path, monkeypatch):
    service = initialize(tmp_path / "ledger")
    config = {"kind": "research", "outputs": [], "parameters": {}}
    registered = register_agent_file(service, "zero", b"print(1)", config)
    assert register_agent_file(service, "zero", b"print(1)", config)["duplicate"]
    attempt = registered["attempt_id"]
    monkeypatch.setattr(development, "pinned_environment", lambda workspace: ("official", {
        "JUPYTER_WORKDIR": workspace, "MGLLM_API_KEY": "fixture",
    }))
    stdout = json.dumps({"stdout": [f"SM06_END_{attempt}"], "error": None})
    monkeypatch.setattr(development.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
        returncode=0,
        stdout=f"supermind-mci 输出开始\n{stdout}\nsupermind-mci 输出结束\nexecute-temp 已完成".encode(),
    ))
    assert service.dispatch(4200, attempt)["execution_state"] == "SUCCEEDED"
    result = service.call(4200, "record_experiment_outcome", {
        "task_id": TASK, "experiment_id": "exp-zero",
        "feedback": "Technical evaluation without a candidate", "conclusion": "INCONCLUSIVE",
    })
    with ledger.transaction(service.db, write=False) as db:
        _, outcome = ledger.record(db, result["id"], "experiment_result")
        assert outcome["execution_status"] == "SUCCEEDED"
        assert outcome["compute_seconds"] is None and outcome["cost"] is None
    assert service.call(4200, "close_research", {
        "task_id": TASK, "why": "Complete development result with zero candidates",
    })["status"] == "CLOSED"


def test_unknown_attempt_cannot_be_reported_as_success(tmp_path, monkeypatch):
    service = initialize(tmp_path / "ledger")
    config = {"kind": "research", "outputs": [], "parameters": {}}
    attempt = register_agent_file(service, "unknown", b"print(1)", config)["attempt_id"]
    monkeypatch.setattr(development, "pinned_environment", lambda workspace: ("official", {
        "JUPYTER_WORKDIR": workspace, "MGLLM_API_KEY": "fixture",
    }))
    monkeypatch.setattr(development.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
        returncode=0, stdout="任务将在后台继续执行".encode(),
    ))
    assert service.dispatch(4200, attempt)["execution_state"] == "UNKNOWN"
    with pytest.raises(ControlError, match="verified terminal receipt"):
        service.call(4200, "record_experiment_outcome", {
            "task_id": TASK, "experiment_id": "exp-unknown", "feedback": "missing", "conclusion": "INCONCLUSIVE",
        })


@pytest.mark.parametrize("native_cost, disposition", [("6", "PENDING_EVIDENCE"), ("60", "REJECTED")])
def test_development_handoff_and_independent_review_use_broker_originals(tmp_path, monkeypatch, native_cost, disposition):
    service = initialize(tmp_path / "ledger")
    config = {"kind": "backtest", "outputs": [], "parameters": {
        "start_date": WINDOW["start"], "end_date": WINDOW["end"],
        "capital_base": 100000, "frequency": "DAILY", "stock_market": "STOCK",
    }}
    resources = RESERVED | {"remote_runs": 2, "backtests": 1}
    attempt = register_agent_file(service, "handoff", b"def init(context):\n    pass", config, resources)["attempt_id"]
    monkeypatch.setattr(development, "pinned_environment", lambda workspace: ("official", {
        "JUPYTER_WORKDIR": workspace, "MGLLM_API_KEY": "fixture",
    }))
    run_id = "abcd012345678901"

    def official(args, **kwargs):
        if args[2] == "sync-files":
            return SimpleNamespace(returncode=0, stdout=b"sync")
        output = Path(args[args.index("--local-path") + 1])
        (output / "回测报告.md").write_text(f"回测 ID：{run_id}")
        (output / "净值曲线.csv").write_text("时间,策略权益,策略单位净值\n2023-01-03,100000,1\n")
        (output / "交易记录.csv").write_text(
            "交易时间,合约/证券代码,买卖方向,成交数量,成交价格,税费,佣金,交易成本\n"
            f"2023-01-03 09:31:00,000001.SZ,BUY,100,10,1,5,{native_cost}\n"
        )
        body = json.dumps({"stdout": f"回测 ID：{run_id}", "error": None}, ensure_ascii=False)
        return SimpleNamespace(returncode=0, stdout=(
            "supermind-mci 输出开始\n" + body + "\nsupermind-mci 输出结束\nexecute-temp 已完成"
        ).encode())

    monkeypatch.setattr(development.subprocess, "run", official)
    assert service.dispatch(4200, attempt)["execution_state"] == "SUCCEEDED"
    service.call(4200, "record_experiment_outcome", {
        "task_id": TASK, "experiment_id": "exp-handoff", "feedback": "technical fixture", "conclusion": "INCONCLUSIVE",
    })
    arguments = {"attempt_id": attempt, "candidate_id": "cand-handoff"}
    first = service.call(4200, "handoff_development", arguments)
    assert service.call(4200, "handoff_development", arguments) == first
    candidate = {"candidate_id": "cand-handoff"}
    with pytest.raises(ControlError):
        service.call(4200, "audit_package", candidate)
    with pytest.raises(ControlError):
        service.call(4200, "lock_development_audit", candidate)
    with pytest.raises(ControlError, match="AUDIT role required"):
        service.call(4200, "pending_development_audits", {})
    assert service.call(4200, "development_audit_status", candidate)["state"] == "SUBMITTED"
    with pytest.raises(ControlError, match="locked plan"):
        service.call(4300, "finish_development_audit", candidate)
    package = service.call(4300, "audit_package", candidate)
    assert package["research_lineage"]["freeze_integrity"] == "VERIFIED"
    monkeypatch.setattr(
        development_audit_worker, "request",
        lambda _socket, operation, arguments: service.call(4300, operation, arguments),
    )
    assert development_audit_worker.drain(tmp_path / "broker.sock") == {
        "cand-handoff": {"state": "AUDIT_CLOSED", "disposition": disposition},
    }
    assert development_audit_worker.drain(tmp_path / "broker.sock") == {}
    locked = service.call(4300, "lock_development_audit", candidate)
    assert locked["binding"]["auditor"] == "audit-peer"
    final = service.call(4300, "finish_development_audit", candidate)
    assert final["report"]["checks"]["A0"]["status"] == "PASS"
    assert final["report"]["disposition"] == disposition
    a2 = final["report"]["checks"]["A2"]
    if disposition == "REJECTED":
        assert a2["status"] == "FAIL"
        assert final["report"]["dimensions"]["CORRECTNESS"] == "FAIL"
    else:
        assert a2["observations"]["fill_rows"] == 1
        assert a2["status"] == "INCONCLUSIVE"
    assert service.call(4300, "finish_development_audit", candidate) == final
    with pytest.raises(ControlError):
        service.call(4200, "read_artifact", {"task_id": TASK, "artifact_id": final["artifact_id"]})
    summary = service.call(4200, "development_audit_status", candidate)
    assert summary["disposition"] == disposition
    assert summary["report_sha256"] == final["sha256"]
    assert "artifact_id" not in summary
    assert service.call(4200, "close_research", {"task_id": TASK, "why": "evidence delivered"})["status"] == "CLOSED"


@pytest.mark.parametrize("capital", [2_000_000, 10_000_000])
def test_simulated_capital_follows_task_without_a_fixed_ceiling(tmp_path, capital):
    service = initialize(tmp_path / "ledger", capital=capital)
    config = {"kind": "backtest", "outputs": [], "parameters": {
        "start_date": WINDOW["start"], "end_date": WINDOW["end"],
        "capital_base": capital, "frequency": "DAILY", "stock_market": "STOCK",
    }}
    resources = RESERVED | {"remote_runs": 2, "backtests": 1}
    registration = register_agent_file(
        service, "task-capital", b"def init(context):\n    pass", config, resources,
    )
    assert service.call(4200, "status", {"task_id": TASK})["attempts"] == {
        registration["attempt_id"]: "RESERVED",
    }


def test_mismatched_simulated_capital_cannot_be_dispatched(tmp_path):
    service = initialize(tmp_path / "ledger")
    config = {"kind": "backtest", "outputs": [], "parameters": {
        "start_date": WINDOW["start"], "end_date": WINDOW["end"],
        "capital_base": 200000, "frequency": "DAILY", "stock_market": "STOCK",
    }}
    resources = RESERVED | {"remote_runs": 2, "backtests": 1}
    with pytest.raises(ControlError, match="authorized task capital"):
        register_agent_file(service, "unapproved-capital", b"def init(context):\n    pass", config, resources)
    assert service.call(4200, "status", {"task_id": TASK})["attempts"] == {}
