"""Run predeclared audit tools and preserve execution versus independent disposition."""

import json
import subprocess
import sys
from datetime import datetime
from importlib.metadata import version
from zoneinfo import ZoneInfo
from pathlib import Path

import numpy as np
import pandas as pd

from control.admission import load_matrix
from control.canonical import digest
from audit.adapters.evidence import EvidenceError, candidate_matrix, day_index, file_hash, native_evidence, verify_files
from audit.statistics import base, factors, performance, resampling, selection, temporal
from scripts.validate_research_contract import FORMAT, read_record, validate as validate_research
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
DIMENSIONS = {
    "A0": "CORRECTNESS", "A1": "CORRECTNESS", "A2": "CORRECTNESS", "A3": "VALIDITY",
    "A4": "VALIDITY", "A5": "VALIDITY", "A6": "VALIDITY", "A6-C": "CORRECTNESS",
    "A7": "VALIDITY", "A8": "SUITABILITY",
}
MEASURES = {
    "native_nav": performance.review_nav, "describe": base.describe, "hac": base.hac_regression,
    "ic_hac": base.ic_hac, "holm": base.holm, "power": base.prospective_power,
    "blocks": resampling.recommended_blocks, "bootstrap": resampling.bootstrap_returns,
    "spa_stepm": resampling.family_comparison, "psr_dsr": selection.sharpe_selection,
    "pbo": selection.cscv, "factor": factors.evaluate_factor, "portfolio": performance.portfolio_risk,
    "robustness": temporal.robustness, "walk_forward": temporal.validate_walk_forward,
}


def json_safe(value):
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_safe(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, np.generic):
        return json_safe(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def read_payload(path):
    return read_record(path)["data"]


def args_for(method, path):
    data = read_payload(path)
    meta, frame = data.get("metadata", {}), data.get("rows", [])
    if method in {"spa_stepm", "psr_dsr", "pbo"}:
        family = meta["family"]
        returns, benchmark = candidate_matrix(pd.DataFrame(frame), expected_dates=meta["expected_dates"], family=family)
        experiments = meta.get("family_experiments", {})
        if (meta.get("complete_search_record") is not True or not meta.get("family_ref")
                or set(experiments) != set(family) or any(not ids for ids in experiments.values())):
            raise EvidenceError("trial registry or candidate experiment history is incomplete")
        if method == "psr_dsr":
            rf = base.vector(meta["risk_free_period_returns"], "risk-free returns", len(returns))
            if len(rf) != len(returns) or not meta.get("risk_free_source"):
                raise EvidenceError("DSR requires registered risk-free return units and provenance")
            returns = returns.sub(rf, axis=0)
        options = {"family":family,"family_ref":meta["family_ref"]}
        if method == "psr_dsr":
            options["family_experiments"] = experiments
        if method == "spa_stepm":
            options["benchmark_id"] = meta.get("benchmark_id")
        return ([returns, benchmark] if method == "spa_stepm" else [returns]), options
    if method in {"describe", "hac", "ic_hac", "bootstrap"}:
        index = day_index([row["date"] for row in frame], meta["expected_dates"])
        x = pd.DataFrame(frame, index=index)
        if method == "bootstrap":
            return [x["return_net"], x["benchmark_return"], x["risk_free_return"]], {}
        y = x[meta["outcome_column"]]
        if method == "hac" and meta.get("regressors"):
            return [y, x[meta["regressors"]]], {}
        return [y], {}
    if method == "factor":
        return [pd.DataFrame(frame)], {"label_contract":meta.get("label_contract")}
    if method == "walk_forward":
        return [data["fold"]], {key:data[key] for key in ("calendar","events","milestones")}
    if method == "native_nav":
        x = pd.DataFrame(frame)
        day_index(x["date"], meta["expected_dates"])
        supplied = {key: x[key].iloc[1:] for key in ("benchmark_return", "risk_free_return") if key in x}
        if "return_net" in x:
            supplied["observed_returns"] = x["return_net"].iloc[1:]
        return [x["date"], x["nav"]], supplied
    if method in {"portfolio", "robustness", "blocks"}:
        index = day_index([row["date"] for row in frame], meta["expected_dates"])
        frame = pd.DataFrame(frame, index=index)
        values = frame[meta["ordered_columns"]]
        if method == "portfolio":
            return [values, pd.Series(meta["weights"])], {}
        if method == "robustness":
            return [values], {"regime_labels":frame["regime"],
                              "regime_available_at":frame.get("regime_available_at"),
                              "regime_rule_ref":meta.get("regime_rule_ref")}
        return [values], {}
    if method == "holm":
        return [frame], {}
    if method == "power":
        if frame:
            raise EvidenceError("prospective power requires planned parameters, not observed rows")
        return [], {}
    raise EvidenceError("method requires dedicated evidence input")


def reconcile_native(data):
    """Reconcile official callbacks with authoritative simulated fill export."""
    trades = data["trades"]
    callback_trades = data["callbacks"]["trade"]
    orders = data["callbacks"]["order"]
    submits = data["callbacks"]["submit"]
    if trades.empty or callback_trades.empty or orders.empty or submits.empty:
        raise EvidenceError("native fill and order event evidence is incomplete")
    if len(trades) != len(callback_trades) or callback_trades["trade_id"].duplicated().any():
        raise EvidenceError("native callback and fill exports disagree on count")
    filled = orders.loc[orders["native_status"].str.endswith(".FILLED")]
    if not set(callback_trades["order_id"]) <= set(filled["order_id"]) <= set(submits["order_id"]):
        raise EvidenceError("native fill does not map to a filled and submitted order")
    for column, tolerance in (("quantity", 0), ("price", 0.000050001), ("trading_cost", 0.00000051)):
        if not np.allclose(trades[column].astype(float), callback_trades[column].astype(float), rtol=0, atol=tolerance):
            raise EvidenceError(f"fill export and callbacks disagree: {column}")
    for column in ("security_id", "execution_at"):
        if trades[column].tolist() != callback_trades[column].tolist():
            raise EvidenceError(f"fill export and callbacks disagree: {column}")
    account = data["callbacks"]["account"]
    nav = data["series"]
    if account.empty:
        raise EvidenceError("native account callbacks are unavailable")
    dates = pd.to_datetime(account["observed_at"]).dt.strftime("%Y-%m-%d")
    if dates.tolist() != nav.loc[~nav["is_anchor"], "date"].tolist():
        raise EvidenceError("native account snapshots and active NAV dates differ")
    vals = account[["cash_available", "cash_frozen", "market_value", "portfolio_value"]].astype(float)
    actual = nav.loc[~nav["is_anchor"], "equity"]
    if not np.allclose(vals["portfolio_value"], actual, rtol=0, atol=0.005):
        raise EvidenceError("native account snapshot and NAV equity differ")
    if not np.allclose(vals.iloc[:, :3].sum(axis=1), vals["portfolio_value"], rtol=0, atol=0.01):
        raise EvidenceError("account positions and cash do not reconcile")
    return {"fills": len(trades), "orders": int(submits["order_id"].nunique()), "order_events": len(orders),
            "account_rows": len(account), "fees_cny": float(trades["trading_cost"].sum()),
            "price_csv_tolerance_cny": 0.000050001}


def _validate_phase03(request, files, job_path):
    """Validate the phase 03 locked plan and research package without modifying either."""
    ids = request["research_ids"]
    documents = [files[evidence_id] for evidence_id in ids]
    errors = validate_research(documents, bundle=True)
    if errors:
        raise EvidenceError("research bundle is invalid: " + " | ".join(errors))
    records = {}
    for path in documents:
        record = read_record(path)
        records[record["id"]] = (record, path)
    plan = read_record(files[request["plan_id"]])
    schema_path = ROOT / "schemas/audit"
    common = read_record(schema_path / "audit_common.schema.json")
    schema = read_record(schema_path / "audit_plan.schema.json")
    registry = Registry().with_resource(common["$id"], Resource.from_contents(common))
    if not Draft202012Validator(schema, registry=registry, format_checker=FORMAT).is_valid(plan):
        raise EvidenceError("audit plan does not meet the Phase 03 contract")
    if plan["kind"] != "audit_plan" or plan["status"] != "LOCKED" or plan["purpose"] != "INDEPENDENT_AUDIT":
        raise EvidenceError("formal execution requires a locked independent phase 03 plan")
    if plan["auditor_id"] in plan["research_actor_ids"]:
        raise EvidenceError("declared auditor also participated in research")
    if plan["tool_plan"] != f"sha256:{file_hash(job_path)}":
        raise EvidenceError("tool job digest differs from the locked plan")
    bound = {}
    for role in ("task", "candidate", "submission"):
        record, path = records[plan["snapshot"][f"{role}_id"]]
        bound[role] = record
        if file_hash(path) != plan["snapshot"][f"{role}_sha256"]:
            raise EvidenceError(f"SHA256 mismatch: locked {role}")
        if role == "candidate":
            if record["status"] != "FROZEN":
                raise EvidenceError("formal execution requires a frozen, active candidate")
            frozen = [{"id": item["role"] + ":" + item["path"], **item} for item in record["file_manifest"]]
            verify_files(request["package_root"], frozen)
        if role == "submission" and record["status"] != "SUBMITTED":
            raise EvidenceError("submission is not active")
    task, candidate, submission = (bound[key] for key in ("task", "candidate", "submission"))
    parse = lambda stamp: datetime.fromisoformat(stamp.upper())
    if parse(plan["created_at"]) > parse(plan["locked_at"]) or not (
        parse(candidate["frozen_at"]) <= parse(submission["submitted_at"]) <= parse(plan["locked_at"])
    ):
        raise EvidenceError("research freeze, submission and audit plan lock are out of order")
    registered = task["sample_policy"]["final_test"]
    final = plan["final_sample"]
    if (registered["definition_ref"] != final["definition_ref"] or registered["version"] != final["version"]
            or submission["final_test_definition_ref"] != final["definition_ref"]
            or registered["exposure"] == "SEEN" and final["exposure_at_lock"] == "UNSEEN"):
        raise EvidenceError("final sample differs from the authorized task or has been seen")
    return plan


def _apply_review(result, files, request, plan, root, settings):
    """Accept declared independent findings only as a validated Phase 03 package."""
    review_ids = request.get("review_ids", [])
    if not review_ids:
        return
    paths = [files[key] for key in review_ids]
    by_kind = {}
    for path in paths:
        item = read_record(path)
        by_kind.setdefault(item["kind"], []).append((item, path))
    if plan["purpose"] != "INDEPENDENT_AUDIT" or len(by_kind.get("audit_report", [])) != 1:
        raise EvidenceError("independent review package required")
    plan_path = files[request["plan_id"]]
    argv = [sys.executable, str(ROOT / "scripts/validate_audit_contract.py"),
            "--bundle", str(plan_path), *map(str, paths)]
    validated = subprocess.run(argv, capture_output=True, text=True, cwd=root, check=False)
    if validated.returncode:
        raise EvidenceError("independent review package fails Phase 03 contract")
    review = by_kind["audit_report"][0][0]
    manifests = by_kind.get("audit_evidence_manifest", [])
    if len(manifests) != 1:
        raise EvidenceError("independent review requires one evidence manifest")
    evidence_entries = [
        {"id": entry["evidence_id"], "path": entry["locator"], "sha256": entry["sha256"]}
        for entry in manifests[0][0]["entries"]
    ]
    verify_files(root, evidence_entries)
    accepted = legacy_review_checks(plan, [check for check, _ in by_kind["audit_check"]], result["jobs"])
    result["checks"] = accepted
    result["review_source"] = review["id"]
    # V1.0 may carry verified correctness rejection, but never grant eligibility.
    if any(check["dimension"] == "CORRECTNESS" and check["status"] == "FAIL" for check in accepted):
        result["dimensions"]["CORRECTNESS"] = "FAIL"
        result["disposition"] = "REJECTED"


def legacy_review_checks(plan, checks, jobs):
    specs = {item["check_key"]: item for item in plan["planned_checks"]}
    by_key = {row["check_key"]:row for row in jobs}
    accepted = []
    for check in checks:
        spec = specs[check["check_key"]]
        job = by_key.get(check["check_key"])
        # Tool output, including favorable Holm/SPA values, cannot replace a V1.1 witnessed result.
        definitive = check["status"] in {"PASS","FAIL"}
        if definitive and (spec["statistical_design"] or job or check["dimension"] == "VALIDITY"):
            check = {**check,"status":"INCONCLUSIVE",
                     "reason":"V1.0 runner has no independently bound V1.1 statistical receipt"}
        accepted.append(check)
    return accepted


def effective_tool_scope(method, settings, matrix):
    configured = settings["methods"].get(method, "NOT_VERIFIED")
    entry = matrix["methods"].get(method, {})
    verified = entry.get("numeric_validation","NOT_VERIFIED")
    scopes = {configured, verified}
    if not entry.get("uses") or scopes - {
        "NOT_VERIFIED", "NUMERIC_ONLY", "PLANNING_ONLY", "DESCRIPTIVE_VERIFIED",
        "DIAGNOSTIC_VERIFIED", "REFERENCE_VERIFIED",
    }:
        return "NOT_VERIFIED"
    if configured == verified:
        return verified
    if "PLANNING_ONLY" in scopes and "NUMERIC_ONLY" in scopes:
        return "NOT_VERIFIED"
    for restriction in ("NOT_VERIFIED","NUMERIC_ONLY","PLANNING_ONLY","DESCRIPTIVE_VERIFIED","DIAGNOSTIC_VERIFIED"):
        if restriction in scopes:
            return restriction
    return "NOT_VERIFIED"


def observation_count(method, args):
    if method in {"holm","power","walk_forward"}:
        return None
    if method == "factor":
        return args[0].loc[args[0]["eligibility"] & args[0]["forward_return"].notna()
                           & args[0]["factor_value"].notna(),"observation_at"].nunique()
    if method == "native_nav":
        return len(args[0])-1
    return len(args[0])


def run(root, request, settings):
    """Run local tools. Tool success is never used to infer an independent PASS."""
    result = {
        "schema_version": "1.0", "mode": request.get("mode"), "policy_version": request.get("policy_version"),
        "dimensions": dict.fromkeys(set(DIMENSIONS.values()), "INCONCLUSIVE"),
        "disposition": "PENDING_EVIDENCE", "jobs": [], "errors": [],
        "recorded_at": datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds"),
        "software_versions": {pkg: version(pkg) for pkg in (
            "numpy", "pandas", "scipy", "statsmodels", "arch", "alphalens-reloaded", "empyrical-reloaded"
        )},
        "checks": [{"module": module[:2], "dimension": dimension, "status": "INCONCLUSIVE",
                    "reason": "requires complete independent review"}
                   for module, dimension in DIMENSIONS.items()],
    }
    try:
        matrix = load_matrix()
        if request["policy_version"] != settings["policy_version"] or request["policy_version"] != matrix["policy_version"]:
            raise EvidenceError("policy version mismatch")
        files = verify_files(root, request["files"])
        result["method_matrix_sha256"] = digest(matrix)
        result["production_receipt"] = "OPEN"
        result["input_sha256"] = {entry["id"]: entry["sha256"] for entry in request["files"]}
        job_path = files[request["jobs_id"]]
        job_spec = read_record(job_path)
        plan = None
        native = None
        if request["mode"] == "TECHNICAL_SMOKE":
            registration = read_record(files[request["registration_id"]])
            if registration["purpose"] != "TECHNICAL_SMOKE_NOT_INVESTMENT_RESEARCH":
                raise EvidenceError("technical run expects its preregistration")
            if file_hash(files[request["source_id"]]) != registration["source_sha256"]:
                raise EvidenceError("SHA256 mismatch: frozen smoke strategy")
            native_keys = ("native_nav", "native_trades", "native_log", "native_report", "native_html")
            paths = [files[key] for key in native_keys]
            if len({file.parent for file in paths}) != 1:
                raise EvidenceError("native report package must be a single hashed directory")
            native = native_evidence(paths[0].parent, registration)
            if {path.name for path in paths} != {item["name"] for item in native["files"].values()}:
                raise EvidenceError("native adapter read an unregistered file")
            result["native"] = {
                "run_id": request["native_backtest_id"], "availability": native["availability"],
                "source_files": native["files"], "reconciliation": reconcile_native(native),
                "nav_records": len(native["series"]), "final_equity_cny": float(native["series"]["equity"].iloc[-1]),
            }
            report_text = files["native_report"].read_text(encoding="utf-8-sig")
            if "回测 ID：" + request["native_backtest_id"] not in report_text:
                raise EvidenceError("native backtest report ID differs from evidence package")
        elif request["mode"] == "FORMAL_TOOLS":
            if settings != read_record(ROOT / "config/audit_tools.yaml"):
                raise EvidenceError("formal tools require the versioned repository tool policy")
            request = {**request, "package_root": root}
            plan = _validate_phase03(request, files, job_path)
            planned = {item["check_key"]: item["method"] for item in plan["planned_checks"]}
            for job in job_spec["jobs"]:
                if planned.get(job["check_key"]) != job["method"]:
                    raise EvidenceError("job differs from the method registered in the locked audit plan")
        else:
            raise EvidenceError("unknown audit execution mode")
        if len({job["check_key"] for job in job_spec["jobs"]}) != len(job_spec["jobs"]):
            raise EvidenceError("each job must have its own registered check key")
        for job in job_spec["jobs"]:
            method = job["method"]
            row = {"check_key": job["check_key"], "method": method, "parameters": job.get("parameters", {}),
                   "evidence_id": job.get("evidence_id")}
            support = effective_tool_scope(method, settings, matrix)
            row["verification_scope"] = support
            row["declared_method_scope"] = settings["methods"].get(method,"NOT_VERIFIED")
            row["matrix_method_scope"] = matrix["methods"].get(method,{}).get("numeric_validation","NOT_VERIFIED")
            row["policy_conflict"] = row["declared_method_scope"] != row["matrix_method_scope"]
            row["confirmation_status"] = "NOT_AUTHORIZED_BY_RUNNER"
            try:
                if support == "NOT_VERIFIED" or method not in MEASURES:
                    raise EvidenceError("method not verified for use")
                dependencies = matrix["methods"][method]["dependencies"]
                if any(result["software_versions"].get(pkg) != expected for pkg, expected in dependencies.items()):
                    raise EvidenceError("installed dependency version differs from the capability matrix")

                if method == "native_nav" and native is not None:
                    nav = native["series"]
                    args = [nav["date"], nav["nav"]]
                    options = {"observed_returns": nav["return_net"].iloc[1:],
                               "benchmark_return": nav["benchmark_return"].iloc[1:]}
                elif native is not None and method in {"describe", "hac"} and job.get("evidence_id") is None:
                    nav = native["series"].iloc[1:]
                    active = nav["return_net"] - nav["benchmark_return"]
                    if len(active) < job.get("min_observations", 1):
                        raise EvidenceError("native sample shorter than the recorded job requirement")
                    args, options = [active], {}
                else:
                    source_file = files[job["evidence_id"]]
                    if plan and not job.get("evidence_sha256"):
                        raise EvidenceError("locked statistical input SHA256 is required")
                    if job.get("evidence_sha256") and job["evidence_sha256"] != file_hash(source_file):
                        raise EvidenceError("method input differs from the locked evidence digest")
                    args, options = args_for(method, source_file)
                n = observation_count(method, args)
                minimum = job.get("min_observations")
                if n is not None:
                    row["observations"] = n
                    if (plan and minimum is None or minimum is not None and
                            (type(minimum) is not int or minimum < 1 or n < minimum)):
                        raise EvidenceError("sample shorter than the locked observation requirement, or requirement missing")
                if plan and method in {"describe","hac","ic_hac","bootstrap","spa_stepm","psr_dsr","pbo","factor","native_nav","portfolio","robustness","blocks"}:
                    meta = read_payload(source_file).get("metadata", {})
                    if any(meta.get(key) is not None and meta[key] != row["parameters"].get(key)
                           for key in ("frequency","overlap")):
                        raise EvidenceError("locked frequency or overlap does not match recorded observations")
                    row["sample_conventions"] = {key:meta.get(key,"UNATTESTED") for key in ("frequency","overlap")}
                if method == "spa_stepm" and row["parameters"].get("economic_claim") is not None and not options["benchmark_id"]:
                    raise EvidenceError("economic SPA claim requires bound benchmark identity")
                stats = MEASURES[method](*args, **{**row["parameters"], **options})
                if minimum is not None and method == "factor" and stats["n"] < minimum:
                    raise EvidenceError("usable factor IC observations below locked sample requirement")
                row["output_sha256"] = digest(json_safe(stats))
                row.update(execution_status="SUCCEEDED", result=stats)
            except EvidenceError as exc:
                row.update(execution_status="BLOCKED", audit_status="INCONCLUSIVE", reason=str(exc))
            except (ValueError, TypeError, KeyError, ArithmeticError, np.linalg.LinAlgError, RuntimeError) as exc:
                row.update(execution_status="ERROR", audit_status="INCONCLUSIVE", reason=type(exc).__name__)
            result["jobs"].append(row)
        if plan:
            _apply_review(result, files, request, plan, root, settings)
        result["execution_status"] = "COMPLETED"
    except (EvidenceError, ValueError, TypeError, KeyError, OSError) as exc:
        message = str(exc) if isinstance(exc, EvidenceError) else type(exc).__name__
        result["errors"].append(message)
        result["execution_status"] = "BLOCKED"
        if "SHA256 mismatch" in message:
            result["dimensions"]["CORRECTNESS"] = "FAIL"
            result["disposition"] = "REJECTED"
            result["checks"][0].update(status="FAIL", reason="hash differs from locked evidence")
    return json_safe(result)


def write_report(output, result):
    serialized = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    output = Path(output)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(serialized)
