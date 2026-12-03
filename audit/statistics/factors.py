"""Alphalens adapter for point-in-time, pre-labelled factor evidence."""

import math

import alphalens
import numpy as np
import pandas as pd
from scipy.stats import pearsonr, spearmanr

from audit.adapters.evidence import EvidenceError


def earnings_revision(old, new, *, min_abs_baseline, policy_ref):
    """Compare firm/year, even when the same fiscal year changed from FY2 to FY1."""
    if not policy_ref or not np.isfinite(min_abs_baseline) or min_abs_baseline <= 0:
        raise EvidenceError("a positive pre-registered denominator guard is required")

    def target(row):
        if row["slot"] not in {"FY1", "FY2"}:
            raise EvidenceError("unrecognized official expectation slot")
        timestamp = pd.Timestamp(row["available_at"])
        if timestamp.tzinfo is None or pd.isna(timestamp):
            raise EvidenceError("forecast publication must have an explicit time zone")
        fiscal_year = timestamp.tz_convert("Asia/Shanghai").year + int(row["slot"] == "FY2")
        if row.get("target_fiscal_year", fiscal_year) != fiscal_year:
            raise EvidenceError("target fiscal year does not match the registered dictionary mapping")
        return timestamp, fiscal_year

    prev_time, old_year = target(old)
    next_time, new_year = target(new)
    if old["security_id"] != new["security_id"] or prev_time >= next_time or old["unit"] != new["unit"]:
        raise EvidenceError("earnings revision requires one security, unit and chronological snapshots")
    if old_year != new_year:
        return {"value": None, "target_fiscal_year": None, "missing_reason": "DIFFERENT_FISCAL_YEAR"}
    first, last = old["value"], new["value"]
    if first is None or last is None or not np.isfinite([first, last]).all():
        return {"value": None, "target_fiscal_year": old_year, "missing_reason": "MISSING_FORECAST"}
    if abs(first) < min_abs_baseline:
        return {"value": None, "target_fiscal_year": old_year, "missing_reason": "NEAR_ZERO_BASELINE"}
    return {"value": (last - first) / abs(first), "target_fiscal_year": old_year, "missing_reason": None}


def parse_time(values, name):
    timestamps = [pd.Timestamp(value) for value in values]
    if any(pd.isna(value) or value.tzinfo is None for value in timestamps):
        raise EvidenceError(f"{name}: time zone or timestamp missing")
    return pd.DatetimeIndex(pd.to_datetime(timestamps, utc=True))


def forward_prices(prices, starts, ends, *, calendar, periods):
    """Exact-date independent Alphalens label reference, without ffill on missing quotes."""
    if type(periods) is not int or periods < 1 or len(starts) != len(ends):
        raise EvidenceError("invalid fixed label horizon")
    if not prices.index.equals(calendar) or not calendar.is_monotonic_increasing or not calendar.is_unique:
        raise EvidenceError("price calendar differs from the verified execution calendar")
    if prices.isna().any().any() or (prices <= 0).any().any() or not np.isfinite(prices.to_numpy()).all():
        raise EvidenceError("Alphalens price reference requires complete positive prices; do not forward-fill")
    left, right = calendar.get_indexer(starts), calendar.get_indexer(ends)
    if (left < 0).any() or (right < 0).any() or not np.all(right - left == periods):
        raise EvidenceError("inconsistent label endpoints or holding periods")
    index = pd.MultiIndex.from_product([pd.DatetimeIndex(starts).unique(), prices.columns], names=["date", "asset"])
    factor = pd.Series(1.0, index=index)
    reference = alphalens.utils.compute_forward_returns(
        factor, prices, periods=(periods,), filter_zscore=None, cumulative_returns=True,
    )
    return reference


TIME_COLUMNS = ("observation_at", "available_at", "execution_at", "forward_return_start", "forward_return_end")
NEEDED = set(TIME_COLUMNS) | {
    "security_id", "factor_id", "factor_value", "forward_return", "industry", "eligibility", "missing_reason"
}


def _frame_as_records(frame):
    return frame.astype(object).where(frame.notna(), None).reset_index().to_dict(orient="records")


def _num(value):
    return float(value) if np.isfinite(value) else None


def _ic_by_group(frame):
    if len(frame) < 3 or frame["factor"].nunique() < 2 or frame["label"].nunique() < 2:
        return None
    return float(pearsonr(frame["factor"], frame["label"]).statistic)


def evaluate_factor(table, *, holding_period, quantiles, frequency, neutralization,
                    dictionary_ref, label_basis, redundancy_columns=()):
    if not NEEDED <= set(table) or table.empty or not dictionary_ref or not label_basis:
        raise EvidenceError("factor evidence, dictionary and exact label definition are required")
    if type(holding_period) is not int or holding_period < 1 or type(quantiles) is not int or quantiles < 2:
        raise EvidenceError("register holding period and at least two groups")
    if neutralization not in {"none", "industry_demean"} or table["factor_id"].nunique(dropna=False) != 1:
        raise EvidenceError("one factor and a known point-in-time neutralization method are required")
    panel = table.copy()
    for name in TIME_COLUMNS:
        panel[name] = parse_time(panel[name], name)
    observed, available, execution, first, end = [panel[col] for col in TIME_COLUMNS]
    if ((observed > execution) | (available > observed) | (execution != first) | (first >= end)).any():
        raise EvidenceError("observation, availability, execution or the forward-return label violates timing")
    if panel.duplicated(["observation_at", "security_id"]).any():
        raise EvidenceError("duplicate date/security factor records")
    if not panel["eligibility"].map(lambda flag: isinstance(flag, (bool, np.bool_))).all():
        raise EvidenceError("trade eligibility must be established independently of outcomes")
    for name in ("factor_value", "forward_return"):
        panel[name] = pd.to_numeric(panel[name], errors="raise")
        panel.loc[~np.isfinite(panel[name].astype(float)), name] = np.nan
    missing = panel["factor_value"].isna() | panel["forward_return"].isna() | ~panel["eligibility"]
    if panel.loc[missing, "missing_reason"].fillna("").str.strip().eq("").any():
        raise EvidenceError("missing/ineligible factor records require reasons")
    eligible = panel.loc[panel["eligibility"] & panel["factor_value"].notna()].copy()
    if eligible.empty:
        raise EvidenceError("no point-in-time eligible factor observations")
    if eligible["industry"].isna().any() or eligible["industry"].eq("").any():
        raise EvidenceError("industry groups require point-in-time classification")
    eligible["factor"] = eligible["factor_value"]
    if neutralization == "industry_demean":
        eligible["factor"] -= eligible.groupby(["observation_at", "industry"])["factor"].transform("mean")
    # Fit exposure and bins on x only. Missing y affects evaluation coverage, not group membership.
    group = eligible.groupby("observation_at")["factor"]
    eligible["factor_quantile"] = np.ceil(quantiles * group.rank(method="average") / group.transform("size")).astype(int)
    valid = eligible.loc[eligible["forward_return"].notna()].copy()
    if valid.empty:
        raise EvidenceError("no tradable forward returns for factor evaluation")
    valid["label"] = valid["forward_return"]
    panel_for_alf = valid.rename(columns={"observation_at": "date", "security_id": "asset", "industry": "group"})
    panel_for_alf = panel_for_alf.set_index(["date", "asset"]).sort_index()
    col = f"{holding_period}D"
    panel_for_alf[col] = panel_for_alf["label"]
    # Exact price/time checks are upstream; these Alphalens functions do not filter y outliers.
    usable_dates = [day for day, data in panel_for_alf.groupby(level="date") if _ic_by_group(data) is not None]
    ic_input = panel_for_alf.loc[panel_for_alf.index.get_level_values("date").isin(usable_dates)]
    rank_ic = alphalens.performance.factor_information_coefficient(ic_input)[col] if not ic_input.empty else pd.Series(dtype=float)
    group_keys = ["factor_quantile", "date"]
    quantile_returns, _ = alphalens.performance.mean_return_by_quantile(
        panel_for_alf, by_date=True, demeaned=False, group_adjust=False,
    )
    quantile_returns = quantile_returns[col].rename("mean_forward_return").reorder_levels(group_keys).sort_index()
    industry_returns, _ = alphalens.performance.mean_return_by_quantile(
        panel_for_alf, by_date=True, by_group=True, demeaned=False, group_adjust=False,
    )
    by_date = quantile_returns.unstack("factor_quantile")
    baseline = panel_for_alf.groupby(level="date")[col].mean()
    top = by_date.get(quantiles, pd.Series(index=baseline.index, dtype=float))
    bottom = by_date.get(1, pd.Series(index=baseline.index, dtype=float))
    spreads = pd.DataFrame({"long_gross": top, "long_short_gross": top - bottom,
                            "equal_weight_label_benchmark": baseline,
                            "long_minus_equal_weight_label_benchmark": top - baseline})
    descriptive_means = quantile_returns.groupby(level="factor_quantile").mean()
    monotonicity = None
    if len(descriptive_means) >= 2 and descriptive_means.nunique() >= 2:
        monotonicity = float(spearmanr(descriptive_means.index, descriptive_means.values).statistic)
    ic_std = rank_ic.std(ddof=1)
    turnovers = []
    last = None
    for day, values in eligible.groupby("observation_at"):
        current = set(values.loc[values["factor_quantile"] == quantiles, "security_id"])
        if last and current:
            turnovers.append({"observation_at": day, "top_membership_replacement": 1 - len(last & current) / len(current)})
        last = current
    dated_pearson = {day: _ic_by_group(values) for day, values in valid.groupby("observation_at")}
    pearson_values = pd.Series([value for value in dated_pearson.values() if value is not None], dtype=float)
    pearson_std = pearson_values.std(ddof=1)
    industry_ic = [
        {"observation_at": day, "industry": name, "pearson_ic": _ic_by_group(values), "n": len(values)}
        for (day, name), values in valid.groupby(["observation_at", "industry"])
    ]
    redundancy = {}
    for feature in redundancy_columns:
        if feature not in eligible:
            raise EvidenceError("registered redundant comparison factor missing")
        # Correlate matched ranks within observation periods before averaging.
        dated = eligible[["observation_at", "factor", feature]].copy()
        values = []
        for _, rows in dated.groupby("observation_at"):
            rows = rows.loc[np.isfinite(rows[feature]) & np.isfinite(rows["factor"])]
            if len(rows) >= 3 and rows["factor"].nunique() > 1 and rows[feature].nunique() > 1:
                values.append(float(spearmanr(rows["factor"], rows[feature]).statistic))
        redundancy[feature] = {"mean_rank_correlation": float(np.mean(values)) if values else None, "n_periods": len(values)}
    return {
        "method": "Alphalens Rank IC/quantile returns + SciPy Pearson", "source": "LOCAL_ALPHALENS",
        "applicability": "DESCRIPTIVE", "frequency": frequency, "n": len(rank_ic), "holding_period": holding_period,
        "dependence": "one IC per observation time; overlapping labels require HAC or block inference",
        "parameters": {"quantiles": quantiles, "ties": "ceil(Q * cross-sectional average rank / N), preserving ties",
                       "neutralization": neutralization, "filter_zscore": None, "label_basis": label_basis,
                       "dictionary_ref": dictionary_ref},
        "coverage": {"universe_rows": len(panel), "eligible_factor_rows": len(eligible), "evaluation_rows": len(valid),
                     "factor_fraction": len(eligible) / len(panel), "evaluation_fraction": len(valid) / len(panel),
                     "reasons": panel.loc[missing, "missing_reason"].value_counts().to_dict()},
        "membership": eligible[["observation_at", "security_id", "factor_quantile"]].to_dict(orient="records"),
        "pearson_ic": dated_pearson, "rank_ic": rank_ic.to_dict(),
        "rank_icir_per_period": float(rank_ic.mean() / ic_std) if np.isfinite(ic_std) and ic_std > 0 else None,
        "pearson_icir_per_period": float(pearson_values.mean() / pearson_std) if np.isfinite(pearson_std) and pearson_std > 0 else None,
        "industry_group_returns": _frame_as_records(industry_returns[col].rename("mean_forward_return").to_frame()),
        "group_returns": _frame_as_records(quantile_returns.to_frame()), "long_short_benchmark": _frame_as_records(spreads),
        "group_monotonicity_spearman": monotonicity, "industry_ic": industry_ic,
        "redundancy": redundancy, "turnover_proxy": turnovers,
    }
