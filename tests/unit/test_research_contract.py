import json
from pathlib import Path

import pytest

from scripts.validate_research_contract import read_record, validate

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "tasks/templates"
FIXTURES = ROOT / "tests/fixtures/research"
BUNDLE = sorted(TEMPLATES.glob("*.yaml")) + sorted(FIXTURES.glob("*.yaml"))


def template(kind):
    return TEMPLATES / f"{kind}.template.yaml"


def write_record(tmp_path, record, name=None):
    path = tmp_path / f"{name or record['id']}.json"
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    return path


def test_r01_complete_task_and_all_templates():
    assert validate([template("research_task")]) == []
    assert validate(BUNDLE, bundle=True) == []


@pytest.mark.parametrize("required", ["scope", "user_constraints"])
def test_r02_requires_scope_and_constraints(tmp_path, required):
    task = read_record(template("research_task"))
    del task[required]
    assert any(required in error for error in validate([write_record(tmp_path, task)]))


def test_r03_hypothesis_requires_economic_mechanism(tmp_path):
    hypothesis = read_record(template("hypothesis"))
    hypothesis["economic_mechanism"] = " "
    errors = validate([write_record(tmp_path, hypothesis)])
    assert any("economic_mechanism" in error for error in errors)


def test_r04_batch_keeps_separate_experiments_and_results(tmp_path):
    experiment_a = read_record(FIXTURES / "exp-sim-factor-a.yaml")
    experiment_b_path = FIXTURES / "exp-sim-factor-b.yaml"
    experiment_b = read_record(experiment_b_path)
    results = [read_record(FIXTURES / f"res-sim-factor-{label}.yaml") for label in "ab"]

    assert experiment_a["batch_id"] == experiment_b["batch_id"]
    assert experiment_a["subject_id"] != experiment_b["subject_id"]
    assert {result["experiment_id"] for result in results} == {experiment_a["id"], experiment_b["id"]}
    assert results[0]["remote_call_ids"] == results[1]["remote_call_ids"]
    assert validate(BUNDLE, bundle=True) == []

    experiment_b["subject_id"] = experiment_a["subject_id"]
    invalid = [path for path in BUNDLE if path != experiment_b_path]
    invalid.append(write_record(tmp_path, experiment_b))
    assert any("reused a subject ID" in error for error in validate(invalid, bundle=True))


def test_r05_execution_success_can_have_unsupported_hypothesis(tmp_path):
    path = FIXTURES / "res-sim-factor-b.yaml"
    result = read_record(path)
    assert result["execution_status"] == "SUCCEEDED"
    assert result["research_conclusion"] == "NOT_SUPPORTED"
    assert result["metrics"][0]["value"] is None
    assert validate([path]) == []

    result["metrics"][0]["missing_reason"] = None
    assert any("missing_reason" in error for error in validate([write_record(tmp_path, result)]))


def test_r06_budget_exhausted_with_zero_candidates_for_audit(tmp_path):
    related = [
        template("research_task"), template("hypothesis"), template("factor"),
        FIXTURES / "fac-sim-turnover-b.yaml",
        FIXTURES / "exp-sim-factor-a.yaml", FIXTURES / "exp-sim-factor-b.yaml",
        FIXTURES / "res-sim-factor-a.yaml", FIXTURES / "res-sim-factor-b.yaml",
    ]
    task = read_record(related[0])
    limits = task["budget"]["limits"]
    limits["candidates"] = 2
    decision = read_record(template("research_decision"))
    decision.update(
        parent_id="exp-sim-factor-b", previous_experiment_id="exp-sim-factor-b",
        actual_feedback="合成演练。候选额度用完，当前无可送审候选。",
    )
    used = dict(hypotheses=1, candidates=2, remote_runs=1, backtests=0,
                iteration_depth=0, freezes=0, compute_seconds=4, cost=0)
    decision["budget"].update(used=used, remaining={key: limit-used[key] for key, limit in limits.items()})
    assert decision["action"] == "STOP"
    assert decision["budget"]["remaining"]["candidates"] == 0
    records = [*related[1:], write_record(tmp_path, task), write_record(tmp_path, decision)]
    assert validate(records, bundle=True) == []

    decision["budget"]["remaining"]["candidates"] = 1
    write_record(tmp_path, decision)
    assert any("candidates remaining" in error for error in validate(records, bundle=True))
    decision["budget"]["remaining"]["candidates"] = 0

    decision["next_experiment_plan"] = "另开一轮"
    assert any("next_experiment_plan" in error for error in validate([write_record(tmp_path, decision)]))


def test_r07_research_experiment_cannot_declare_final_test(tmp_path):
    experiment = read_record(template("experiment"))
    experiment["sample"]["purpose"] = "FINAL_TEST"
    assert any("sample.purpose" in error for error in validate([write_record(tmp_path, experiment)]))


@pytest.mark.parametrize("field, value", [("code_version", None), ("evidence", []), ("file_manifest", [])])
def test_r08_freeze_requires_versions_and_evidence(tmp_path, field, value):
    candidate = read_record(template("candidate"))
    candidate[field] = value
    assert any(field in error for error in validate([write_record(tmp_path, candidate)]))


def test_r09_new_freeze_version_must_have_new_identity(tmp_path):
    candidate = read_record(template("candidate"))
    new_version = {**candidate, "reason": "模拟修改后另存版本，历史记录保留。"}
    duplicate = write_record(tmp_path, new_version, "overwrite")
    assert any("duplicate record ID" in error for error in validate([*BUNDLE, duplicate], bundle=True))

    new_version.update(id="cand-sim-fixed-v2", candidate_version=2, supersedes_id=candidate["id"])
    assert validate([*BUNDLE, write_record(tmp_path, new_version)], bundle=True) == []


def test_r10_research_cannot_assign_approved(tmp_path):
    candidate = read_record(template("candidate"))
    candidate["status"] = "APPROVED"
    assert any("status" in error for error in validate([write_record(tmp_path, candidate)]))


def test_r11_multi_strategy_requires_portfolio_review(tmp_path):
    portfolio = read_record(template("portfolio"))
    portfolio.update(portfolio_type="MULTI_STRATEGY", components=["str-sim-fixed", "str-sim-secondary"])
    assert validate([write_record(tmp_path, portfolio)]) == []
    portfolio["requires_portfolio_audit"] = False
    assert any("requires_portfolio_audit" in error for error in validate([write_record(tmp_path, portfolio)]))

    submission_path = template("audit_submission")
    submission = read_record(submission_path)
    submission["audited_subject_type"] = "PORTFOLIO"
    paths = [path for path in BUNDLE if path != submission_path]
    assert any("audited_subject_type" in error for error in validate(
        [*paths, write_record(tmp_path, submission)], bundle=True
    ))
