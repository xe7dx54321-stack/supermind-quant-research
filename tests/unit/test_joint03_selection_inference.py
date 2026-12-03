"""Independent numerical and family-binding checks in the locked environment."""

from copy import deepcopy
from math import comb, log, sqrt
from statistics import NormalDist

import numpy as np
import pandas as pd
import pytest
from scipy import integrate, special, stats

from audit.adapters.evidence import EvidenceError
from audit.holm_family import check_recomputed, recompute_holm
from audit.statistics import base, resampling, selection
from control.admission import NUMERIC_ONLY, load_matrix
from control.canonical import ControlError, digest
from tests.fixtures.phase04.synthetic import candidate_data, SEED
from tests.unit.test_joint02_methodology import Review, fixture, registered_family
from tests.unit.test_phase05_control import ADMIN, Fixture


@pytest.mark.parametrize("count", [1, 1.01, 1.1, 1.2, 1.5, 2, 3, 10, 100])
def test_g01_g04_normal_maximum_matches_independent_density_integral(count):
    def density_weighted(x):
        return (
            x
            * count
            * np.exp(-x * x / 2)
            / sqrt(2 * np.pi)
            * special.ndtr(x) ** (count - 1)
        )

    expected = integrate.quad(density_weighted, -12, 12, epsabs=1e-11)[0]
    assert selection.expected_max_sharpe(1, count) == pytest.approx(expected, abs=2e-11)
    if count == 1:
        assert selection.expected_max_sharpe(1, count) == 0
    if 1 < count < 2:
        with pytest.raises(EvidenceError, match="historical"):
            selection.expected_max_sharpe(
                1, count, version=selection.LEGACY_APPROXIMATION
            )


def dsr(values, **settings):
    params = dict(
        selected="winner",
        family=list(values.columns),
        family_ref="experiment ledger",
        frequency="DAILY",
        minimum_sharpe=0.1,
        effective_trials=[1, 1.1, 2],
        dependence_basis="synthetic period inputs",
        trials_basis="correlated-candidate sensitivity",
        min_observations=10,
    )
    return selection.sharpe_selection(values, **(params | settings))


def test_g05_g06_family_retains_unestimable_candidates_and_corrects_zero_sharpe():
    frame, _ = candidate_data()
    values = dsr(frame)
    assert {
        "ONE_CENTERED_DRAW",
        "FRACTIONAL_CDF_EXTENSION",
        "INDEPENDENT_NORMAL_REFERENCE",
    } == {r["trial_interpretation"] for r in values["sensitivity"]}
    assert all(
        r["psr_at_max_of_economic_and_selection_floor"] <= values["psr_economic_floor"]
        for r in values["sensitivity"]
    )
    assert (
        selection.psr_from_moments(
            0, 240, 0, 3, selection.expected_max_sharpe(0.01, 1.1)
        )
        < 0.5
    )
    frame["null"] = 0.012
    frame.loc[frame.index[0], "loser"] = np.nan
    values = dsr(frame)
    assert set(values["unavailable_candidates"]) == {"null", "loser"}
    assert values["selection_status"] == "INCONCLUSIVE" and not values["sensitivity"]
    assert values["sharpe_each"]["null"] is None and "winner" in values["family"]
    with pytest.raises(EvidenceError, match="trials"):
        dsr(frame, effective_trials=[0.99, 2])
    with pytest.raises(EvidenceError, match="provenance"):
        dsr(frame, trials_basis=None)
    with pytest.raises(EvidenceError, match="experiment history"):
        dsr(frame, family_experiments={"winner": ["exp-only"]})


def test_h01_h04_psr_reference_and_explicit_input_conventions():
    sr, skew, kurtosis, n, floor = 0.18, -0.2, 4.4, 240, 0.12
    variance = 1 - skew * sr + (kurtosis - 1) * sr * sr / 4
    expected = NormalDist().cdf((sr - floor) * sqrt((n - 1) / variance))
    assert selection.psr_from_moments(sr, n, skew, kurtosis, floor) == pytest.approx(
        expected, abs=1e-13
    )
    with pytest.raises(EvidenceError, match="Pearson"):
        selection.psr_from_moments(sr, n, skew, 8, floor, kurtosis_convention="EXCESS")
    with pytest.raises(EvidenceError, match="variance"):
        selection.psr_from_moments(2, 240, 1, 2, 0)
    with pytest.raises(EvidenceError, match="per-period"):
        selection.psr_from_moments(
            sr, n, skew, kurtosis, floor, sharpe_basis="ANNUALIZED"
        )


def test_h06_h08_independent_six_partitions_ties_zero_and_full_history():
    blocks = [
        [0.07, 0.02, 0.01],
        [0.03, 0.06, 0.01],
        [0.02, 0.01, 0.07],
        [0.01, 0.03, 0.06],
    ]
    frame = pd.DataFrame(np.repeat(blocks, 2, axis=0), columns=["a", "b", "c"])
    options = dict(
        family=list(frame),
        family_ref="recorded",
        frequency="DAILY",
        slices=4,
        metric="mean_return",
        upstream_exposure="FULL_SAMPLE",
        max_partitions=6,
    )
    result = selection.cscv(frame, **options)
    actual = [(r["is_blocks"], r["winner"], r["logit"]) for r in result["partitions"]]
    pairs = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
    for pair, (tr, winner, logit) in zip(pairs, actual):
        is_scores = [sum(blocks[k][j] for k in pair) for j in range(3)]
        out_scores = [
            sum(blocks[k][j] for k in range(4) if k not in pair) for j in range(3)
        ]
        selected = max(range(3), key=lambda j: is_scores[j])
        rank = (
            1
            + sum(x < out_scores[selected] for x in out_scores)
            + (out_scores.count(out_scores[selected]) - 1) / 2
        )
        assert tr == list(pair) and winner == frame.columns[selected]
        assert logit == pytest.approx(log(rank / (4 - rank)))
    assert len(actual) == comb(4, 2) and not result["independent_final_validation"]
    tied = selection.cscv(frame.assign(b=frame.a, c=frame.a), **options)
    assert tied["pbo"] == 1 and all(
        row["is_ties"] == 3 and row["logit"] == 0 for row in tied["partitions"]
    )
    with pytest.raises(EvidenceError, match="combination budget"):
        selection.cscv(frame, **(options | {"max_partitions": 5}))
    with pytest.raises(EvidenceError, match="undefined slice Sharpe"):
        selection.cscv(
            frame.assign(c=0.01), **(options | {"metric": "sharpe_per_period"})
        )


def test_i04_i05_numeric_only_cannot_be_confirmatory_even_with_favorable_results():
    assert NUMERIC_ONLY == {"hac", "ic_hac", "bootstrap"}
    assert all(
        load_matrix()["methods"][k]["numeric_validation"] == "NUMERIC_ONLY"
        for k in NUMERIC_ONLY
    )
    for method in NUMERIC_ONLY:
        review = Review()
        review.receipt["method"]["method_id"] = method
        review.resign_synthetic_fixture()
        assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


def spa_inputs(returns, **parameters):
    return dict(
        family=list(returns),
        family_ref="complete search",
        frequency="DAILY",
        loss_rule="negative_net_return",
        block_size=8,
        reps=399,
        seed=SEED,
        method="stationary",
        fwer=0.05,
        spa_primary="consistent",
        min_blocks=4,
        stationarity_justified=True,
        **parameters,
    )


def claim(delta, **extra):
    return (
        dict(
            claim_type="SUPERIORITY",
            estimand="MEAN_PERIOD_NET_EXCESS",
            unit="period_return",
            frequency="DAILY",
            benchmark_id="benchmark",
            lower=delta,
        )
        | extra
    )


def test_j01_j05_arch_economic_boundary_complete_family_and_losses():
    returns, bench = candidate_data(duplicate=True)
    raw = resampling.family_comparison(returns, bench, **spa_inputs(returns))
    high = resampling.family_comparison(
        returns, bench, **spa_inputs(returns, economic_claim=claim(0.004))
    )
    strong = resampling.family_comparison(
        returns, bench, **spa_inputs(returns, economic_claim=claim(0.002))
    )
    reverse = resampling.family_comparison(
        returns, bench, **(spa_inputs(returns) | {"loss_rule": "supplied_loss"})
    )
    assert raw["family_rejects_null"] and not high["family_rejects_null"]
    assert not high["stepm_superior_models"]
    assert strong["family_rejects_null"] and {"winner", "winner-copy"} <= set(
        strong["stepm_superior_models"]
    )
    assert (
        "loser" in reverse["stepm_superior_models"]
        and "winner" not in reverse["stepm_superior_models"]
    )
    assert high["family"] == list(returns) and high["perfect_duplicate_columns"] == [
        ["winner-copy", "winner"]
    ]
    assert (
        set(high["p_values"]) == {"consistent", "lower", "upper"}
        and high["primary_p_value"] == "consistent"
    )
    assert high["mean_loss_improvement"]["winner"] == pytest.approx(
        (returns.winner - bench).mean() - 0.004
    )
    assert strong["confirmation_status"] == "NOT_APPROVED"
    with pytest.raises(EvidenceError, match="economic claim"):
        resampling.family_comparison(
            returns,
            bench,
            **spa_inputs(returns, economic_claim=claim(0.1, unit="annual_geometric")),
        )
    with pytest.raises(EvidenceError, match="same recorded dates"):
        resampling.family_comparison(returns, bench.iloc[::-1], **spa_inputs(returns))


def holm_case(p_value=0.02):
    review = Review()
    review.add_endpoint(same_candidate=False)
    review.receipt["measurements"]["pass_p"]["raw"] = p_value
    review.resign_synthetic_fixture()
    claims = {c["claim_id"]: c for c in review.claims}
    rows = deepcopy(
        review.witness["holm_adjudications"]["pass"]["result"]["raw_members"]
    )
    rows[1]["raw_p"] = 0.03
    result = recompute_holm(review.family, claims, "pass", rows)
    return review, claims, rows, result


def test_j06_j10_complete_holm_blocks_nominal_success_and_conflicting_receipts():
    review, claims, rows, result = holm_case()
    assert result["results"] == {
        "claim-main": {"adjusted": 0.04, "reject": False},
        "claim-alternative": {"adjusted": 0.04, "reject": False},
    }
    assert not result["rejected"] and result["alpha"] == 0.025
    sealed = {"result": result, "trusted_sha256": digest(result)}
    review.witness["holm_adjudications"]["pass"] = sealed
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"
    conflicting = deepcopy(review.receipt)
    conflicting["measurements"]["pass_p"]["adjusted"] = 0.02
    with pytest.raises(ControlError, match="conflicts"):
        check_recomputed(review.family, claims, conflicting, "pass", sealed)
    for invalid in [
        rows[:1],
        [dict(rows[0], raw_p=None), rows[1]],
        [dict(rows[0], marginal_verified=False), rows[1]],
    ]:
        with pytest.raises(ControlError):
            recompute_holm(review.family, claims, "pass", invalid)
    assert review.evaluate(namespace="production")["disposition"] == "PENDING_EVIDENCE"


def test_j08_broker_has_one_directional_holm_result_per_family(tmp_path):
    env = Fixture(tmp_path / "j03")
    env.freeze()
    env.call(ADMIN, "register_confirmation_campaign", campaign=fixture("campaign"))
    family = registered_family(env)
    review, claims, rows, _ = holm_case()
    family.update(
        multiplicity_method="HOLM",
        confirmation_family_id=review.family["confirmation_family_id"],
        alpha_allocation=review.family["alpha_allocation"],
    )
    member = family["family_members"][0]
    members = deepcopy(review.family["family_members"])
    members[0]["candidate"] = member["candidate"]
    members[1]["candidate"] = member["candidate"]
    family["family_members"] = members
    env.call(ADMIN, "reserve_confirmation_family", family=family)
    kwargs = dict(
        family_id=family["confirmation_family_id"],
        claims=list(claims.values()),
        direction="pass",
        raw_members=rows,
    )
    first = env.call(ADMIN, "register_confirmation_holm", **kwargs)
    assert env.call(ADMIN, "register_confirmation_holm", **kwargs) == first
    with pytest.raises(ControlError, match="different authoritative"):
        env.call(
            ADMIN,
            "register_confirmation_holm",
            **(kwargs | {"raw_members": [dict(rows[0], raw_p=0.01), rows[1]]}),
        )


def test_independent_bartlett_full_covariance_nonzero_null_and_one_sided_bound():
    gen = np.random.default_rng(7451)
    n, lag = 60, 3
    x = np.column_stack([np.ones(n), gen.normal(size=(n, 2))])
    y = x @ np.array([0.1, 0.2, -0.4]) + gen.normal(0, 0.2, n)
    fit = np.linalg.lstsq(x, y, rcond=None)[0]
    u = (y - x @ fit)[:, None] * x
    sandwich = u.T @ u
    for j in range(1, lag + 1):
        cross = u[j:].T @ u[:-j]
        sandwich += (1 - j / (lag + 1)) * (cross + cross.T)
    bread = np.linalg.inv(x.T @ x)
    cov = bread @ sandwich @ bread * n / (n - x.shape[1])
    result = base.hac_regression(
        y,
        x[:, 1:],
        frequency="DAILY",
        maxlags=lag,
        overlap=2,
        alpha=0.05,
        alternative="greater",
        null_effect=0.02,
        dependence_justified=True,
    )
    assert np.array(
        [list(row.values()) for row in result["covariance"].values()]
    ) == pytest.approx(cov)
    se = sqrt(cov[0, 0])
    assert result["p_value"] == pytest.approx(
        1 - NormalDist().cdf((fit[0] - 0.02) / se)
    )
    assert result["intercept_interval"] == pytest.approx(
        [fit[0] - NormalDist().inv_cdf(0.95) * se, None]
    )


@pytest.mark.parametrize("direction,effect", [("greater", 0.5), ("less", -0.5)])
def test_independent_iid_power_against_noncentral_t_integer_enumeration(
    direction, effect
):
    n = next(
        n
        for n in range(3, 100)
        if stats.nct.sf(stats.t.isf(0.05, n - 1), n - 1, 0.5 * sqrt(n)) >= 0.8
    )
    result = base.prospective_power(
        minimum_effect=0,
        design_effect=effect,
        planning_sd=1,
        assumption="IID",
        alpha=0.05,
        target_power=0.8,
        frequency="DAILY",
        alternative=direction,
        planning_source="locked",
    )
    assert result["n_required"] == n


def test_independent_holm_with_tied_raw_values():
    rows = [
        dict(id=str(n), hypothesis=f"H{n}", direction="less", p_value=p)
        for n, p in enumerate([0.02, 0.01, 0.01, 0.05])
    ]
    result = base.holm(rows, family_id="family", alpha=0.05, frequency="DAILY")
    assert [r["p_adjusted"] for r in result["results"]] == pytest.approx(
        [0.04, 0.04, 0.04, 0.05]
    )


def test_v11_spa_bridge_binds_exact_claim_and_refuses_nonlinear_estimand():
    review = Review()
    claim_record = dict(
        review.claims[0],
        estimand="MEAN_PERIOD_NET_EXCESS",
        benchmark="benchmark",
        effect_boundary={"lower": 0.002, "upper": None},
    )
    data, benchmark = candidate_data()
    result = resampling.family_comparison(
        data,
        benchmark,
        **spa_inputs(data, economic_claim=claim_record, benchmark_id="benchmark"),
    )
    assert result["economic_claim"]["claim_sha256"] == digest(claim_record)
    assert result["economic_shift"] == 0.002 and result["family_rejects_null"]
    with pytest.raises(EvidenceError, match="V1.1 SPA estimand"):
        resampling.family_comparison(
            data,
            benchmark,
            **spa_inputs(data, economic_claim=dict(claim_record, estimand="CAGR_DIFF")),
        )
