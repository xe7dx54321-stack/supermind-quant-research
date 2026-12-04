"""Independent audit of a frozen native development handoff using broker originals."""

import csv
import io
import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from control import ledger, store
from control.canonical import ControlError, canonical, digest, now

POLICY = "1.1"
SCOPE = "DEVELOPMENT_INDEPENDENT_AUDIT"
CHECKS = {
    "A0": ("CORRECTNESS", "Frozen records, original digests and within-task research history"),
    "A1": ("CORRECTNESS", "Source authority and historical point-in-time availability"),
    "A2": ("CORRECTNESS", "Native execution, trade and portfolio accounting evidence"),
    "A3": ("VALIDITY", "Factor evidence and applicable incremental value"),
    "A4": ("VALIDITY", "Strategy effectiveness under approved statistical conditions"),
    "A5": ("VALIDITY", "Selection history and risk of overfitting"),
    "A6": ("VALIDITY", "Independent sample and robustness evidence"),
    "A7": ("VALIDITY", "Portfolio and risk evidence"),
    "A8": ("SUITABILITY", "Task constraints and investment objectives"),
}
LIMITATIONS = {
    "A1": "Independent price vintages and point-in-time availability not established by exports",
    "A3": "No independent factor evidence in the native technical handoff",
    "A4": "No approved confirmatory method and independently released sample available for this review",
    "A5": "Complete external and cross-task search cannot be established",
    "A6": "Frozen evidence concerns development data",
    "A7": "Portfolio exposure and scenario evidence needed for investment effectiveness",
    "A8": "Technical results do not establish the task's investment objectives",
}


def audit_binding(service, db, actor, candidate_id):
    candidate, _ = ledger.record(db, candidate_id, "candidate")
    task_id = candidate["task_id"]
    auth = service.permitted(db, actor, task_id, "AUDIT")
    if not service.real_development_ledger or candidate["owner"] == actor["id"]:
        raise ControlError("independent real development review required")
    handoff = db.execute(
        "SELECT payload FROM events WHERE action='DEVELOPMENT_HANDOFF' AND entity=?", (candidate_id,),
    ).fetchone()
    if handoff is None:
        raise ControlError("candidate needs a broker-built development handoff")
    handoff = json.loads(handoff["payload"])
    submission, _ = ledger.record(db, handoff["submission_id"], "audit_submission", task_id=task_id)
    if submission["owner"] == actor["id"] or submission["parent_id"] != candidate_id:
        raise ControlError("audit identity must be distinct from the research submitter")
    return {
        "candidate_id": candidate_id, "candidate_sha256": candidate["sha256"],
        "submission_id": submission["id"], "submission_sha256": submission["sha256"],
        "task_id": task_id, "task_sha256": ledger.row(db, "tasks", task_id)["sha256"],
        "auditor": actor["id"], "authorization_id": auth["id"],
    }


def event_value(db, action, entity):
    row = db.execute("SELECT payload FROM events WHERE action=? AND entity=?", (action, entity)).fetchone()
    return json.loads(row["payload"]) if row else None


def pending(service, db, actor):
    """Return the development handoffs assigned to this independent audit identity."""
    service.role(actor, "AUDIT")
    if not service.real_development_ledger:
        raise ControlError("development audit queue requires a real development ledger")
    ledger.require_active(db, service.db)
    candidates = []
    for row in db.execute(
        "SELECT e.entity AS candidate_id,r.task_id FROM events e "
        "JOIN records r ON r.id=e.entity AND r.kind='candidate' "
        "WHERE e.action='DEVELOPMENT_HANDOFF' ORDER BY e.seq"
    ):
        candidate_id = row["candidate_id"]
        if ledger.state(db, "candidate", candidate_id) not in {"SUBMITTED", "AUDITING"}:
            continue
        try:
            service.permitted(db, actor, row["task_id"], "AUDIT")
        except ControlError:
            continue
        candidates.append(candidate_id)
    return {"candidate_ids": candidates}


def status(service, db, actor, candidate_id):
    """Publish the disposition and check summaries while originals stay with AUDIT."""
    candidate, _ = ledger.record(db, candidate_id, "candidate")
    task_id = candidate["task_id"]
    if actor["role"] != "COMMANDER":
        service.permitted(db, actor, task_id, actor["role"])
    if not service.real_development_ledger or not event_value(db, "DEVELOPMENT_HANDOFF", candidate_id):
        raise ControlError("candidate needs a broker-built development handoff")
    state = ledger.state(db, "candidate", candidate_id)
    archived = event_value(db, "DEVELOPMENT_AUDIT_REPORT", candidate_id)
    result = {"candidate_id": candidate_id, "task_id": task_id, "state": state, "scope": SCOPE}
    if not archived:
        return result
    item = service.artifact(db, archived["artifact_id"], task_id)
    report_path = store.verify(service.objects, item["sha256"], item["size"])
    report = json.loads(report_path.read_bytes())
    if report != archived["report"] or report["binding"]["candidate_id"] != candidate_id:
        raise ControlError("development audit report differs from custody")
    return {
        **result, "report_sha256": item["sha256"], "disposition": report["disposition"],
        "dimensions": report["dimensions"], "checks": {
            key: {"status": check["status"], "reason": check["reason"]}
            for key, check in report["checks"].items()
        },
    }


def lock(service, db, actor, candidate_id):
    binding = audit_binding(service, db, actor, candidate_id)
    existing = event_value(db, "DEVELOPMENT_AUDIT_LOCKED", candidate_id)
    state = ledger.state(db, "candidate", candidate_id)
    if existing and existing["binding"] == binding:
        return existing
    if state != "SUBMITTED":
        raise ControlError("audit plan requires a submitted candidate")
    plan = {
        "scope": SCOPE, "policy_version": POLICY, "binding": binding, "locked_at": now(),
        "checks": {key: {"dimension": dimension, "description": description}
                   for key, (dimension, description) in CHECKS.items()},
    }
    ledger.event(db, actor["id"], "DEVELOPMENT_AUDIT_LOCKED", candidate_id, plan)
    ledger.transition(db, actor["id"], "candidate", candidate_id, "SUBMITTED", "AUDITING", "development audit plan locked")
    return plan


def csv_rows(raw, fields):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not set(fields) <= set(reader.fieldnames or ()):
        raise KeyError("unrecognized native export fields")
    return list(reader)


def numeric(value):
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError("invalid native numeric value")
    return number


def native_checks(report, nav, trades, scope, run_id, capital):
    """Check observed native accounting and scope while keeping missing clock evidence open."""
    if run_id.removeprefix("sm-") not in report.decode("utf-8-sig"):
        return "FAIL", "Official report ID conflicts with the frozen run", {}, False
    try:
        accounts = csv_rows(nav, ("时间", "策略权益", "策略单位净值"))
        fills = csv_rows(trades, ("交易时间", "合约/证券代码", "买卖方向", "成交数量",
                                  "成交价格", "税费", "佣金", "交易成本"))
    except (KeyError, UnicodeError):
        return "INCONCLUSIVE", "Original native CSV format is unsupported", {}, False
    if not accounts:
        return "INCONCLUSIVE", "No portfolio valuation observations", {}, False
    start, end = (date.fromisoformat(scope["window"][key]) for key in ("start", "end"))
    try:
        ordered = [date.fromisoformat(row["时间"][:10]) for row in accounts]
        equities = [numeric(row["策略权益"]) for row in accounts]
        navs = [numeric(row["策略单位净值"]) for row in accounts]
        if (
            ordered != sorted(set(ordered)) or ordered[-1] > end
            or any(day < start for day in ordered[1:])
            or any(v <= 0 for v in equities + navs)
            or any(abs(e / capital - n) > Decimal("0.000001") for e, n in zip(equities, navs))
        ):
            return "FAIL", "Portfolio values, dates or NAV normalization contradict the registered capital", {}, False
        total_cost = Decimal(0)
        for fill in fills:
            day = datetime.fromisoformat(fill["交易时间"]).date()
            if not start <= day <= end or fill["合约/证券代码"] not in scope["symbols"]:
                return "FAIL", "A native fill conflicts with authorized dates or securities", {}, True
            if day not in ordered:
                return "FAIL", "A native fill session is missing from portfolio valuation", {}, False
            qty, price, tax, commission, cost = (
                numeric(fill[key]) for key in ("成交数量", "成交价格", "税费", "佣金", "交易成本")
            )
            if (
                fill["买卖方向"] not in {"BUY", "SELL"} or qty <= 0 or price <= 0
                or min(tax, commission, cost) < 0
                or abs(tax + commission - cost) > Decimal("0.00000051")
            ):
                return "FAIL", "Native fills or cost arithmetic conflict", {}, False
            total_cost += cost
        details = {
            "valuation_rows": len(accounts), "fill_rows": len(fills),
            "simulated_cost_cny": str(total_cost),
            "native_net_equity_change_fraction": str(equities[-1] / capital - 1),
        }
    except (InvalidOperation, TypeError, ValueError):
        return "FAIL", "Native valuation or trade field is invalid", {}, False
    return "INCONCLUSIVE", "Native NAV and trade arithmetic checked; independent order, clock and cash sources still needed", details, False


def finish(service, db, actor, candidate_id):
    binding = audit_binding(service, db, actor, candidate_id)
    plan = event_value(db, "DEVELOPMENT_AUDIT_LOCKED", candidate_id)
    if plan is None or plan["binding"] != binding:
        raise ControlError("locked plan and current independent audit identity required")
    archived = event_value(db, "DEVELOPMENT_AUDIT_REPORT", candidate_id)
    if archived:
        service.artifact(db, archived["artifact_id"], binding["task_id"])
        return archived
    if ledger.state(db, "candidate", candidate_id) != "AUDITING":
        raise ControlError("development audit is not active")
    task_id = binding["task_id"]
    checks = {key: {"status": "INCONCLUSIVE", "reason": info,
                    "dimension": CHECKS[key][0]} for key, info in LIMITATIONS.items()}
    integrity = service.verify_freeze(db, candidate_id, task_id)
    checks["A0"] = {
        "dimension": "CORRECTNESS",
        "status": {"MISMATCH": "FAIL", "VERIFIED": "PASS", "MISSING": "INCONCLUSIVE"}[integrity],
        "reason": f"Immutable within-task frozen records and originals: {integrity}",
    }
    checks["A2"] = {"dimension": "CORRECTNESS", "status": "INCONCLUSIVE", "reason": "Verified originals are required"}
    if integrity == "VERIFIED":
        files = dict(db.execute(
            "SELECT path,artifact_id FROM freeze_files WHERE candidate_id=?", (candidate_id,),
        ))

        def read(name):
            item = service.artifact(db, files[name], task_id)
            return store.path_for(service.objects, item["sha256"]).read_bytes()

        try:
            history = json.loads(read("ledger/research_history.json"))
            if (history["search_coverage"]["recorded_history"] != "RECORDED_OUTCOMES_PRESENT"
                or service.admission_history(db, task_id, ledger.record(db, candidate_id, "candidate")[1])
                ["later_same_task_experiment_ids"]):
                checks["A0"].update(status="INCONCLUSIVE", reason="Frozen research history has evidence gaps")
            _, candidate = ledger.record(db, candidate_id, "candidate", task_id=task_id)
            params = json.loads(read("parameters.json"))["parameters"]
            state, why, details, incompatible = native_checks(
                read("native/回测报告.md"), read("native/净值曲线.csv"), read("native/交易记录.csv"),
                json.loads(read("development-scope.json")), candidate["native_backtest_ids"][0],
                Decimal(params["capital_base"]),
            )
            checks["A2"].update(status=state, reason=why, observations=details)
            capital = json.loads(ledger.row(db, "tasks", task_id)["payload"])["capital"]
            if capital["currency"] != "CNY" or capital["amount"] != params["capital_base"]:
                checks["A8"].update(status="FAIL", reason="Frozen native capital conflicts with authorized task capital")
            elif incompatible:
                checks["A8"].update(status="FAIL", reason="Native trade exceeds the task's authorized development scope")
        except KeyError:
            checks["A2"]["reason"] = "A required native artifact or defined field is missing"
    dimensions = {}
    for dimension, _ in CHECKS.values():
        tests = {check["status"] for check in checks.values() if check["dimension"] == dimension}
        dimensions[dimension] = "FAIL" if "FAIL" in tests else "INCONCLUSIVE" if "INCONCLUSIVE" in tests else "PASS"
    disposition = "REJECTED" if dimensions["CORRECTNESS"] == "FAIL" or dimensions["SUITABILITY"] == "FAIL" else "PENDING_EVIDENCE"
    report = {
        "scope": SCOPE, "binding": binding, "plan_sha256": digest(plan),
        "checks": {key: checks[key] for key in CHECKS}, "dimensions": dimensions,
        "disposition": disposition, "reviewed_at": now(),
    }
    obj = service.store_artifact(db, actor, task_id, canonical(report).encode(), "AUDIT", "development-audit-report")
    result = {"report": report, **obj}
    ledger.event(db, actor["id"], "DEVELOPMENT_AUDIT_REPORT", candidate_id, result)
    ledger.transition(db, actor["id"], "candidate", candidate_id, "AUDITING", "AUDIT_CLOSED", "independent development audit report archived")
    return result
