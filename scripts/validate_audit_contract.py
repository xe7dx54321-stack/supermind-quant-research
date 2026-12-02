#!/usr/bin/env python3
"""Check Phase 03 audit record structure and declared relationships locally."""

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from validate_research_contract import FORMAT, read_record, validate as validate_research

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas/audit"
DIMENSIONS = ("CORRECTNESS", "VALIDITY", "SUITABILITY")
CORE = {
    ("A0", "CORRECTNESS"), ("A1", "CORRECTNESS"), ("A2", "CORRECTNESS"),
    ("A3", "VALIDITY"), ("A4", "VALIDITY"), ("A5", "VALIDITY"),
    ("A6", "VALIDITY"), ("A6", "CORRECTNESS"), ("A7", "VALIDITY"),
    ("A8", "SUITABILITY"),
}


def time(value):
    return datetime.fromisoformat(value.upper())


def get_validators():
    schemas = {path.name.split(".")[0]: read_record(path) for path in SCHEMAS.glob("*.schema.json")}
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values()
    )
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)
    return {
        kind: Draft202012Validator(schema, registry=registry, format_checker=FORMAT)
        for kind, schema in schemas.items() if kind != "audit_common"
    }


def record_errors(record):
    if record["kind"] == "audit_plan":
        if record["auditor_id"] in record["research_actor_ids"]:
            yield "auditor_id also appears as a research actor"
        if record["locked_at"] and time(record["locked_at"]) < time(record["created_at"]):
            yield "plan lock precedes creation"
        checks = record["planned_checks"]
        if len({item["check_key"] for item in checks}) != len(checks):
            yield "planned check keys must be unique"
        if not CORE <= {(item["module"], item["dimension"]) for item in checks if item["required"]}:
            yield "planned required checks must cover the A0–A8 policy mappings"
    elif record["kind"] == "audit_evidence_manifest":
        ids = [entry["evidence_id"] for entry in record["entries"]]
        if len(set(ids)) != len(ids):
            yield "evidence IDs must be unique"
    elif record["kind"] == "audit_check":
        for metric in record["measurements"]:
            interval = metric["interval"]
            if interval:
                lower, upper = interval["lower"], interval["upper"]
                if lower is None and upper is None or lower is not None and upper is not None and lower > upper:
                    yield "measurement interval needs ordered bounds or one finite bound"


def read_audit_records(paths):
    validators = get_validators()
    errors, records = [], []
    for path in paths:
        try:
            record = read_record(path)
        except (OSError, UnicodeError, ValueError, TypeError, yaml.YAMLError) as exc:
            errors.append(f"{path}: cannot parse ({type(exc).__name__})")
            continue
        kind = record.get("kind")
        if not isinstance(kind, str) or kind not in validators:
            errors.append(f"{path}: unknown audit record kind")
            continue
        invalid = list(validators[kind].iter_errors(record))
        if invalid:
            for error in invalid:
                location = ".".join(map(str, error.absolute_path)) or "<root>"
                errors.append(f"{path}: {location} violates {error.validator}")
        else:
            errors.extend(f"{path}: {error}" for error in record_errors(record))
            records.append(record)
    if len({record["id"] for record in records}) != len(records):
        errors.append("audit record IDs must be distinct in a bundle")
    return records, errors


def read_research_snapshot(paths, plan):
    errors = validate_research(paths)
    if errors:
        return errors
    task, candidate, submission = (read_record(path) for path in paths)
    if [record["kind"] for record in (task, candidate, submission)] != [
        "research_task", "candidate", "audit_submission"
    ]:
        return ["research binding requires task, candidate and submission in that order"]
    snapshot = plan["snapshot"]
    for field, record, path in zip(("task", "candidate", "submission"), (task, candidate, submission), paths):
        if snapshot[f"{field}_id"] != record["id"]:
            errors.append(f"{field} identity differs from the locked input")
        if snapshot[f"{field}_sha256"] != sha256(path.read_bytes()).hexdigest():
            errors.append(f"{field} file SHA256 differs from the locked input")
    if candidate["status"] not in {"FROZEN", "SUPERSEDED"} or submission["status"] not in {"SUBMITTED", "WITHDRAWN"}:
        errors.append("binding requires a frozen candidate and a submitted research package")
        return errors
    if (candidate["task_id"] != task["id"] or submission["task_id"] != task["id"]
            or submission["candidate_id"] != candidate["id"]):
        errors.append("research task, candidate and submission do not identify one package")
    if any(set(candidate[field]) != set(submission[field]) for field in ("experiment_ids", "result_ids", "native_backtest_ids")):
        errors.append("submission experiment, result and run references differ from the candidate")
    if any(candidate[field] != submission[field] for field in ("code_version", "config_version")):
        errors.append("submission versions differ from the frozen candidate")
    final = task["sample_policy"]["final_test"]
    if (
        submission["final_test_definition_ref"] != plan["final_sample"]["definition_ref"]
        or final["definition_ref"] != plan["final_sample"]["definition_ref"]
        or final["version"] != plan["final_sample"]["version"]
        or final["exposure"] == "SEEN" and plan["final_sample"]["exposure_at_lock"] == "UNSEEN"
    ):
        errors.append("final sample differs from the authorized task and submission or was already seen")
    if time(candidate["frozen_at"]) > time(submission["submitted_at"]) or time(submission["submitted_at"]) > time(plan["locked_at"]):
        errors.append("research freeze, submission and audit plan lock are out of order")
    if submission["status"] == "WITHDRAWN" and plan["purpose"] == "INDEPENDENT_AUDIT":
        errors.append("a withdrawn submission needs a new audit intake")
    return errors


def aggregate(checks, specs):
    dimensions = {}
    for dimension in DIMENSIONS:
        statuses = {
            check["status"] for check in checks
            if check["dimension"] == dimension and specs[check["check_key"]]["required"]
            and check["status"] != "NOT_APPLICABLE"
        }
        if "FAIL" in statuses:
            dimensions[dimension] = "FAIL"
        elif not statuses or "INCONCLUSIVE" in statuses:
            dimensions[dimension] = "INCONCLUSIVE"
        else:
            dimensions[dimension] = "PASS"
    if "FAIL" in dimensions.values():
        disposition = "REJECTED"
    elif set(dimensions.values()) == {"PASS"}:
        disposition = "ELIGIBLE"
    elif dimensions["CORRECTNESS"] == dimensions["SUITABILITY"] == "PASS":
        disposition = "OBSERVATION"
    else:
        disposition = "PENDING_EVIDENCE"
    return dimensions, disposition


def final_sample_errors(report, plan, evidence):
    events = report["final_sample_events"]
    role_map = {"AUTHORIZED": "AUTHORIZATION", "EXECUTED": "EXECUTION_LOG", "DISCLOSED": "OTHER"}
    event_types = [event["event"] for event in events]
    valid_order = ["AUTHORIZED", "EXECUTED", "DISCLOSED"]
    if event_types != valid_order[:len(event_types)]:
        yield "final sample events must be authorized, executed, then optionally disclosed"
    timestamps = [time(event["at"]) for event in events]
    if timestamps != sorted(timestamps) or any(stamp > time(report["created_at"]) for stamp in timestamps):
        yield "final sample timeline is out of order or after report creation"
    for event in events:
        found = evidence.get(event["evidence_id"])
        if not found or (event["event"] != "DISCLOSED" and found["role"] != role_map[event["event"]]):
            yield f"{event['event']} requires the matching final sample evidence"
        if event["actor"] in plan["research_actor_ids"]:
            yield "a research actor cannot authorize, execute or disclose the final sample"
        if event["event"] == "EXECUTED" and time(event["at"]) < time(plan["locked_at"]):
            yield "final sample execution precedes the locked plan"
    if report["final_sample_verdict"] == "INDEPENDENT_EVIDENCE_USED":
        if plan["final_sample"]["exposure_at_lock"] != "UNSEEN" or "EXECUTED" not in event_types:
            yield "independent final evidence requires an unseen sample at lock and authorized execution"


def bundle_errors(records, research_paths):
    kinds = Counter(record["kind"] for record in records)
    if any(kinds[kind] != 1 for kind in ("audit_plan", "audit_report", "audit_evidence_manifest")):
        yield "a bundle needs exactly one audit plan, evidence manifest and report"
        return
    plan = next(record for record in records if record["kind"] == "audit_plan")
    report = next(record for record in records if record["kind"] == "audit_report")
    manifest = next(record for record in records if record["kind"] == "audit_evidence_manifest")
    checks = [record for record in records if record["kind"] == "audit_check"]
    if plan["status"] != "LOCKED":
        yield "a completed bundle needs a locked audit plan"
        return
    if research_paths:
        yield from read_research_snapshot(research_paths, plan)
    if any(
        record["plan_id"] != plan["id"] or record["purpose"] != plan["purpose"]
        or time(record["created_at"]) < time(plan["locked_at"])
        for record in [report, manifest, *checks]
    ):
        yield "child records must match the locked plan, purpose and timeline"
    if (report["evidence_manifest_id"] != manifest["id"] or report["snapshot"] != plan["snapshot"]
            or report["auditor_id"] != plan["auditor_id"]):
        yield "report must identify the locked input, audit actor and evidence manifest"
    if any(time(record["created_at"]) > time(report["created_at"]) for record in [manifest, *checks]):
        yield "report creation must follow its evidence manifest and check records"
    evidence = {entry["evidence_id"]: entry for entry in manifest["entries"]}
    if any((entry["data_access"] == "SYNTHETIC") != (plan["purpose"] == "SYNTHETIC") for entry in evidence.values()):
        yield "synthetic evidence cannot be mixed with independent audit evidence"
    specs = {item["check_key"]: item for item in plan["planned_checks"]}
    if set(report["check_ids"]) != {check["id"] for check in checks} or Counter(
        check["check_key"] for check in checks
    ) != Counter(specs.keys()):
        yield "report must enumerate one check record for each planned check"
        return
    for check in checks:
        key = check["check_key"]
        spec = specs[key]
        if (check["module"], check["dimension"]) != (spec["module"], spec["dimension"]):
            yield f"{key}: module or dimension differs from the plan"
        if not set(check["evidence_ids"]) <= evidence.keys():
            yield f"{key}: evidence IDs must exist in the manifest"
        if check["status"] == "NOT_APPLICABLE" and (
            spec["non_applicability_rule"] is None or spec["required"] and spec["module"] not in {"A3", "A7"}
        ):
            yield f"{key}: applicability cannot be waived under this plan and policy"
        method = check["method_used"]
        if method == spec["method"]:
            if check["fallback_reason"] is not None:
                yield f"{key}: primary method cannot report a fallback reason"
        elif method != spec["fallback"] or check["fallback_reason"] is None:
            yield f"{key}: method was not planned or lacks the fallback trigger"
        if spec["statistical_design"] and check["status"] in {"PASS", "FAIL"}:
            if not check["measurements"] or check["first_results_access_at"] is None:
                yield f"{key}: confirmatory verdict requires measurements and an access timestamp"
        if check["module"] == "A6" and check["dimension"] == "VALIDITY" and check["status"] == "PASS":
            if report["final_sample_verdict"] != "INDEPENDENT_EVIDENCE_USED":
                yield f"{key}: OOS validity PASS requires independently used final evidence"
        accessed_at = check["first_results_access_at"]
        if accessed_at and not time(plan["locked_at"]) <= time(accessed_at) <= time(check["created_at"]):
            yield f"{key}: confirmatory access outside the locked plan timeline"
    dimensions, disposition = aggregate(checks, specs)
    if report["dimensions"] != dimensions or report["disposition"] != disposition:
        yield "three-dimensional verdict or disposition disagrees with required checks"
    yield from final_sample_errors(report, plan, evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", nargs="+", type=Path, help="Audit JSON/YAML records.")
    parser.add_argument("--bundle", action="store_true", help="Check the relationships inside one audit bundle.")
    parser.add_argument("--research", nargs=3, type=Path, metavar=("TASK", "CANDIDATE", "SUBMISSION"))
    args = parser.parse_args()
    if args.research and not args.bundle:
        parser.error("--research requires --bundle")
    records, errors = read_audit_records(args.records)
    if args.bundle and not errors:
        errors.extend(bundle_errors(records, args.research))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"PASS: {len(records)} audit record(s)" + (" with bundle checks" if args.bundle else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
