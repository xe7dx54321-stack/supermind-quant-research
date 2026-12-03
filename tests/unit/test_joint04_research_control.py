"""Joint review 04 acceptance cases through the authoritative broker."""

import json

import pytest

from control import ledger
from control.canonical import ControlError, digest
from control.contracts import checked
from test_phase05_control import (
    ADMIN,
    AUDIT,
    RESEARCH,
    RESOURCES,
    ROOT,
    Fixture,
    template,
)


def facts(env, exp_id, conclusion="NOT_SUPPORTED"):
    return env.call(
        RESEARCH,
        "record_experiment_outcome",
        task_id=env.task_id,
        experiment_id=exp_id,
        feedback="synthetic economic feedback",
        conclusion=conclusion,
    )


def repeat(env, attempt_type, *, code=None, config=None):
    return {
        **env.exp,
        "id": "exp-followup",
        "parent_id": env.exp["id"],
        "iteration_depth": 1,
        "attempt_type": attempt_type,
        "code_version": code or env.exp["code_version"],
        "config_version": config or env.exp["config_version"],
    }


def decision(env, *, action="STOP", previous=None, remaining=None):
    record = env.namespaced(template("research_decision"))
    record.update(action=action, parent_id=previous, previous_experiment_id=previous)
    with ledger.transaction(env.service.db, write=False) as db:
        budget = env.service.budget_state(db, env.task_id)
        maximum = db.execute(
            "SELECT COALESCE(MAX(json_extract(body,'$.iteration_depth')),0) FROM records "
            "WHERE kind='experiment' AND task_id=?",
            (env.task_id,),
        ).fetchone()[0]
    for field in ("used", "remaining"):
        record["budget"][field] = {
            key: budget[key][field]
            for key in (
                "hypotheses",
                "candidates",
                "remote_runs",
                "backtests",
                "freezes",
                "compute_seconds",
            )
        }
        record["budget"][field]["cost"] = budget["fees_minor"][field] / 100
    record["budget"]["used"]["iteration_depth"] = maximum
    record["budget"]["remaining"]["iteration_depth"] = 2 - maximum
    if remaining is not None:
        record["budget"]["remaining"]["candidates"] = remaining
    return record


def other_experiment(env, name):
    other = {**env.strategy, "id": f"str-{name}"}
    env.call(RESEARCH, "register", payload=other)
    return env.make_experiment(other["id"], f"exp-{name}")


def test_p01_false_budget_snapshot_is_rejected(tmp_path):
    env = Fixture(tmp_path / "state")
    record = decision(env, remaining=999)
    record["budget"]["used"]["candidates"] = 0
    with pytest.raises(ControlError, match="differs from the ledger"):
        env.call(RESEARCH, "register", payload=record)
    assert env.call(RESEARCH, "status", task_id=env.task_id)["state"] == "ACTIVE"


def test_p02_p03_p04_stop_keeps_unknown_holds_and_allows_reconciliation(tmp_path):
    env = Fixture(tmp_path / "state")
    pending = env.reserve()["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=pending, scenario="UNKNOWN")
    # Reserve an unrelated execution under a different configuration.
    obj = {
        **env.strategy,
        "id": "str-distinct",
        "config_version": "distinct-configuration",
    }
    env.call(RESEARCH, "register", payload=obj)
    remaining = {
        **env.exp,
        "id": "exp-distinct",
        "subject_id": obj["id"],
        "config_version": obj["config_version"],
    }
    env.call(RESEARCH, "register", payload=remaining)
    reserved = env.reserve("request-reserved", [remaining["id"]])["attempt_id"]
    record = decision(env)
    record["budget"]["remaining"]["remote_runs"] += 1
    with pytest.raises(ControlError, match="remote_runs remaining"):
        env.call(RESEARCH, "register", payload=record)
    stopped = env.call(RESEARCH, "register", payload=decision(env))
    assert (
        stopped["ledger_facts"]["unknown_reserved_by_attempt"][pending]["remote_runs"]
        == 1
    )
    assert stopped["ledger_facts"]["budget"]["remote_runs"]["remaining"] == 1
    with pytest.raises(ControlError, match="task is stopped"):
        env.reserve("request-after-stop")
    with pytest.raises(ControlError, match="while stopped"):
        env.call(RESEARCH, "dispatch", attempt_id=reserved)
    with pytest.raises(ControlError, match="stopped"):
        env.call(RESEARCH, "register", payload={**env.strategy, "id": "str-after-stop"})
    with pytest.raises(ControlError, match="COMMANDER"):
        env.call(
            RESEARCH,
            "resume_research",
            task_id=env.task_id,
            approval_ref="no",
            why="no",
        )
    env.call(
        ADMIN,
        "adjust_budget",
        task_id=env.task_id,
        resource="remote_runs",
        new_limit=4,
        approval_ref="synthetic adjustment",
        why="technical reconciliation",
    )
    assert env.call(RESEARCH, "status", task_id=env.task_id)["state"] == "STOPPED"
    with pytest.raises(ControlError, match="original task"):
        env.call(
            ADMIN,
            "create_task",
            payload={**env.task, "id": "task-renamed", "task_id": "task-renamed"},
            extensions={"data_units": 10, "storage_bytes": 10},
            approval_ref="renamed",
        )
    env.call(RESEARCH, "cancel", attempt_id=reserved, why="stopped before dispatch")
    with pytest.raises(ControlError, match="settled execution"):
        facts(env, env.exp["id"])
    evidence = env.upload(ADMIN, b"synthetic unknown reconciled", "CONTROL", "recovery")
    env.call(
        ADMIN,
        "reconcile",
        attempt_id=pending,
        status="FAILED",
        actual=RESOURCES,
        evidence_id=evidence["artifact_id"],
        why="reconciled failure",
    )
    facts(env, env.exp["id"], "INCONCLUSIVE")
    facts(env, remaining["id"], "INCONCLUSIVE")
    env.upload(RESEARCH, b"additional failure log", "RESEARCH", "failure")
    assert (
        env.call(
            RESEARCH,
            "close_research",
            task_id=env.task_id,
            why="deliver zero qualified candidates",
        )["status"]
        == "CLOSED"
    )


def test_p05_p06_reject_is_branch_local_and_requires_real_feedback(tmp_path):
    env = Fixture(tmp_path / "state")
    unrelated = other_experiment(env, "independent")
    rejected = decision(env, action="REJECT", previous=env.exp["id"])
    with pytest.raises(ControlError, match="recorded result"):
        env.call(RESEARCH, "register", payload=rejected)
    env.complete()
    rejected = decision(env, action="REJECT", previous=env.exp["id"])
    reply = env.call(RESEARCH, "register", payload=rejected)
    assert reply["ledger_facts"]["result_ref"]["sha256"] == digest(env.result)
    with pytest.raises(ControlError, match="rejected"):
        env.call(RESEARCH, "register", payload=repeat(env, "REPRODUCTION"))
    assert env.reserve("request-independent", [unrelated["id"]])["state"] == "RESERVED"


def test_p07_budget_stop_can_finish_with_no_frozen_candidates(tmp_path):
    env = Fixture(tmp_path / "state", remote_limit=0)
    assert env.reserve()["status"] == "STOP"
    facts(env, env.exp["id"], "INCONCLUSIVE")
    closed = env.call(
        RESEARCH, "close_research", task_id=env.task_id, why="budget exhausted"
    )
    assert closed["status"] == "CLOSED"
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["freezes"]["used"]
        == 0
    )


def test_p03_independent_resume_needs_approval(tmp_path):
    env = Fixture(tmp_path / "state")
    env.call(RESEARCH, "register", payload=decision(env))
    with pytest.raises(ControlError, match="reason"):
        env.call(
            ADMIN, "resume_research", task_id=env.task_id, approval_ref="", why="review"
        )
    reply = env.call(
        ADMIN,
        "resume_research",
        task_id=env.task_id,
        approval_ref="synthetic instruction",
        why="authorized after review",
    )
    assert reply["state"] == "ACTIVE"
    assert env.reserve()["state"] == "RESERVED"


def test_q01_q03_success_cannot_be_retried_with_changed_inputs(tmp_path):
    env = Fixture(tmp_path / "state")
    env.complete()
    with pytest.raises(ControlError, match="settled failed or cancelled"):
        env.call(
            RESEARCH, "register", payload=repeat(env, "RETRY", code="changed-signal")
        )
    with pytest.raises(ControlError, match="substantive research inputs"):
        env.call(
            RESEARCH,
            "register",
            payload=repeat(env, "RETRY", config="changed-settings"),
        )
    record = {
        **env.exp,
        "id": "exp-new",
        "subject_id": "str-new",
        "config_version": "changed-settings",
    }
    env.call(
        RESEARCH,
        "register",
        payload={**env.strategy, "id": "str-new", "config_version": "changed-settings"},
    )
    env.call(RESEARCH, "register", payload=record)
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["candidates"][
            "used"
        ]
        == 2
    )


def test_q02_failed_repair_requires_independent_evidence_and_keeps_candidate_count(
    tmp_path,
):
    env = Fixture(tmp_path / "state")
    failed = env.reserve()["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=failed, scenario="FAILED")
    facts(env, env.exp["id"], "INCONCLUSIVE")
    source = env.upload(RESEARCH, b"synthetic technical fix only", "RESEARCH", "code")
    followup = repeat(env, "RETRY", code=source["sha256"])
    with pytest.raises(ControlError, match="independent technical repair"):
        env.call(RESEARCH, "register", payload=followup)
    evidence = env.upload(
        ADMIN, b"synthetic independent diff review", "CONTROL", "repair"
    )
    args = dict(
        task_id=env.task_id,
        experiment_id=env.exp["id"],
        code_sha256=source["sha256"],
        evidence_id=evidence["artifact_id"],
        why="reviewed technical fix",
    )
    with pytest.raises(ControlError, match="COMMANDER"):
        env.call(RESEARCH, "verify_retry_repair", **args)
    env.call(ADMIN, "verify_retry_repair", **args)
    env.call(RESEARCH, "register", payload=followup)
    attempt = env.reserve("request-technical", [followup["id"]])["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=attempt)
    facts(env, followup["id"])
    budget = env.call(RESEARCH, "status", task_id=env.task_id)["budget"]
    assert budget["candidates"]["used"] == 1
    assert budget["remote_runs"]["used"] == 2


def test_q04_exact_reproduction_spends_execution_but_not_candidate_budget(tmp_path):
    env = Fixture(tmp_path / "state")
    env.complete()
    with pytest.raises(ControlError, match="identical code"):
        env.call(
            RESEARCH, "register", payload=repeat(env, "REPRODUCTION", code="different")
        )
    reproduction = repeat(env, "REPRODUCTION")
    env.call(RESEARCH, "register", payload=reproduction)
    attempt = env.reserve("request-reproduction", [reproduction["id"]])["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=attempt)
    facts(env, reproduction["id"])
    budget = env.call(RESEARCH, "status", task_id=env.task_id)["budget"]
    assert budget["candidates"]["used"] == 1 and budget["remote_runs"]["used"] == 2


def test_q06_q08_renaming_an_unresolved_run_does_not_allow_redispatch(tmp_path):
    env = Fixture(tmp_path / "state")
    attempt = env.reserve()["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=attempt, scenario="UNKNOWN")
    with pytest.raises(ControlError, match="settled"):
        env.call(RESEARCH, "register", payload=repeat(env, "RETRY"))
    renamed = other_experiment(env, "renamed")
    with pytest.raises(ControlError, match="unresolved equivalent"):
        env.reserve("request-renamed", [renamed["id"]])
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["candidates"][
            "used"
        ]
        == 2
    )


@pytest.mark.parametrize(
    "bad",
    [
        {"remote_call_ids": ["call-fabricated"]},
        {"compute_seconds": 0},
        {"cost": 999},
        {"currency": "USD"},
    ],
)
def test_r01_r02_r03_forged_facts_rejected(tmp_path, bad):
    env = Fixture(tmp_path / "state")
    run = env.call(RESEARCH, "dispatch", attempt_id=env.reserve()["attempt_id"])
    result = template("experiment_result")
    result.update(
        code_version=env.exp["code_version"],
        config_version=env.exp["config_version"],
        native_backtest_ids=[run["remote_id"]],
        remote_call_ids=[f"call-{run['attempt_id']}"],
        compute_seconds=1,
    )
    result.update(bad)
    with pytest.raises(ControlError, match="facts or currency"):
        env.call(RESEARCH, "register", payload=result)


def test_q05_r05_r06_r07_three_candidates_one_run_separate_negative_findings(tmp_path):
    env = Fixture(tmp_path / "state")
    ids = [
        env.exp["id"],
        other_experiment(env, "second")["id"],
        other_experiment(env, "third")["id"],
    ]
    attempt = env.reserve("request-three", ids)["attempt_id"]
    env.call(RESEARCH, "dispatch", attempt_id=attempt)
    outcomes = [facts(env, key)["id"] for key in ids]
    with ledger.transaction(env.service.db, write=False) as db:
        snapshot = env.service.research_snapshot(db, env.task_id)
    assert set(snapshot["attempts"][attempt]["experiment_ids"]) == set(ids)
    for key in outcomes:
        record = snapshot["records"][key]["record"]
        assert (record["execution_status"], record["research_conclusion"]) == (
            "SUCCEEDED",
            "NOT_SUPPORTED",
        )
        assert record["remote_call_ids"] == [f"call-{attempt}"]
        assert record["compute_seconds"] is None and record["cost"] is None
    budget = env.call(RESEARCH, "status", task_id=env.task_id)["budget"]
    assert budget["candidates"]["used"] == 3
    assert budget["remote_runs"]["used"] == budget["compute_seconds"]["used"] == 1


def test_q07_s01_s02_s03_s04_s06_s07_freeze_current_and_unrelated_histories(tmp_path):
    env = Fixture(tmp_path / "state")
    env.submit()
    candidate = env.frozen["candidate_id"]
    before = env.call(AUDIT, "audit_package", candidate_id=candidate)[
        "research_lineage"
    ]
    assert before["frozen_snapshot_status"] == "VERIFIED"
    assert {"hypothesis", "factor", "strategy"} <= {
        row["record"]["kind"] for row in before["frozen"]["records"].values()
    }
    later = other_experiment(env, "later")
    incomplete = env.call(AUDIT, "audit_package", candidate_id=candidate)[
        "research_lineage"
    ]
    assert (
        incomplete["current_task"]["search_coverage"]["recorded_history"]
        == "INCOMPLETE"
    )
    failed = env.reserve("request-later", [later["id"]])["attempt_id"]
    run = env.call(RESEARCH, "dispatch", attempt_id=failed, scenario="FAILED")
    failure = facts(env, later["id"], "INCONCLUSIVE")["id"]
    failure_decision = decision(env, action="REJECT", previous=later["id"])
    env.call(RESEARCH, "register", payload=failure_decision)
    env.call(
        ADMIN,
        "adjust_budget",
        task_id=env.task_id,
        resource="remote_runs",
        new_limit=9,
        approval_ref="synthetic budget",
        why="test visibility",
    )
    unrelated = Fixture(tmp_path / "state", service=env.service, suffix="unrelated")
    env.sample()
    after = env.call(AUDIT, "audit_package", candidate_id=candidate)["research_lineage"]
    assert (
        after["frozen"] == before["frozen"] and after["freeze_integrity"] == "VERIFIED"
    )
    assert after["later_same_task_experiment_ids"] == [later["id"]]
    current = after["current_task"]
    assert unrelated.exp["id"] not in current["records"]
    assert current["records"][failure]["record"]["execution_status"] == "FAILED"
    assert any(item["id"] in run["artifacts"].values() for item in current["artifacts"])
    assert current["budget_limits"][-1]["new_limit"] == 9
    assert current["decisions"][-1]["entity"] == failure_decision["id"]
    assert current["search_coverage"]["unobserved_search"] == "INCONCLUSIVE"
    with pytest.raises(ControlError, match="AUDIT"):
        env.call(RESEARCH, "audit_package", candidate_id=candidate)


def versioned(record):
    return {**record, "schema_version": "1.1", "protocol_version": "1.1"}


def exploration_task(env, *, explicit_limits=False):
    env.suffix = "open"
    task = versioned(env.namespaced(template("research_task")))
    task["research_type"] = "HYBRID_MODEL_AND_FACTOR_DISCOVERY"
    task.pop("benchmark")
    if explicit_limits:
        task["budget"]["limits"].update(hypotheses=1, iteration_depth=0)
    else:
        task["budget"]["limits"].pop("hypotheses")
        task["budget"]["limits"].pop("iteration_depth")
    env.task_id = task["id"]
    env.call(
        ADMIN,
        "create_task",
        payload=task,
        extensions={"data_units": 20, "storage_bytes": 100000},
        approval_ref="synthetic exploration",
    )
    env.grant("research", "RESEARCH", "*")
    env.grant("auditor", "AUDIT", "*")
    return task


def exploratory_records(env):
    code = env.upload(
        RESEARCH, b"synthetic and user-generated model declaration", "RESEARCH", "code"
    )
    config = env.upload(
        RESEARCH, b'{"model":"adaptive-representation"}', "RESEARCH", "config"
    )
    versions = dict(code_version=code["sha256"], config_version=config["sha256"])
    factor = versioned(env.namespaced(template("factor")))
    for key in (
        "hypothesis_id",
        "hypothesis_alignment",
        "near_zero_rule",
        "fiscal_year_alignment",
        "complexity",
        "originality_comparison",
        "redundancy_plan",
        "incremental_plan",
    ):
        factor.pop(key)
    factor.update(
        parent_id=None,
        status="REGISTERED",
        role=["ALPHA", "LIQUIDITY_STATE"],
        evaluation_method="CUSTOM_RANK_TRANSFORM",
        **versions,
    )
    strategy = versioned(env.namespaced(template("strategy")))
    for key in ("benchmark", "exposure", "eligibility", "cost", "weighting"):
        strategy.pop(key)
    strategy.update(status="REGISTERED", **versions)
    portfolio = versioned(env.namespaced(template("portfolio")))
    for key in (
        "benchmark",
        "redundancy",
        "overlap",
        "incremental_plan",
        "exposures",
        "trading_constraints",
    ):
        portfolio.pop(key)
    portfolio.update(
        portfolio_type="HYBRID", components=[factor["id"], strategy["id"]], **versions
    )
    experiment = versioned(env.namespaced(template("experiment")))
    for key in (
        "falsification_criterion",
        "baseline",
        "comparison_plan",
        "estimated_resources",
    ):
        experiment.pop(key)
    experiment.update(status="REGISTERED", hypothesis_ids=[], **versions)
    other = {
        **experiment,
        "id": "exp-combination-open",
        "subject_id": portfolio["id"],
        "parent_id": experiment["id"],
        "iteration_depth": 1,
    }
    return (factor, strategy, portfolio, experiment, other), (code, config)


def test_s05_v11_dynamic_batch_and_combination_freeze_after_stop(tmp_path):
    env = Fixture(tmp_path / "state")
    exploration_task(env)
    records, (code, config) = exploratory_records(env)
    factor, strategy, portfolio, initial, followup = records
    checked(factor, "factor")
    with pytest.raises(ControlError):
        checked(
            {**factor, "schema_version": "1.0", "protocol_version": "1.0"}, "factor"
        )
    reservation = dict(
        request_id="request-exploratory-batch",
        recipe="SIMULATED",
        scope="synthetic",
        resources=RESOURCES,
    )
    args = dict(task_id=env.task_id, records=list(records), reservation=reservation)
    result = env.call(RESEARCH, "register_batch", **args)
    duplicate = env.call(RESEARCH, "register_batch", **args)
    assert duplicate["reservation"]["attempt_id"] == result["reservation"]["attempt_id"]
    assert duplicate["reservation"]["duplicate"]
    run = env.call(RESEARCH, "dispatch", attempt_id=result["reservation"]["attempt_id"])
    outcomes = [facts(env, key["id"])["id"] for key in (initial, followup)]
    assert (
        env.call(RESEARCH, "status", task_id=env.task_id)["budget"]["hypotheses"][
            "limit"
        ]
        is None
    )

    feedback = versioned(env.namespaced(template("research_decision")))
    feedback.pop("budget")
    feedback.update(
        action="INVESTIGATE_INTERACTION",
        previous_experiment_id=followup["id"],
        parent_id=followup["id"],
        result_ref={"id": outcomes[0], "sha256": "a" * 64},
    )
    with pytest.raises(ControlError, match="mismatched"):
        env.call(RESEARCH, "register", payload=feedback)
    feedback.pop("result_ref")
    captured = env.call(RESEARCH, "register", payload=feedback)
    assert captured["ledger_facts"]["result_ref"]["id"] == outcomes[1]
    env.call(
        RESEARCH,
        "register",
        payload={**feedback, "id": "dec-stop-open", "action": "STOP"},
    )
    candidate = env.namespaced(template("candidate"))
    candidate.update(
        status="DRAFT",
        frozen_at=None,
        subject_id=portfolio["id"],
        parent_id=portfolio["id"],
        experiment_ids=[initial["id"], followup["id"]],
        result_ids=outcomes,
        native_backtest_ids=[run["remote_id"]],
        code_version=code["sha256"],
        config_version=config["sha256"],
    )
    data = env.upload(RESEARCH, b"synthetic registered data scope", "RESEARCH", "data")
    files = [
        dict(role=role, path=path, artifact_id=key)
        for role, path, key in (
            ("CODE", "model.py", code["artifact_id"]),
            ("CONFIG", "config.json", config["artifact_id"]),
            ("DATA_DECLARATION", "data.json", data["artifact_id"]),
            (
                "NATIVE_BACKTEST",
                "synthetic.txt",
                run["artifacts"]["synthetic-output.txt"],
            ),
        )
    ]
    freeze = env.call(RESEARCH, "freeze", payload=candidate, files=files)
    submission = env.namespaced(template("audit_submission"))
    submission.update(
        audited_subject_type="PORTFOLIO",
        **{
            key: candidate[key]
            for key in (
                "experiment_ids",
                "result_ids",
                "native_backtest_ids",
                "code_version",
                "config_version",
            )
        },
    )
    env.call(RESEARCH, "submit", payload=submission)
    package = env.call(AUDIT, "audit_package", candidate_id=freeze["candidate_id"])
    frozen = package["research_lineage"]["frozen"]
    assert {factor["id"], strategy["id"], portfolio["id"], followup["id"]} <= frozen[
        "records"
    ].keys()
    assert frozen["task_state"] == "STOPPED"
    assert {
        item["related_id"]
        for item in frozen["links"]
        if item["relation"] == "components"
    } == {
        factor["id"],
        strategy["id"],
    }


def test_exploration_batch_is_atomic_and_cannot_leave_sample_scope(tmp_path):
    env = Fixture(tmp_path / "state")
    exploration_task(env)
    records, _ = exploratory_records(env)
    amended = {
        **records[-1],
        "sample": {**records[-1]["sample"], "purpose": "FINAL_TEST"},
    }
    with pytest.raises(ControlError, match="contract rejected"):
        env.call(
            RESEARCH,
            "register_batch",
            task_id=env.task_id,
            records=[*records[:-1], amended],
        )
    status = env.call(RESEARCH, "status", task_id=env.task_id)
    assert status["budget"]["candidates"]["used"] == 0
    reservation = dict(
        request_id="request-atomic",
        recipe="SIMULATED",
        scope="synthetic",
        resources={**RESOURCES, "remote_runs": 7},
    )
    denied = env.call(
        RESEARCH,
        "register_batch",
        task_id=env.task_id,
        records=list(records),
        reservation=reservation,
    )
    assert denied["status"] == "STOP"
    status = env.call(RESEARCH, "status", task_id=env.task_id)
    assert status["budget"]["candidates"]["used"] == 0 and status["attempts"] == {}


def test_explicit_user_mechanism_and_depth_limits_still_apply(tmp_path):
    env = Fixture(tmp_path / "state")
    exploration_task(env, explicit_limits=True)
    records, _ = exploratory_records(env)
    with pytest.raises(ControlError, match="classified hypothesis"):
        env.call(RESEARCH, "register_batch", task_id=env.task_id, records=list(records))
    hypothesis = versioned(env.namespaced(template("hypothesis")))
    for key in (
        "economic_mechanism",
        "expected_direction",
        "scope",
        "holding_period",
        "testable_claim",
        "falsification_condition",
        "alternative_explanations",
    ):
        hypothesis.pop(key)
    hypothesis["evidence"] = []
    amended = [
        (
            {**item, "hypothesis_ids": [hypothesis["id"]]}
            if item["kind"] == "experiment"
            else item
        )
        for item in records
    ]
    with pytest.raises(ControlError, match="iteration depth exceeds"):
        env.call(
            RESEARCH,
            "register_batch",
            task_id=env.task_id,
            records=[hypothesis, *amended],
        )
    budget = env.call(RESEARCH, "status", task_id=env.task_id)["budget"]
    assert budget["hypotheses"]["used"] == 0
    assert budget["candidates"]["used"] == 0


def test_s06_s07_case_without_audit_rights_and_holdout_bytes(tmp_path):
    env = Fixture(tmp_path / "state")
    env.submit()
    sample_id = env.sample()
    package = env.call(AUDIT, "audit_package", candidate_id=env.frozen["candidate_id"])
    assert "body_base64" not in json.dumps(package)
    with ledger.transaction(env.service.db, write=False) as db:
        holdout = ledger.row(db, "samples", sample_id)["artifact_id"]
    with pytest.raises(ControlError, match="unavailable"):
        env.call(RESEARCH, "read_artifact", task_id=env.task_id, artifact_id=holdout)
    assert holdout not in json.dumps(
        package["research_lineage"]["current_task"]["artifacts"]
    )


def test_s01_s07_authoritative_objectives_family_and_linked_exposure_metadata(tmp_path):
    from control.confirmation_registry import sample_binding

    root = ROOT
    env = Fixture(tmp_path / "state")
    env.submit()
    sample_id = env.sample()
    joint02 = root / "tests/fixtures/joint02"
    campaign = json.loads((joint02 / "campaign.json").read_text())
    env.call(ADMIN, "register_confirmation_campaign", campaign=campaign)
    objectives = json.loads(
        (
            root / "tasks/templates/audit_v11/research_objectives.template.json"
        ).read_text()
    )
    objectives.update(
        task_id=env.task_id,
        task_sha256=digest(env.task),
        research_campaign_id=campaign["research_campaign_id"],
    )
    with pytest.raises(ControlError, match="COMMANDER"):
        env.call(RESEARCH, "bind_research_objectives", docket=objectives)
    env.call(ADMIN, "bind_research_objectives", docket=objectives)
    review = env.upload(
        ADMIN, b"synthetic independence record", "CONTROL", "independence"
    )
    family = json.loads((joint02 / "family.json").read_text())
    with ledger.transaction(env.service.db, write=False) as db:
        sample = ledger.row(db, "samples", sample_id)
        artifact = ledger.row(db, "artifacts", sample["artifact_id"])
        family["planned_looks"][0]["sample"] = sample_binding(
            sample, artifact["sha256"]
        )
        seq = db.execute(
            "SELECT seq FROM events WHERE action='SAMPLE_REGISTERED' AND entity=?",
            (sample_id,),
        ).fetchone()["seq"]
    family["exposure_history_ref"] = dict(
        sample_registration_event=seq, review_artifact_id=review["artifact_id"]
    )
    family["family_members"][0]["candidate"] = dict(
        candidate_id=env.frozen["candidate_id"], freeze_sha256=env.frozen["sha256"]
    )
    verified = env.call(ADMIN, "reserve_confirmation_family", family=family)
    env.call(
        ADMIN,
        "record_sample_exposure",
        sample_id=sample_id,
        observed_at="2020-01-01T00:00:00Z",
        evidence_id=review["artifact_id"],
        why="synthetic prior exposure",
    )
    lineage = env.call(AUDIT, "audit_package", candidate_id=env.frozen["candidate_id"])[
        "research_lineage"
    ]
    assert lineage["structured_objectives"] == objectives
    assert (
        lineage["confirmation_families"][0]["family_sha256"]
        == verified["family_sha256"]
    )
    assert lineage["sample_exposures"][0]["action"] == "EXTERNAL_EXPOSURE"
    assert review["artifact_id"] not in json.dumps(lineage)
