"""Point-in-time label and calendar contracts tested with the locked Alphalens."""

from copy import deepcopy

import numpy as np
import pandas as pd
import pytest

from audit.adapters.evidence import EvidenceError
from audit.statistics import factors, temporal
from control.canonical import digest
from tests.fixtures.phase04.synthetic import factor_panel


def label_data():
    panel = factor_panel()
    sessions = [
        {"open": f"{d}T09:30:00+08:00", "close": f"{d}T15:00:00+08:00"}
        for d in ("2023-01-03", "2023-01-04", "2023-01-05", "2023-12-29")
    ]
    prices = []
    for row in panel.itertuples(index=False):
        prices.extend(
            [
                {
                    "security_id": row.security_id,
                    "timestamp": row.forward_return_start,
                    "price": 100,
                },
                {
                    "security_id": row.security_id,
                    "timestamp": row.forward_return_end,
                    "price": 100 * (1 + row.forward_return),
                },
            ]
        )
    contract = dict(
        basis="OPEN_TO_CLOSE",
        sessions=sessions,
        calendar_sha256=digest(sessions),
        prices=prices,
        prices_sha256=digest(prices),
        calendar_version="synthetic-closed-v1",
        price_basis="synthetic split-adjusted",
        price_source_ref="synthetic://quotes",
        label_source_ref="synthetic://labels",
    )
    return panel, contract


def evaluate(panel, label_contract=None):
    return factors.evaluate_factor(
        panel,
        holding_period=1,
        quantiles=2,
        frequency="DAILY",
        neutralization="none",
        dictionary_ref="synthetic",
        label_basis="declared diagnostic",
        label_contract=label_contract,
    )


def test_k01_k09_exact_factor_sessions_prices_and_alphalens_reference():
    panel, contract = label_data()
    result = evaluate(panel, contract)
    assert result["label_verification"]["status"] == "RECOMPUTED_WITH_DECLARED_PRICES"
    assert not result["label_verification"]["formal_factor_evidence"]
    assert list(result["rank_ic"].values()) == pytest.approx([1, 1])
    assert result["group_returns"][0]["mean_forward_return"] == pytest.approx(0.015)
    assert result["parameters"]["filter_zscore"] is None
    exchange = pd.to_datetime(
        ["2023-01-06", "2023-01-09", "2023-01-10", "2023-01-11"], utc=True
    )
    prices = pd.DataFrame({"x": [100, 103, 102, 101]}, index=exchange)
    labels = factors.forward_prices(
        prices, exchange[:2], exchange[1:3], calendar=exchange, periods=1
    )
    assert labels.iloc[:, 0].tolist() == pytest.approx([0.03, 102 / 103 - 1])


def test_k02_k05_inconsistent_factor_horizon_prices_and_label_provenance():
    panel, contract = label_data()
    long = panel.assign(forward_return_end="2023-12-29T15:00:00+08:00")
    with pytest.raises(EvidenceError, match="holding periods"):
        evaluate(long, contract)
    assert (
        evaluate(long)["label_verification"]["status"] == "EXTERNAL_LABELS_UNVERIFIED"
    )
    with pytest.raises(EvidenceError, match="holding periods"):
        evaluate(panel, dict(contract, basis="OPEN_TO_OPEN"))
    with pytest.raises(EvidenceError, match="violates timing"):
        evaluate(panel.assign(execution_at=panel["available_at"]), contract)
    changed = panel.copy()
    changed.loc[0, "forward_return"] += 0.005
    with pytest.raises(EvidenceError, match="independent prices"):
        evaluate(changed, contract)


def test_k06_k08_missing_and_future_extremes_keep_groups_without_filling():
    panel, contract = label_data()
    baseline = evaluate(panel, contract)
    extreme = panel.copy()
    extreme.loc[0, "forward_return"] = 1e5
    assert evaluate(extreme)["membership"] == baseline["membership"]
    missing = panel.copy()
    missing.loc[0, ["forward_return", "missing_reason"]] = [np.nan, "HALTED"]
    missing.loc[6, ["forward_return", "missing_reason"]] = [
        np.nan,
        "DELISTED_WITHOUT_PRICE",
    ]
    self_contained = deepcopy(contract)
    self_contained["prices"] = [
        r
        for r in contract["prices"]
        if not (
            r["security_id"] == panel.iloc[0]["security_id"]
            and r["timestamp"] == panel.iloc[0]["forward_return_end"]
        )
    ]
    self_contained["prices_sha256"] = digest(self_contained["prices"])
    result = evaluate(missing, self_contained)
    assert result["membership"] == baseline["membership"]
    assert result["coverage"]["missing_group_returns"] == 2
    assert result["coverage"]["reasons"] == {"HALTED": 1, "DELISTED_WITHOUT_PRICE": 1}
    with pytest.raises(EvidenceError, match="lacks an endpoint"):
        evaluate(panel, self_contained)
    missing = panel.assign(forward_return=np.nan, missing_reason="NO_OBSERVED_PRICE")
    assert evaluate(missing, contract)["coverage"]["grouped_rows"] == len(panel)
    exchange = pd.to_datetime(
        ["2023-01-06", "2023-01-09", "2023-01-10", "2023-01-11"], utc=True
    )
    prices = pd.DataFrame({"x": [100, np.nan, 101, 103]}, index=exchange)
    with pytest.raises(EvidenceError, match="do not forward-fill"):
        factors.forward_prices(
            prices, exchange[:2], exchange[1:3], calendar=exchange, periods=1
        )


def sample_forecasts():
    identity = dict(
        security_id="asset", metric_id="net-profit", currency="CNY", unit="unit-CNY"
    )
    old = dict(
        identity,
        slot="FY2",
        snapshot_date="2022-12-30",
        available_at="2023-01-01T08:00:00+08:00",
        value=100,
    )
    new = dict(
        identity,
        slot="FY1",
        snapshot_date="2023-01-03",
        available_at="2023-01-03T08:00:00+08:00",
        value=120,
    )
    mapping = dict(
        basis="SNAPSHOT_DATE",
        offsets={"FY1": 0, "FY2": 1},
        version="synthetic-dictionary-1",
        dictionary_ref="synthetic://snapshot-rule",
    )
    inputs = dict(
        min_abs_baseline=1,
        max_age_days=30,
        policy_ref="synthetic",
        fiscal_mapping=mapping,
        decision_at="2023-01-03T09:30:00+08:00",
    )
    return old, new, inputs


def test_l01_l04_l08_cross_year_publication_does_not_define_target_year():
    old, new, inputs = sample_forecasts()
    result = factors.earnings_revision(old, new, **inputs)
    assert result["value"] == 0.2 and result["target_fiscal_year"] == 2023
    assert (
        result["target_year_provenance"]["old"]["version"] == "synthetic-dictionary-1"
    )
    assert (
        factors.earnings_revision(old, new, **(inputs | {"fiscal_mapping": None}))[
            "missing_reason"
        ]
        == "UNKNOWN_TARGET_FISCAL_YEAR"
    )
    assert (
        factors.earnings_revision(
            dict(
                old,
                target_fiscal_year=2024,
                target_year_ref="provider",
                target_year_version="synthetic-v1",
            ),
            new,
            **inputs,
        )["missing_reason"]
        == "DIFFERENT_FISCAL_YEAR"
    )
    assert (
        factors.earnings_revision(
            dict(
                old,
                target_fiscal_year=2023,
                target_year_ref="provider",
                target_year_version="synthetic-v1",
            ),
            new,
            **inputs,
        )["target_year_provenance"]["old"]["basis"]
        == "EXPLICIT_PROVIDER_FIELD"
    )


@pytest.mark.parametrize(
    "first,last,reason",
    [
        (0.0001, 2, "NEAR_ZERO_BASELINE"),
        (-10, 30, "NON_POSITIVE_FORECAST"),
        (10, -30, "NON_POSITIVE_FORECAST"),
        (-10, -8, "NON_POSITIVE_FORECAST"),
        (None, 30, "MISSING_FORECAST"),
    ],
)
def test_l05_l07_negative_and_missing_forecasts_have_explicit_policy(
    first, last, reason
):
    old, new, inputs = sample_forecasts()
    result = factors.earnings_revision(
        dict(old, value=first), dict(new, value=last), **inputs
    )
    assert result["missing_reason"] == reason
    assert (
        factors.earnings_revision(old, new, **(inputs | {"max_age_days": 1}))[
            "missing_reason"
        ]
        == "STALE_FORECAST"
    )


def test_l06_forecast_cannot_be_seen_before_publication():
    old, new, inputs = sample_forecasts()
    assert (
        factors.earnings_revision(
            old, new, **(inputs | {"decision_at": "2023-01-02T09:00:00+08:00"})
        )["missing_reason"]
        == "FORECAST_NOT_YET_AVAILABLE"
    )
    result = factors.earnings_revision(
        dict(old, value=-10),
        dict(new, value=20),
        **inputs,
        sign_rule="SIGNED_CHANGE_OVER_ABS_BASE",
    )
    assert result["value"] == 3


def temporal_fixture():
    cal = pd.bdate_range("2023-01-02", periods=12).strftime("%Y-%m-%d").tolist()
    fold = temporal.walk_forward(cal, train=4, select=2, test=2, step=2)[0]

    def stamp(day, hour):
        return f"{day}T{hour:02}:00:00+08:00"

    milestones = {
        key: stamp(cal[day], hour)
        for key, day, hour in [
            ("train_completed_at", 3, 17),
            ("selection_completed_at", 5, 17),
            ("frozen_at", 5, 18),
            ("test_started_at", 6, 9),
        ]
    }

    def event(role, day):
        return dict(
            id=f"{role}-{day}",
            decision_at=stamp(day, 9),
            available_at=stamp(day, 8),
            label_start=stamp(day, 9),
            label_end=stamp(day, 15),
            label_available_at=stamp(day, 16),
        )

    events = {
        "train": [event("fit", d) for d in fold["train"]],
        "selection": [event("select", d) for d in fold["selection"]],
        "test": [event("test", d) for d in fold["test"]],
    }
    return fold, dict(
        calendar=cal,
        events=events,
        milestones=milestones,
        min_kept=dict(train=3, selection=2, test=1),
        overlap_action="REJECT",
    )


def test_m01_m02_m03_m08_dates_do_not_prove_label_maturity():
    fold, inputs = temporal_fixture()
    assert temporal.validate_walk_forward(fold, **inputs)["causal"]
    first = inputs["events"]["train"][-1]
    first["label_end"] = f"{fold['selection'][0]}T09:00:00+08:00"
    first["label_available_at"] = first["label_end"]
    with pytest.raises(EvidenceError, match="train label"):
        temporal.validate_walk_forward(fold, **inputs)
    result = temporal.validate_walk_forward(
        fold, **(inputs | {"overlap_action": "PURGE"})
    )
    assert result["causal"] and result["removed"][0]["id"] == first["id"]
    last = inputs["events"]["selection"][-1]
    last["label_end"] = f"{fold['test'][0]}T09:00:00+08:00"
    last["label_available_at"] = last["label_end"]
    with pytest.raises(EvidenceError, match="selection label"):
        temporal.validate_walk_forward(
            fold,
            **(
                inputs
                | {
                    "events": dict(
                        inputs["events"], train=inputs["events"]["train"][:-1]
                    )
                }
            ),
        )
    assert (
        temporal.validate_walk_forward(fold, **(inputs | {"overlap_action": "PURGE"}))[
            "reason"
        ]
        == "INSUFFICIENT_AFTER_PURGE"
    )


def test_m04_m05_m06_m07_freeze_data_availability_embargo_and_cpcv():
    fold, inputs = temporal_fixture()
    assert (
        temporal.validate_walk_forward(fold, **inputs, scheme="CPCV")["causal"] is False
    )
    bad = dict(inputs["milestones"], frozen_at=inputs["milestones"]["test_started_at"])
    with pytest.raises(EvidenceError, match="freeze"):
        temporal.validate_walk_forward(fold, **(inputs | {"milestones": bad}))
    row = inputs["events"]["train"][0]
    row["available_at"] = row["label_available_at"]
    with pytest.raises(EvidenceError, match="availability"):
        temporal.validate_walk_forward(fold, **inputs)
    c = inputs["calendar"]
    result = temporal.purge_and_embargo(
        [
            {"id": "touch", "start": c[0], "end": c[3]},
            {"id": "first-after", "start": c[5], "end": c[6]},
            {"id": "later", "start": c[6], "end": c[7]},
        ],
        [{"id": "test", "start": c[3], "end": c[4]}],
        calendar=c,
        embargo_sessions=1,
    )
    assert result["kept"] == ["later"] and not result["chronological_train_only"]
    assert [row["reason"] for row in result["removed"]] == [
        "PURGED_LABEL_OVERLAP",
        "EMBARGOED_EVENT_START",
    ]


def test_independent_walk_forward_window_dates_match_calendar_indices():
    days = pd.bdate_range("2023-01-02", periods=12).strftime("%Y-%m-%d").tolist()
    folds = temporal.walk_forward(days, train=4, select=2, test=2, step=2)
    assert len(folds) == 3
    for fold, start in zip(folds, (0, 2, 4)):
        assert fold["train"] == days[start : start + 4]
        assert fold["selection"] == days[start + 4 : start + 6]
        assert fold["test"] == days[start + 6 : start + 8]
