from hashlib import sha256
from pathlib import Path
from statistics import NormalDist
import math

import numpy as np
import pandas as pd
import pytest

from audit.adapters.evidence import EvidenceError, candidate_matrix, day_index, factoranalyse_layout
from audit.runner import run
from audit.statistics import base, factors, performance, resampling, selection, temporal
from tests.fixtures.phase04.synthetic import SEED, autoregressive, candidate_data, factor_panel

ROOT = Path(__file__).resolve().parents[2]


def day_keys(n):
    return pd.bdate_range("2023-01-02", periods=n).strftime("%Y-%m-%d").tolist()


def factor_options():
    return dict(holding_period=1, quantiles=2, frequency="DAILY", neutralization="none",
                dictionary_ref="test-dictionary", label_basis="synthetic execution close",
                redundancy_columns=["similar_factor"])


def test_t01_nav_reference():
    dates = ["2023-01-01", "2023-04-01", "2023-07-01", "2024-01-01"]
    nav = np.array([100.0, 120.0, 90.0, 121.0])
    r = np.array([0.2, -0.25, 31/90])
    output = performance.review_nav(dates, nav, periods_per_year=4, frequency="TEST",
                                    risk_free_return=np.zeros(3), observed_returns=r, cash_flows_absent=True)
    assert output["cumulative_return"] == pytest.approx(0.21, abs=1e-12)
    assert output["cagr_calendar"] == pytest.approx(1.21**(365.2425/365)-1, abs=1e-12)
    assert output["max_drawdown"] == pytest.approx(-0.25, abs=1e-12)
    expected = float(np.mean(r) * 2 / np.std(r, ddof=1))
    assert output["sharpe_conventional"] == pytest.approx(expected, abs=1e-12)
    assert output["drawdown_duration"]["sessions"] == 2
    assert performance.periodic_rf(0.12, 12) == pytest.approx(1.12**(1/12)-1)


def test_t02_factor_references_and_official_layout():
    rows = factor_panel()
    result = factors.evaluate_factor(rows, **factor_options())
    assert list(result["pearson_ic"].values()) == pytest.approx([1, 1], abs=1e-12)
    assert list(result["rank_ic"].values()) == pytest.approx([1, 1], abs=1e-12)
    assert result["group_monotonicity_spearman"] == pytest.approx(1)
    assert result["redundancy"]["similar_factor"]["mean_rank_correlation"] == pytest.approx(1)
    assert result["group_returns"][0]["mean_forward_return"] == pytest.approx(0.015)
    assert result["group_returns"][2]["mean_forward_return"] == pytest.approx(0.035)
    assert result["long_short_benchmark"][0]["long_short_gross"] == pytest.approx(0.02)
    assert result["turnover_proxy"][0]["top_membership_replacement"] == 0
    panel = pd.DataFrame([[1, np.nan]], index=["asset-1"], columns=day_keys(2))
    output = factoranalyse_layout(panel, factor_id="roc", dictionary_ref="test-dictionary")
    assert output["missing_reason"].iloc[1] == "OFFICIAL_FACTOR_VALUE_MISSING"


def forecasts(value=100):
    previous = dict(security_id="X",metric_id="profit",currency="CNY",unit="CNY",slot="FY2",snapshot_date="2022-12-30",available_at="2022-12-30T08:00:00+08:00",value=value)
    current = {**previous,"slot":"FY1","snapshot_date":"2023-01-03","available_at":"2023-01-03T08:00:00+08:00","value":120}
    return previous, current


def test_t03_fiscal_year():
    old, new = forecasts()
    result = factors.earnings_revision(old, new, min_abs_baseline=1.0, policy_ref="test",
        decision_at="2023-01-03T09:30:00+08:00", max_age_days=30,
        fiscal_mapping={"basis":"SNAPSHOT_DATE","offsets":{"FY1":0,"FY2":1},"version":"synthetic-1","dictionary_ref":"fixture"})
    assert {key: result[key] for key in ("value", "target_fiscal_year", "missing_reason")} == {"value": 0.2, "target_fiscal_year": 2023, "missing_reason": None}
    new["slot"] = "FY2"
    assert factors.earnings_revision(old, new, min_abs_baseline=1.0, policy_ref="test",
        decision_at="2023-01-03T09:30:00+08:00", max_age_days=30,
        fiscal_mapping={"basis":"SNAPSHOT_DATE","offsets":{"FY1":0,"FY2":1},"version":"synthetic-1","dictionary_ref":"fixture"})["missing_reason"] == "DIFFERENT_FISCAL_YEAR"


@pytest.mark.parametrize("value, reason", [(1e-6, "NEAR_ZERO_BASELINE"), (None, "MISSING_FORECAST")])
def test_t04_denominator_and_missing(value, reason):
    old, new = forecasts(value)
    result = factors.earnings_revision(old, new, min_abs_baseline=1.0, policy_ref="test",
        decision_at="2023-01-03T09:30:00+08:00", max_age_days=30,
        fiscal_mapping={"basis":"SNAPSHOT_DATE","offsets":{"FY1":0,"FY2":1},"version":"synthetic-1","dictionary_ref":"fixture"})
    assert result["value"] is None
    assert result["missing_reason"] == reason


def test_t05_untradable_label_start():
    data = factor_panel()
    data.loc[0, "forward_return_start"] = "2023-01-03T09:20:00+08:00"
    with pytest.raises(EvidenceError, match="violates timing"):
        factors.evaluate_factor(data, **factor_options())


def test_t06_future_extreme_does_not_filter_membership():
    data = factor_panel()
    data.loc[data["security_id"].eq("asset-1"), "factor_value"] = 3  # exact tie at group boundary
    baseline = factors.evaluate_factor(data, **factor_options())
    altered = data.sample(frac=1, random_state=7)
    altered.loc[altered.index == 0, "forward_return"] = 1e8
    altered.loc[altered.index == 1, ["forward_return", "missing_reason"]] = [np.nan, "MISSING_PRICE"]
    output = factors.evaluate_factor(altered, **factor_options())
    key = lambda row: (row["observation_at"], row["security_id"])
    assert sorted(output["membership"], key=key) == sorted(baseline["membership"], key=key)
    assert output["coverage"]["evaluation_rows"] == baseline["coverage"]["evaluation_rows"] - 1
    assert output["parameters"]["filter_zscore"] is None
    dates = pd.bdate_range("2023-01-02", periods=6, tz="UTC", freq="B")
    prices = pd.DataFrame({"X": [1, 2, 1, 2, 1e8, 2]}, index=dates)
    reference = factors.forward_prices(prices, dates[:-1], dates[1:], calendar=dates, periods=1)
    assert reference.iloc[3, 0] == 5e7 - 1


def test_t07_iid_reference():
    data = [-0.04,-0.01,0.02,0.07,0.11]
    result = base.describe(data, frequency="DAILY", ac_lags=2)
    assert result["mean"] == pytest.approx(0.03)
    assert result["std"] == pytest.approx(math.sqrt(sum((x-0.03)**2 for x in data)/4), rel=1e-12)
    options = dict(minimum_effect=0, design_effect=0.5, planning_sd=1, alpha=0.05, target_power=0.8,
                   frequency="DAILY", alternative="two-sided", planning_source="fixed design")
    assert base.prospective_power(**options, assumption="IID")["n_required"] == 34
    assert base.prospective_power(**options, assumption="LONG_RUN_SD")["n_required"] == 32


def test_t08_hac_and_joint_bootstrap():
    y = autoregressive()
    config = dict(frequency="DAILY", overlap=2, alpha=0.05, alternative="two-sided", dependence_justified=True)
    output = base.hac_regression(y, maxlags=5, **config)
    u = y - y.mean()
    manual = (np.dot(u,u) + 2 * sum((1-j/6)*np.dot(u[j:],u[:-j]) for j in range(1,6))) / (len(y)*(len(y)-1))
    error = output["standard_errors"]["intercept"]
    assert error**2 == pytest.approx(manual, rel=1e-12)
    assert error > y.std(ddof=1)/math.sqrt(len(y))
    x = pd.Series(y/100)
    args = dict(frequency="DAILY", periods_per_year=252, block_size=10,reps=199,seed=SEED,min_blocks=4,
                stationarity_justified=True, alpha=0.05)
    for name in ("stationary", "circular", "moving"):
        output = resampling.bootstrap_returns(x,x,pd.Series(0.0,index=x.index),**args,method=name)
        assert output["metrics"]["paired_active_mean"]["interval"] == [0.0,0.0]
    paired = resampling.bootstrap_returns(x,x*0,pd.Series(0.0,index=x.index),**args,method="stationary")
    independent = resampling.bootstrap_returns(x,x*0,pd.Series(0.0,index=x.index),**{**args,"block_size":1},method="stationary")
    width = lambda result: np.diff(result["metrics"]["paired_active_mean"]["interval"])[0]
    assert width(paired) > width(independent)
    optimum = resampling.recommended_blocks(x.to_frame("ar"),frequency="DAILY")
    assert optimum["lengths"]["ar"]["stationary"] > 1


def test_t09_holm_reference():
    rows = [{"id":chr(97+i),"hypothesis":f"H{i}","direction":"greater","p_value":p}
            for i,p in enumerate([0.01,0.03,0.04])]
    result = base.holm(rows,family_id="test-family",alpha=0.05,frequency="DAILY")
    assert [r["p_adjusted"] for r in result["results"]] == pytest.approx([0.03,0.06,0.06],abs=1e-14)
    assert [r["reject"] for r in result["results"]] == [True,False,False]


def spa_options(returns):
    return dict(family=list(returns.columns),family_ref="synthetic registry",frequency="DAILY",
                loss_rule="negative_net_return",block_size=8,reps=299,seed=SEED,method="stationary",
                fwer=0.05,spa_primary="consistent",min_blocks=4,stationarity_justified=True)


def test_t10_spa_and_stepm_direction():
    data, benchmark = candidate_data()
    positive = resampling.family_comparison(data,benchmark,**spa_options(data))
    negative = resampling.family_comparison(data,benchmark,**{**spa_options(data),"loss_rule":"supplied_loss"})
    assert positive["mean_loss_improvement"]["winner"] > 0
    assert positive["family_rejects_null"] and "winner" in positive["stepm_superior_models"]
    assert "loser" not in positive["stepm_superior_models"]
    assert "loser" in negative["stepm_superior_models"] and "winner" not in negative["stepm_superior_models"]


def test_t11_duplications_preserved_and_audited():
    data, benchmark = candidate_data(duplicate=True)
    output = resampling.family_comparison(data,benchmark,**spa_options(data))
    assert output["family"] == list(data.columns)
    assert output["perfect_duplicate_columns"] == [["winner-copy","winner"]]
    dsr = selection.sharpe_selection(data, selected="winner",family=list(data.columns),family_ref="test",
                                      frequency="DAILY",minimum_sharpe=0.0,effective_trials=[2,4],
                                      dependence_basis="synthetic iid approximation",trials_basis="known duplicate",
                                      min_observations=20)
    assert dsr["actual_candidates"] == 4
    assert dsr["correlation"]["winner"]["winner-copy"] == pytest.approx(1)


def test_t12_psr_and_dsr_reference():
    sr, n, skew, kurtosis = 0.12, 240, -0.3, 4.5
    variance = 0.01
    normal = NormalDist()
    gamma = 0.5772156649015329
    floor = math.sqrt(variance) * ((1-gamma)*normal.inv_cdf(1-1/10) + gamma*normal.inv_cdf(1-1/(10*math.e)))
    reference = normal.cdf((sr-floor)*math.sqrt(n-1)/math.sqrt(1-skew*sr+(kurtosis-1)*sr*sr/4))
    assert selection.expected_max_sharpe(variance,10,version=selection.LEGACY_APPROXIMATION) == pytest.approx(floor, abs=1e-13)
    assert selection.psr_from_moments(sr,n,skew,kurtosis,floor) == pytest.approx(reference,abs=1e-13)
    assert selection.psr_from_moments(0.1,100,0.0,3.0,0.1) == 0.5
    assert selection.expected_max_sharpe(0.2,1) == 0.0
    with pytest.raises(EvidenceError,match="kurtosis"):
        selection.psr_from_moments(sr,n,0,0,0.0)


def test_t13_cscv_hand_enumerated():
    matrix = pd.DataFrame({"a":[3]*4+[1]*4, "b":[1]*4+[3]*4, "c":[2]*8})
    options = dict(family=["a","b","c"],family_ref="complete",frequency="DAILY",slices=2,
                   metric="mean_return",upstream_exposure="PREDEFINED",max_partitions=20)
    output = selection.cscv(matrix,**options)
    assert output["pbo"] == 1.0
    assert [row["winner"] for row in output["partitions"]] == ["a","b"]
    assert [row["oos_rank"] for row in output["partitions"]] == [1,1]
    assert [row["logit"] for row in output["partitions"]] == pytest.approx([math.log(1/3)]*2)
    assert output["mean_degradation_oos_minus_is"] == -2
    matrix["c"] = matrix["a"]
    output = selection.cscv(matrix,**options)
    assert output["partitions"][0]["is_ties"] == 2
    assert output["partitions"][0]["oos_rank"] == 1.5


def test_t14_incomplete_family_and_no_auto_pass(tmp_path):
    settings = {"policy_version":"1.0"}
    report = run(tmp_path,{"mode":"FORMAL_TOOLS","policy_version":"1.0","files":[
        {"id":"plan","path":"missing","sha256":"0"*64},
    ]},settings)
    assert report["disposition"] == "PENDING_EVIDENCE"
    assert set(report["dimensions"].values()) == {"INCONCLUSIVE"}
    with pytest.raises(EvidenceError,match="registered family"):
        candidate_matrix(pd.DataFrame({"candidate_id":["a"],"date":["2023-01-02"],
                                       "return_net":[0.1],"benchmark_return":[0.0]}),
                         expected_dates=["2023-01-02"],family=["a","b"])


@pytest.mark.parametrize("dates", [["2023-01-02","2023-01-02"],["2023-01-03","2023-01-02"],["2023-01-02"]])
def test_t15_dates(dates):
    with pytest.raises(EvidenceError):
        day_index(dates,["2023-01-02","2023-01-03"])


def test_t16_window_overlap():
    cal = day_keys(12)
    train = [{"id":"crossing","start":cal[0],"end":cal[4]},
             {"id":"past","start":cal[0],"end":cal[1]},
             {"id":"embargo","start":cal[6],"end":cal[7]},
             {"id":"future","start":cal[8],"end":cal[9]}]
    test = [{"id":"test","start":cal[4],"end":cal[5]}]
    purge = temporal.purge_and_embargo(train,test,calendar=cal,embargo_sessions=1)
    assert [row["reason"] for row in purge["removed"]] == ["PURGED_LABEL_OVERLAP","EMBARGOED_EVENT_START"]
    assert purge["kept"] == ["past","future"] and not purge["chronological_train_only"]
    splits = temporal.walk_forward(cal,train=4,select=2,test=2,step=2)
    assert all(fold["train"][-1] < fold["selection"][0] < fold["test"][0] for fold in splits)


def test_t17_euler_risk_exact():
    r = pd.DataFrame({"A":[1,-1,1,-1],"B":[1,1,-1,-1]})
    w = pd.Series([0.5,0.5],index=r.columns)
    output = performance.portfolio_risk(r,w,frequency="DAILY",estimator_source="test")
    assert output["period_volatility"] == pytest.approx(math.sqrt(2/3))
    assert sum(output["risk_contribution"].values()) == pytest.approx(math.sqrt(2/3))
    assert output["concentration_hhi_abs"] == 0.5
    assert output["component_correlation"]["B"]["A"] == pytest.approx(0.0,abs=1e-14)


def test_t18_freeze_hash_tamper(tmp_path):
    file = tmp_path / "candidate.txt"
    file.write_text("locked")
    fingerprint = sha256(file.read_bytes()).hexdigest()
    file.write_text("changed")
    result = run(tmp_path,{"mode":"FORMAL_TOOLS","policy_version":"1.0","files":[
        {"id":"candidate","path":"candidate.txt","sha256":fingerprint},
    ]},{"policy_version":"1.0"})
    assert result["dimensions"]["CORRECTNESS"] == "FAIL" and result["disposition"] == "REJECTED"


def test_hac_factor_regression_preserves_coefficients_and_dates():
    n = 30
    idx = pd.DatetimeIndex(day_keys(n))
    t = np.arange(n,dtype=float)
    x = pd.DataFrame({"factor_a": np.sin(t), "factor_b": np.cos(t*0.7)}, index=idx)
    result = pd.Series(0.3+0.2*x["factor_a"]-0.4*x["factor_b"]+np.sin(t*1.3)*0.035,index=idx)
    design = dict(frequency="DAILY",maxlags=3,overlap=1,alpha=0.05,
                  alternative="greater",null_effect=0.1,dependence_justified=True)
    check = base.hac_regression(result,x,**design)
    expected = np.linalg.lstsq(np.column_stack([np.ones(n),x]),result,rcond=None)[0]
    assert list(check["coefficients"].values()) == pytest.approx(expected,abs=1e-12)
    assert check["intercept_interval"][1] is None
    with pytest.raises(EvidenceError,match="indices differ"):
        base.hac_regression(result,x.iloc[::-1],**design)


def test_lo_sharpe_reference_uses_covariances():
    with pytest.raises(EvidenceError, match="nonpositive aggregate variance"):
        performance.lo_sharpe([0.01,0.04,0.04,0.01,0.02,0.03],periods=12,lags=2)
    x = [0.01,0.01,0.02,0.03,0.05,0.07]
    adjusted = performance.lo_sharpe(x,periods=12,lags=2)
    centered = np.asarray(x)-np.mean(x)
    gamma = [sum(centered[i]*centered[i-k] for i in range(k,len(x)))/len(x) for k in range(3)]
    assert adjusted == pytest.approx(12*np.mean(x)/math.sqrt(12*gamma[0]+22*gamma[1]+20*gamma[2]))


def test_robustness_joint_calendar_and_stress():
    days = pd.to_datetime(["2023-12-28","2023-12-29","2024-01-02","2024-01-03"])
    data = pd.DataFrame({"base":[0.01,0.01,0.01,0.01],"stress":[0.00,0.00,0.00,0.00]},index=days)
    regimes = pd.Series(["calm","calm","volatile","volatile"],index=days)
    result = temporal.robustness(data,"base",frequency="DAILY",
                                 scenario_registry={"base":"BASELINE","stress":"COST_STRESS"},regime_labels=regimes)
    assert result["full"]["cumulative_difference_from_baseline"]["stress"] == pytest.approx(-(1.01**4-1))
    assert result["annual"][2024]["n"] == result["regimes"]["volatile"]["n"] == 2


def test_formal_structure_and_numeric_jobs_do_not_self_approve(tmp_path):
    """Exercise formal input binding using synthetic stand-ins, without attaching any review."""
    import json
    from scripts.validate_research_contract import read_record

    inputs = []
    manifest = []

    def save(name, doc):
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(doc,ensure_ascii=False), encoding="utf-8")
        digest = sha256(path.read_bytes()).hexdigest()
        manifest.append(dict(id=name,path=path.name,sha256=digest))
        return digest

    snapshot = {}
    research = sorted((ROOT / "tasks/templates").glob("*.yaml")) + sorted((ROOT / "tests/fixtures/research").glob("*.yaml"))
    for template in research:
        entry = read_record(template)
        if entry["kind"] == "candidate":
            for index, item in enumerate(entry["file_manifest"]):
                synthetic = str(index).encode()
                location = tmp_path / f"locked-fixture-{index}"
                location.write_bytes(synthetic)
                item.update(path=location.name,sha256=sha256(synthetic).hexdigest())
        digest = save(entry["id"], entry)
        inputs.append(entry["id"])
        role = {"research_task":"task","candidate":"candidate","audit_submission":"submission"}.get(entry["kind"])
        if role:
            snapshot[f"{role}_id"] = entry["id"]
            snapshot[f"{role}_sha256"] = digest

    dates = day_keys(12)
    records = {"data":{"metadata":{"expected_dates":dates,"outcome_column":"return_net"},
                       "rows":[{"date":date,"return_net":float(i/1000)} for i,date in enumerate(dates)]}}
    data_sha = save("data", records)
    job_sha = save("jobs", {"jobs":[{"check_key":"akey-a4","method":"describe",
                                   "evidence_id":"data","evidence_sha256":data_sha,"min_observations":4,
                                   "parameters":{"frequency":"DAILY"}}]})
    plan = read_record(ROOT/"tests/fixtures/audit/plan.yaml")
    # Exercise formal structure only; both people and all research inputs are synthetic.
    plan.update(purpose="INDEPENDENT_AUDIT",snapshot=snapshot,tool_plan=f"sha256:{job_sha}")
    for check in plan["planned_checks"]:
        if check["check_key"] == "akey-a4":
            check["method"] = "describe"
    save("plan",plan)
    request = dict(mode="FORMAL_TOOLS",policy_version="1.0",files=manifest,jobs_id="jobs",
                   research_ids=inputs,plan_id="plan")
    settings = read_record(ROOT/"config/audit_tools.yaml")
    output = run(tmp_path,request,settings)
    assert output["execution_status"] == "COMPLETED", output["errors"]
    assert output["jobs"][0]["execution_status"] == "SUCCEEDED"
    assert output["disposition"] == "PENDING_EVIDENCE"
    assert set(output["dimensions"].values()) == {"INCONCLUSIVE"}
