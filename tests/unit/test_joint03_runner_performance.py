"""Reference risk metrics and the restrictive, non-production Runner boundary."""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import audit.runner as runner
from audit.adapters.evidence import EvidenceError, file_hash
from audit.statistics import base, performance, temporal
from control.admission import load_matrix
from control.canonical import digest
from scripts.validate_research_contract import read_record

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("method", ["holm", "spa_stepm", "hac", "ic_hac", "bootstrap"])
@pytest.mark.parametrize("status", ["PASS", "FAIL"])
def test_n01_n02_n06_n07_n09_no_statistical_declaration_can_override_legacy_runner(
    method, status
):
    plan = {
        "planned_checks": [{"check_key": "check", "statistical_design": {"test": True}}]
    }
    job = {
        "check_key": "check",
        "method": method,
        "execution_status": "SUCCEEDED",
        "result": {
            "p_values": {"consistent": 0.35},
            "results": [{"p_adjusted": 0.4, "reject": False}],
        },
    }
    declared = {"check_key": "check", "dimension": "VALIDITY", "status": status}
    assert (
        runner.legacy_review_checks(plan, [declared], [job])[0]["status"]
        == "INCONCLUSIVE"
    )


def test_n08_n11_n12_matrix_downgrades_and_real_correctness_failure_remains():
    matrix = load_matrix()
    settings = {
        "methods": {
            "hac": "REFERENCE_VERIFIED",
            "romanowolf_general": "REFERENCE_VERIFIED",
        }
    }
    assert runner.effective_tool_scope("hac", settings, matrix) == "NUMERIC_ONLY"
    assert (
        runner.effective_tool_scope("romanowolf_general", settings, matrix)
        == "NOT_VERIFIED"
    )
    plan = {"planned_checks": [{"check_key": "data-error", "statistical_design": None}]}
    evidence = {
        "check_key": "data-error",
        "dimension": "CORRECTNESS",
        "status": "FAIL",
        "reason": "reconciled dates differ",
    }
    assert runner.legacy_review_checks(plan, [evidence], [])[0]["status"] == "FAIL"


def formal_job(
    tmp_path, monkeypatch, *, hash_mode="CORRECT", min_n=4, policy="1.0", data_freq=None
):
    settings = read_record(ROOT / "config/audit_tools.yaml")
    dates = pd.bdate_range("2023-02-02", periods=10).strftime("%Y-%m-%d").tolist()
    meta = {"expected_dates": dates, "outcome_column": "return_net"}
    if data_freq:
        meta["frequency"] = data_freq
    rows = [{"date": day, "return_net": i / 1000} for i, day in enumerate(dates)]
    evidence = tmp_path / "evidence.json"
    evidence.write_text(json.dumps({"data": {"metadata": meta, "rows": rows}}))
    job = dict(
        check_key="check",
        method="describe",
        parameters={"frequency": "DAILY"},
        evidence_id="data",
        min_observations=min_n,
    )
    if hash_mode != "MISSING":
        job["evidence_sha256"] = (
            file_hash(evidence) if hash_mode == "CORRECT" else "0" * 64
        )
    jobs = tmp_path / "jobs.json"
    jobs.write_text(json.dumps({"jobs": [job]}))
    # Phase03 locking and candidate hashing are exercised end-to-end by the existing formal bundle test.
    monkeypatch.setattr(
        runner,
        "_validate_phase03",
        lambda *_: {"planned_checks": [{"check_key": "check", "method": "describe"}]},
    )
    return runner.run(
        tmp_path,
        {
            "mode": "FORMAL_TOOLS",
            "policy_version": policy,
            "jobs_id": "jobs",
            "files": [
                {"id": key, "path": file.name, "sha256": file_hash(file)}
                for key, file in [("data", evidence), ("jobs", jobs)]
            ],
        },
        settings,
    )


@pytest.mark.parametrize(
    ("hash_mode", "min_n", "data_freq", "reason"),
    [
        ("MISSING", 4, None, "SHA256 is required"),
        ("WRONG", 4, None, "differs from the locked evidence digest"),
        ("CORRECT", 25, None, "shorter"),
        ("CORRECT", None, None, "requirement missing"),
        ("CORRECT", 4, "MONTHLY", "frequency or overlap"),
    ],
)
def test_n03_n04_locked_data_digest_frequency_and_observation_floor(
    tmp_path, monkeypatch, hash_mode, min_n, data_freq, reason
):
    report = formal_job(
        tmp_path, monkeypatch, hash_mode=hash_mode, min_n=min_n, data_freq=data_freq
    )
    assert (
        report["jobs"][0]["execution_status"] == "BLOCKED"
        and reason in report["jobs"][0]["reason"]
    )
    assert report["disposition"] == "PENDING_EVIDENCE"


def test_n11_n13_execution_error_is_not_statistical_failure_and_output_is_hashed(
    tmp_path, monkeypatch
):
    report = formal_job(tmp_path, monkeypatch)
    job = report["jobs"][0]
    assert job["output_sha256"] == digest(job["result"])
    assert (
        job["observations"] == 10
        and job["confirmation_status"] == "NOT_AUTHORIZED_BY_RUNNER"
    )
    assert report["production_receipt"] == "OPEN"

    def broken(*args, **kwargs):
        raise RuntimeError("synthetic failure")

    monkeypatch.setitem(runner.MEASURES, "describe", broken)
    report = formal_job(tmp_path, monkeypatch)
    assert report["jobs"][0]["execution_status"] == "ERROR"
    assert report["jobs"][0]["audit_status"] == "INCONCLUSIVE"
    assert report["disposition"] == "PENDING_EVIDENCE"
    assert (
        formal_job(tmp_path, monkeypatch, policy="1.1")["execution_status"] == "BLOCKED"
    )


def test_n10_ordered_common_regression_index_is_not_length_alignment():
    days = pd.bdate_range("2023-01-03", periods=20)
    y = pd.Series(np.sin(np.arange(20)), index=days)
    factors = pd.DataFrame({"factor": np.arange(20)}, index=days)
    args = dict(
        frequency="DAILY",
        maxlags=2,
        overlap=2,
        alpha=0.05,
        alternative="less",
        dependence_justified=True,
    )
    assert base.hac_regression(y, factors, **args)["input_alignment"] == "LABELLED"
    with pytest.raises(EvidenceError, match="positional"):
        base.hac_regression(y, factors.to_numpy(), **args)
    with pytest.raises(EvidenceError, match="indices differ"):
        base.hac_regression(y, factors.iloc[::-1], **args)


def test_o01_o04_performance_amounts_and_three_benchmark_conventions():
    dates = ["2023-01-01", "2023-04-01", "2023-07-01", "2024-01-01"]
    levels = [100, 120, 90, 121]
    b = np.array([0.05, 0.01, 0.02])
    r = np.array([0.20, -0.25, 31 / 90])
    actual = performance.review_nav(
        dates,
        levels,
        periods_per_year=4,
        frequency="QUARTERLY",
        benchmark_return=b,
        observed_returns=r,
        cash_flows_absent=True,
    )
    wealth = 1.21
    bwealth = np.prod(1 + b)
    assert actual["cagr_calendar"] == pytest.approx(wealth ** (365.2425 / 365) - 1)
    assert actual["periods_based_annual_return"] == pytest.approx(wealth ** (4 / 3) - 1)
    assert actual["cumulative_return"] == pytest.approx(0.21)
    assert actual["max_drawdown"] == pytest.approx(-0.25)
    assert (
        actual["drawdown_duration"]["sessions"] == 2
        and actual["nav_anchor"]["value"] == 100
    )
    assert actual["cumulative_return_difference"] == pytest.approx(wealth - bwealth)
    assert actual["relative_wealth_return"] == pytest.approx(wealth / bwealth - 1)
    assert actual["compounded_active_period_returns"] == pytest.approx(
        np.prod(1 + r - b) - 1
    )
    assert actual["information_ratio"] == pytest.approx(
        (r - b).mean() / (r - b).std(ddof=1) * 2
    )
    assert actual["sharpe_conventional"] is None and actual["sharpe_lo"] is None
    assert performance.periodic_rf(0.12, 12) == pytest.approx(1.12 ** (1 / 12) - 1)
    with pytest.raises(EvidenceError, match="cash-flow"):
        performance.review_nav(dates, levels, periods_per_year=4, frequency="QUARTERLY")
    with pytest.raises(EvidenceError, match="reconciliation"):
        performance.review_nav(
            dates,
            levels,
            periods_per_year=4,
            frequency="QUARTERLY",
            observed_returns=[0.1, 0.2, 0.3],
            cash_flows_absent=True,
        )


def test_o05_o08_euler_risk_signed_and_singular_boundaries():
    components = pd.DataFrame({"a": [1, -1, 1, -1], "b": [1, -0.9, 1.1, -1]})
    w = pd.Series([0.9, -0.2], index=components.columns)
    result = performance.portfolio_risk(
        components, w, frequency="DAILY", estimator_source="static"
    )
    assert sum(result["risk_contribution"].values()) == pytest.approx(
        result["period_volatility"]
    )
    assert result["risk_contribution"]["b"] < 0
    assert result["evidence_scope"] == "STATIC_WEIGHTS_NOT_NATIVE_PORTFOLIO_PERFORMANCE"
    with pytest.raises(EvidenceError, match="align"):
        performance.portfolio_risk(
            components, w.iloc[::-1], frequency="DAILY", estimator_source="static"
        )
    singular = components.assign(b=components.a)
    assert (
        performance.portfolio_risk(
            singular, w, frequency="DAILY", estimator_source="static"
        )["covariance_rank"]
        == 1
    )
    with pytest.raises(EvidenceError, match="nonpositive"):
        performance.portfolio_risk(
            singular,
            pd.Series([1, -1], index=w.index),
            frequency="DAILY",
            estimator_source="static",
        )
    with pytest.raises(EvidenceError, match="nonpositive"):
        performance.lo_sharpe([0.01, 0.01, 0.01], periods=12, lags=1)


def test_o09_o10_complete_scenarios_and_regime_timing():
    days = pd.bdate_range("2023-01-03", periods=5)
    data = pd.DataFrame({"baseline": [0.01] * 5, "stress": [-0.01] * 5}, index=days)
    regimes = pd.Series(["CALM"] * 5, index=days)
    options = dict(
        frequency="DAILY",
        scenario_registry={"baseline": "BASELINE", "stress": "COST_STRESS"},
        regime_labels=regimes,
    )
    result = temporal.robustness(data, "baseline", **options)
    assert result["applicability"] == "DESCRIPTIVE"
    assert result["full"]["cumulative_difference_from_baseline"]["stress"] < 0
    assert result["regime_evidence"] == "EX_POST_DESCRIPTIVE_ONLY"
    with pytest.raises(EvidenceError, match="scenario"):
        temporal.robustness(data.drop(columns="stress"), "baseline", **options)
    with pytest.raises(EvidenceError, match="after"):
        temporal.robustness(
            data,
            "baseline",
            **options,
            regime_rule_ref="synthetic",
            regime_available_at=(days + pd.Timedelta(days=1)).tz_localize(
                "Asia/Shanghai"
            ),
        )


def test_n08_actual_version_drift_blocks_tool_execution(tmp_path, monkeypatch):
    actual = runner.version
    monkeypatch.setattr(
        runner,
        "version",
        lambda name: "unapproved-version" if name == "scipy" else actual(name),
    )
    result = formal_job(tmp_path, monkeypatch)
    assert result["jobs"][0]["execution_status"] == "BLOCKED"
    assert "installed dependency version" in result["jobs"][0]["reason"]
