#!/usr/bin/env python3
"""Validate Phase 02 research records locally, with optional bundle checks."""

import argparse
import json
import re
import sys
from collections import Counter
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path, PurePosixPath

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"
FORMAT = FormatChecker()


@FORMAT.checks("date-time", raises=ValueError)
def timestamp_format(value):
    if not isinstance(value, str):
        return True
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
        value,
    ):
        return False
    datetime.fromisoformat(value.upper())
    return True


def unique_mapping(pairs):
    result = {}
    for key, value in pairs:
        if not isinstance(key, str) or key in result:
            raise ValueError("mapping keys must be distinct strings")
        result[key] = value
    return result


class ContractLoader(yaml.SafeLoader):
    """Keep YAML timestamps as portable strings and reject duplicate keys."""
    yaml_implicit_resolvers = {
        key: [(tag, pattern) for tag, pattern in values if tag != "tag:yaml.org,2002:timestamp"]
        for key, values in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def construct_mapping(self, node, deep=False):
        return unique_mapping(self.construct_pairs(node, deep=deep))


def read_record(path):
    suffix = path.suffix.lower()
    with path.open(encoding="utf-8") as stream:
        if suffix == ".json":
            record = json.load(stream, object_pairs_hook=unique_mapping)
        elif suffix in {".yaml", ".yml"}:
            record = yaml.load(stream, Loader=ContractLoader)
        else:
            raise ValueError("expected a .json, .yaml or .yml file")
    json.dumps(record, allow_nan=False, check_circular=True)
    if not isinstance(record, dict):
        raise ValueError("a record must be a mapping")
    return record


def validators():
    schemas = {
        path.name.split(".")[0]: read_record(path)
        for path in SCHEMAS.glob("*.schema.json")
    }
    schemas.update(
        {
            (path.name.split(".")[0], "1.1"): read_record(path)
            for path in (SCHEMAS / "research_v11").glob("*.schema.json")
        }
    )
    for schema in schemas.values():
        Draft202012Validator.check_schema(schema)
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in schemas.values()
    )
    return {
        name: Draft202012Validator(schema, registry=registry, format_checker=FORMAT)
        for name, schema in schemas.items()
        if name != "research_common"
    }


def validator_key(record):
    kind = record.get("kind")
    return (kind, "1.1") if record.get("schema_version") == "1.1" else kind


def local_errors(record):
    def time(value):
        return datetime.fromisoformat(value.upper())

    if time(record["updated_at"]) < time(record["created_at"]):
        yield "updated_at precedes created_at"
    if record["id"] in [record["parent_id"], *record["linked_ids"]]:
        yield "parent_id and linked_ids cannot reference the record itself"

    kind = record["kind"]
    if kind == "research_task":
        if record["task_id"] != record["id"] or record["parent_id"] is not None:
            yield "task requires task_id == id and parent_id == null"
        policy = record["sample_policy"]
        periods = [policy[key]["window"] for key in ("development", "validation", "final_test", "forward")]
        known = [period for period in periods if period is not None]
        if any(period["start"] > period["end"] for period in known):
            yield "sample window has start after end"
        if any(left["end"] >= right["start"] for left, right in zip(known, known[1:])):
            yield "sample windows must be chronological and non-overlapping"
        exposure = policy["prior_exposure"]
        if exposure["status"] == "RECORDED" and not exposure["details"]:
            yield "recorded prior exposure requires details"
    elif kind == "experiment":
        window = record["sample"]["window"]
        if window["start"] > window["end"]:
            yield "sample window has start after end"
        if (record["parent_id"] is None) != (record["iteration_depth"] == 0):
            yield "root experiment requires depth 0 and child experiment requires positive depth"
        if record["parent_id"] is not None and not record["parent_id"].startswith("exp-"):
            yield "an experiment parent must be an experiment ID"
    elif kind == "experiment_result":
        for metric in record["metrics"]:
            if metric["value"] is None and metric["missing_reason"] is None:
                yield f"metric {metric['name']} has null value without missing_reason"
        if (record["compute_seconds"] is None or record["cost"] is None) and not record["limitations"]:
            yield "unknown resource usage requires limitations"
    elif kind == "research_decision":
        if record["change_flags"]["scope"] and record["approval_ref"] is None:
            yield "scope change requires an approval_ref"
    elif kind == "candidate":
        if record["supersedes_id"] == record["id"]:
            yield "candidate cannot supersede itself"
        if (record["candidate_version"] == 1) != (record["supersedes_id"] is None):
            yield "only candidate version 1 has no supersedes_id"
        if record["frozen_at"] is not None and not (
            time(record["created_at"]) <= time(record["frozen_at"]) <= time(record["updated_at"])
        ):
            yield "frozen_at must be within the record lifecycle"
        paths = [PurePosixPath(entry["path"]) for entry in record["file_manifest"]]
        if len(paths) != len(set(paths)):
            yield "file_manifest contains duplicate paths"
        if any(
            path.is_absolute() or ".." in path.parts or not path.parts
            or "\\" in str(path) or ":" in str(path)
            for path in paths
        ):
            yield "file_manifest paths must be package-relative POSIX paths"
    elif kind == "audit_submission":
        if record["submitted_at"] is not None and not (
            time(record["created_at"]) <= time(record["submitted_at"]) <= time(record["updated_at"])
        ):
            yield "submitted_at must be within the record lifecycle"


REF_FIELDS = {
    "hypothesis": ("independent_mechanism_id",),
    "factor": ("hypothesis_id",),
    "experiment": ("hypothesis_ids", "subject_id"),
    "experiment_result": ("experiment_id",),
    "research_decision": ("previous_experiment_id",),
    "strategy": ("factor_ids",),
    "portfolio": ("components",),
    "candidate": ("subject_id", "supersedes_id", "experiment_ids", "result_ids"),
    "audit_submission": ("candidate_id", "experiment_ids", "result_ids"),
}


def references(record):
    for field in ("task_id", "parent_id", "linked_ids", *REF_FIELDS.get(record["kind"], ())):
        value = record.get(field)
        for target in value if isinstance(value, list) else [value]:
            if target is not None and (
                field != "independent_mechanism_id" or target != record["id"]
            ):
                yield field, target


def check_experiment(record, index, task):
    sample = record["sample"]
    policy = task["sample_policy"][sample["purpose"].lower()]
    window = sample["window"]
    if sample["version"] != policy["version"] or not (
        policy["window"]["start"] <= window["start"] <= window["end"] <= policy["window"]["end"]
    ):
        yield "experiment sample must use the matching version and lie within its task window"
    parent = index.get(record["parent_id"])
    if parent is not None:
        if record["iteration_depth"] != parent["iteration_depth"] + 1:
            yield "experiment depth must be parent depth + 1"
        if record["attempt_type"] in {"RETRY", "REPRODUCTION"}:
            stable = [
                "subject_id",
                "hypothesis_ids",
                "sample",
                "config_version",
                "baseline",
                "comparison_plan",
                "falsification_criterion",
            ]
            if record["attempt_type"] == "REPRODUCTION":
                stable.append("code_version")
            if any(record.get(key) != parent.get(key) for key in stable):
                yield "retry or reproduction changed effective research inputs"
    limits = task["budget"]["limits"]
    depth_limit = limits.get("iteration_depth")
    if depth_limit is not None and record["iteration_depth"] > depth_limit:
        yield "experiment exceeds the task iteration depth limit"
    if (
        task["schema_version"] == "1.1"
        and "hypotheses" in limits
        and not any(
            index[hypothesis].get("independent_mechanism_id")
            for hypothesis in record["hypothesis_ids"]
            if hypothesis in index
        )
    ):
        yield "task with an explicit mechanism limit requires a classified hypothesis"


def check_candidate(record, index, results_by_experiment, subject_experiments):
    previous = index.get(record["supersedes_id"])
    if previous is not None and (
        previous["status"] not in {"FROZEN", "SUPERSEDED"}
        or previous["candidate_version"] + 1 != record["candidate_version"]
    ):
        yield "supersedes_id must identify a prior frozen candidate at version N-1"
    if record["status"] == "DRAFT":
        return
    subject = index[record["subject_id"]]
    for field in ("code_version", "config_version"):
        if record[field] != subject[field]:
            yield f"candidate {field} differs from its subject"
    experiments = set(record["experiment_ids"])
    if not subject_experiments[record["subject_id"]] & experiments:
        yield "candidate must include an experiment for the frozen subject"
    frozen_at = datetime.fromisoformat(record["frozen_at"].upper())
    earlier_subject_experiments = {
        exp_id
        for exp_id in subject_experiments[record["subject_id"]]
        if datetime.fromisoformat(index[exp_id]["created_at"].upper()) <= frozen_at
    }
    if not earlier_subject_experiments <= experiments:
        yield "candidate omitted subject experiments in the bundle at freeze time"
    results = [index[result_id] for result_id in record["result_ids"]]
    if experiments != {result["experiment_id"] for result in results}:
        yield "candidate results must cover precisely its listed experiments"
    if any(results_by_experiment[exp_id] != 1 for exp_id in experiments):
        yield "each frozen experiment must have exactly one result in the bundle"
    native_ids = {
        backtest_id
        for result in results
        if result["execution_status"] == "SUCCEEDED"
        and index[result["experiment_id"]]["subject_id"] == record["subject_id"]
        for backtest_id in result["native_backtest_ids"]
    }
    if not set(record["native_backtest_ids"]) <= native_ids:
        yield "candidate native backtests require successful results for its subject"


def check_submission(record, index, task):
    if record["status"] == "DRAFT":
        return
    candidate = index[record["candidate_id"]]
    if candidate["status"] not in {"FROZEN", "SUPERSEDED"}:
        yield "audit submission requires a frozen candidate"
        return
    submitted_at = datetime.fromisoformat(record["submitted_at"].upper())
    if submitted_at < datetime.fromisoformat(candidate["frozen_at"].upper()):
        yield "submission precedes candidate freeze"
    expected_type = "STRATEGY" if candidate["subject_id"].startswith("str-") else "PORTFOLIO"
    if record["audited_subject_type"] != expected_type:
        yield "audited_subject_type must match the candidate subject"
    for field in ("experiment_ids", "result_ids", "native_backtest_ids"):
        if set(record[field]) != set(candidate[field]):
            yield f"{field} differs from the frozen candidate"
    if record.get("evidence_scope") != candidate.get("evidence_scope"):
        yield "submission evidence scope differs from the frozen candidate"
    if any(record[field] != candidate[field] for field in ("code_version", "config_version")):
        yield "submission versions differ from those of the frozen candidate"
    if record["final_test_definition_ref"] != task["sample_policy"]["final_test"]["definition_ref"]:
        yield "final_test_definition_ref differs from the authorized task definition"


def check_budget_snapshot(record, task):
    snapshot = record.get("budget")
    if snapshot is None:
        return
    limits = task["budget"]
    if snapshot["currency"] != limits["currency"]:
        yield "decision budget currency differs from the task budget"
    if record["schema_version"] == "1.1":
        # Authoritative holds and approved budget revisions are available only in the ledger.
        return
    for dimension, limit in limits["limits"].items():
        used = snapshot["used"][dimension]
        remaining = snapshot["remaining"][dimension]
        if used is None:
            if remaining is not None:
                yield f"{dimension} remaining must be null when used is unknown"
        else:
            expected = max(Decimal(0), Decimal(str(limit)) - Decimal(str(used)))
            if remaining is None or Decimal(str(remaining)) != expected:
                yield f"{dimension} remaining must match the task limit minus recorded usage"


def bundle_errors(records):
    index = {record["id"]: record for record in records}
    results_by_experiment = Counter(
        record["experiment_id"] for record in records if record["kind"] == "experiment_result"
    )
    subject_experiments = {
        record["id"]: set() for record in records if record["kind"] in {"factor", "strategy", "portfolio"}
    }
    candidate_trials = Counter()
    results = {
        record["id"]: record
        for record in records
        if record["kind"] == "experiment_result"
    }
    for record in records:
        if record["kind"] == "experiment" and record["subject_id"] in subject_experiments:
            subject_experiments[record["subject_id"]].add(record["id"])
            if record["attempt_type"] == "CANDIDATE":
                candidate_trials[record["subject_id"]] += 1

    unresolved = set()
    for record in records:
        for field, target in references(record):
            if target not in index or index[target]["task_id"] != record["task_id"]:
                unresolved.add(record["id"])
                yield f"{record['id']}: {field} reference missing or belongs to another task: {target}"
    if unresolved:
        return

    for record in records:
        kind = record["kind"]
        task = index[record["task_id"]]
        problems = []
        if record["schema_version"] == "1.1" and task["schema_version"] != "1.1":
            yield f"{record['id']}: V1.1 exploration requires a V1.1 task"
        if kind == "experiment":
            problems.extend(check_experiment(record, index, task))
            if record["attempt_type"] == "CANDIDATE" and candidate_trials[record["subject_id"]] > 1:
                problems.append("candidate registration reused a subject ID")
            if record["status"] == "CLOSED" and results_by_experiment[record["id"]] != 1:
                problems.append("closed experiment requires exactly one result")
        elif kind == "experiment_result":
            experiment = index[record["experiment_id"]]
            if experiment["status"] != "CLOSED":
                problems.append("result requires a closed experiment")
            if any(record[field] != experiment[field] for field in ("code_version", "config_version")):
                problems.append("result versions differ from the experiment")
            if record["currency"] != task["budget"]["currency"]:
                problems.append("result currency differs from the task budget")
        elif kind == "research_decision":
            problems.extend(check_budget_snapshot(record, task))
            result = record.get("result_ref")
            if result:
                outcome = results.get(result["id"])
                encoded = json.dumps(
                    outcome,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode()
                if (
                    outcome is None
                    or outcome["task_id"] != task["id"]
                    or outcome["experiment_id"] != record["previous_experiment_id"]
                    or sha256(encoded).hexdigest() != result["sha256"]
                ):
                    problems.append(
                        "decision result does not match previous experiment and digest"
                    )
        elif kind == "candidate":
            problems.extend(check_candidate(record, index, results_by_experiment, subject_experiments))
        elif kind == "audit_submission":
            problems.extend(check_submission(record, index, task))
        for problem in problems:
            yield f"{record['id']}: {problem}"


def validate(paths, bundle=False):
    schema_validators = validators()
    records = []
    identifiers = set()
    errors = []
    for path in paths:
        try:
            record = read_record(path)
        except (OSError, UnicodeError, ValueError, TypeError, yaml.YAMLError) as exc:
            errors.append(f"{path}: cannot parse record ({type(exc).__name__})")
            continue
        kind = record.get("kind")
        if not isinstance(kind, str) or validator_key(record) not in schema_validators:
            errors.append(f"{path}: missing or unknown kind")
            continue
        issues = []
        for error in schema_validators[validator_key(record)].iter_errors(record):
            location = ".".join(map(str, error.absolute_path)) or "<root>"
            if error.validator == "required":
                info = ", ".join(key for key in error.validator_value if key not in error.instance)
                issues.append(f"{location}: missing required field(s): {info}")
            else:
                issues.append(f"{location}: does not satisfy {error.validator}")
        if not issues:
            issues.extend(local_errors(record))
            if record["id"] in identifiers:
                issues.append(f"duplicate record ID: {record['id']}")
            identifiers.add(record["id"])
        if issues:
            errors.extend(f"{path}: {issue}" for issue in dict.fromkeys(issues))
        else:
            records.append(record)
    if bundle and not errors:
        errors.extend(bundle_errors(records))
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", nargs="+", type=Path, help="One or more JSON/YAML record files.")
    parser.add_argument("--bundle", action="store_true", help="Require included, same-task links and check selected relationships.")
    args = parser.parse_args()
    errors = validate(args.records, args.bundle)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"PASS: {len(args.records)} research record(s)" + (" with bundle checks" if args.bundle else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
