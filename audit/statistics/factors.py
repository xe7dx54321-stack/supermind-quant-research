"""Alphalens adapter for point-in-time, pre-labelled factor evidence."""

from datetime import date
from numbers import Real
from control.canonical import digest

import alphalens
import numpy as np
import pandas as pd
from scipy.stats import pearsonr, spearmanr

from audit.adapters.evidence import EvidenceError


def earnings_revision(old, new, *, min_abs_baseline, policy_ref, decision_at=None,
                      fiscal_mapping=None, max_age_days=None, sign_rule="POSITIVE_ONLY"):
    """Separate provider target year, snapshot date, and decision-time availability."""
    if not policy_ref or not np.isfinite(min_abs_baseline) or min_abs_baseline <= 0:
        raise EvidenceError("a positive pre-registered denominator guard is required")
    if sign_rule not in {"POSITIVE_ONLY", "SIGNED_CHANGE_OVER_ABS_BASE"}:
        raise EvidenceError("unknown preregistered forecast sign rule")
    if max_age_days is not None and (type(max_age_days) is not int or max_age_days < 0):
        raise EvidenceError("forecast max age must be a nonnegative day count")
    for key in ("security_id", "metric_id", "currency", "unit"):
        if not old.get(key) or old[key] != new.get(key):
            raise EvidenceError("forecasts require the same security, indicator, currency and unit")
    previous, following = parse_time([old["available_at"], new["available_at"]], "forecast availability")
    chronology = [date.fromisoformat(row["snapshot_date"]) if row.get("snapshot_date") else None for row in (old,new)]
    if previous >= following or all(chronology) and chronology[0] >= chronology[1]:
        raise EvidenceError("forecast snapshots and publication must be chronological")
    for row, day, published in zip((old,new), chronology, (previous,following)):
        if day and day > published.tz_convert("Asia/Shanghai").date():
            raise EvidenceError("forecast availability precedes its snapshot")
        captured = row.get("captured_at")
        if captured is not None and parse_time([captured], "capture time")[0] < published:
            raise EvidenceError("forecast capture precedes publication")
    mapping_ref = None
    if fiscal_mapping is not None:
        if (fiscal_mapping.get("basis") != "SNAPSHOT_DATE" or not fiscal_mapping.get("dictionary_ref")
                or not fiscal_mapping.get("version") or set(fiscal_mapping.get("offsets", {})) != {"FY1","FY2"}
                or any(type(offset) is not int for offset in fiscal_mapping["offsets"].values())):
            raise EvidenceError("fiscal mapping requires a versioned provider snapshot rule")
        mapping_ref = {"dictionary_ref": fiscal_mapping["dictionary_ref"], "version": fiscal_mapping["version"],
                       "basis": "SNAPSHOT_DATE"}

    def answer(reason, year=None, value=None, provenance=None):
        return {"value": value, "target_fiscal_year": year, "missing_reason": reason,
                "target_year_provenance": provenance or mapping_ref, "sign_rule": sign_rule}

    if decision_at is None:
        return answer("UNKNOWN_DECISION_TIME")
    decision = parse_time([decision_at], "strategy decision")[0]
    if following > decision:
        return answer("FORECAST_NOT_YET_AVAILABLE")
    if max_age_days is None:
        return answer("UNKNOWN_FRESHNESS_RULE")
    asof = decision.tz_convert("Asia/Shanghai").date()
    if all(chronology) and any((asof-day).days > max_age_days for day in chronology):
        return answer("STALE_FORECAST")
    if not all(chronology):
        return answer("UNKNOWN_SNAPSHOT_DATE")

    def target(row, snapshot):
        explicit = row.get("target_fiscal_year")
        reference = row.get("target_year_ref")
        if explicit is not None:
            version = row.get("target_year_version")
            if type(explicit) is int and 1900 <= explicit <= 2200 and reference and version:
                return explicit, {"basis": "EXPLICIT_PROVIDER_FIELD", "dictionary_ref": reference, "version": version}
            return None, None
        if mapping_ref is None or row.get("slot") not in fiscal_mapping["offsets"]:
            return None, None
        return snapshot.year + fiscal_mapping["offsets"][row["slot"]], mapping_ref

    old_year, old_ref = target(old, chronology[0])
    new_year, new_ref = target(new, chronology[1])
    if old_year is None or new_year is None:
        return answer("UNKNOWN_TARGET_FISCAL_YEAR")
    provenance = {"old": old_ref, "new": new_ref}
    if old_year != new_year:
        return answer("DIFFERENT_FISCAL_YEAR", provenance=provenance)
    first, last = old["value"], new["value"]
    if any(isinstance(value, bool) or not isinstance(value, Real) or not np.isfinite(value) for value in (first,last)):
        return answer("MISSING_FORECAST", old_year, provenance=provenance)
    if abs(first) < min_abs_baseline:
        return answer("NEAR_ZERO_BASELINE", old_year, provenance=provenance)
    if sign_rule == "POSITIVE_ONLY" and (first < 0 or last <= 0):
        return answer("NON_POSITIVE_FORECAST", old_year, provenance=provenance)
    return answer(None, old_year, (last-first)/abs(first), provenance)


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


def verify_forward_labels(panel, holding_period, contract):
    """Check exact sessions and prices without deriving a trading calendar from label dates."""
    if contract is None:
        return {"status": "EXTERNAL_LABELS_UNVERIFIED", "formal_factor_evidence": False}
    basis = contract["basis"]
    templates = {"OPEN_TO_CLOSE": ("open", "close"), "OPEN_TO_OPEN": ("open", "open"),
                 "CLOSE_TO_CLOSE": ("close", "close")}
    if basis not in templates or (basis == "OPEN_TO_CLOSE" and holding_period != 1):
        raise EvidenceError("unsupported or inconsistent factor holding-period definition")
    sessions = contract["sessions"]
    prices = contract["prices"]
    if (not contract.get("calendar_version") or not contract.get("price_basis")
            or not contract.get("price_source_ref") or not contract.get("label_source_ref")
            or contract.get("calendar_sha256") != digest(sessions)
            or contract.get("prices_sha256") != digest(prices)):
        raise EvidenceError("factor calendar, price basis and source digests are required")
    opens = parse_time([row["open"] for row in sessions], "session open")
    closes = parse_time([row["close"] for row in sessions], "session close")
    if (not opens.is_unique or not closes.is_unique or not opens.is_monotonic_increasing
            or not closes.is_monotonic_increasing or (opens >= closes).any()
            or (closes[:-1] >= opens[1:]).any()):
        raise EvidenceError("factor calendar sessions overlap or are not ordered")
    maps = {"open":opens, "close":closes}
    start_phase, end_phase = templates[basis]
    left = maps[start_phase].get_indexer(panel["forward_return_start"])
    right = maps[end_phase].get_indexer(panel["forward_return_end"])
    expected_gap = 0 if basis == "OPEN_TO_CLOSE" else holding_period
    if (left < 0).any() or (right < 0).any() or not np.all(right-left == expected_gap):
        raise EvidenceError("factor label endpoints violate the registered holding periods or phases")
    price_map = {}
    for row, stamp in zip(prices, parse_time([row["timestamp"] for row in prices], "price")):
        key = (row["security_id"], stamp)
        value = row["price"]
        if key in price_map or stamp not in opens and stamp not in closes:
            raise EvidenceError("duplicate factor price or price outside an identified phase")
        if not isinstance(value, Real) or isinstance(value,bool) or not np.isfinite(value) or value <= 0:
            raise EvidenceError("invalid factor price; implicit filling is prohibited")
        price_map[key] = value
    source_labels = []
    for row in panel.itertuples(index=False):
        start, end = row.forward_return_start, row.forward_return_end
        first, final = price_map.get((row.security_id,start)), price_map.get((row.security_id,end))
        supplied = row.forward_return
        if pd.notna(supplied) and (first is None or final is None or not np.isclose(
            supplied, final/first-1, rtol=1e-10, atol=1e-12,
        )):
            raise EvidenceError("precomputed return differs from exact independent prices or lacks an endpoint")
        source_labels.append([row.security_id,row.factor_id,start.isoformat(),end.isoformat(),
                              None if pd.isna(supplied) else float(supplied)])
    return {"status": "RECOMPUTED_WITH_DECLARED_PRICES", "formal_factor_evidence": False,
            "basis": basis, "holding_period": holding_period, "calendar_version": contract["calendar_version"],
            "calendar_sha256": contract["calendar_sha256"], "prices_sha256": contract["prices_sha256"],
            "labels_sha256":digest(sorted(source_labels,key=lambda row: (row[0],row[1],row[2]))),
            "price_basis":contract["price_basis"],"price_source_ref":contract["price_source_ref"],
            "label_source_ref":contract["label_source_ref"]}


def _frame_as_records(frame):
    return frame.astype(object).where(frame.notna(), None).reset_index().to_dict(orient="records")


def _num(value):
    return float(value) if np.isfinite(value) else None


def _ic_by_group(frame):
    if len(frame) < 3 or frame["factor"].nunique() < 2 or frame["label"].nunique() < 2:
        return None
    return float(pearsonr(frame["factor"], frame["label"]).statistic)


def evaluate_factor(table, *, holding_period, quantiles, frequency, neutralization,
                    dictionary_ref, label_basis, redundancy_columns=(), label_contract=None):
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
    label_verification = verify_forward_labels(panel, holding_period, label_contract)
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
    coverage = {"universe_rows":len(panel),"initial_eligible_rows":int(panel["eligibility"].sum()),
                "valid_factor_rows":int(panel["factor_value"].notna().sum()),"eligible_factor_rows":len(eligible),
                "grouped_rows":len(eligible),"missing_group_returns":len(eligible)-len(valid),"evaluation_rows":len(valid),
                "factor_fraction":len(eligible)/len(panel),"evaluation_fraction":len(valid)/len(panel),
                "reasons":panel.loc[missing,"missing_reason"].value_counts().to_dict()}
    membership = eligible[["observation_at","security_id","factor_quantile"]].to_dict(orient="records")
    if valid.empty:
        return {"method":"point-in-time factor grouping","applicability":"DIAGNOSTIC","n":0,
                "status":"INCONCLUSIVE","reason":"NO_VALID_FORWARD_LABELS","coverage":coverage,
                "membership":membership,"label_verification":label_verification,"group_returns":[]}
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
        "label_verification": label_verification,
        "group_returns_scope": "theoretical complete-case evaluation; omitted realized labels are not tradable-performance evidence",
        "coverage": coverage, "membership": membership,
        "pearson_ic": dated_pearson, "rank_ic": rank_ic.to_dict(),
        "rank_icir_per_period": float(rank_ic.mean() / ic_std) if np.isfinite(ic_std) and ic_std > 0 else None,
        "pearson_icir_per_period": float(pearson_values.mean() / pearson_std) if np.isfinite(pearson_std) and pearson_std > 0 else None,
        "industry_group_returns": _frame_as_records(industry_returns[col].rename("mean_forward_return").to_frame()),
        "group_returns": _frame_as_records(quantile_returns.to_frame()), "long_short_benchmark": _frame_as_records(spreads),
        "group_monotonicity_spearman": monotonicity, "industry_ic": industry_ic,
        "redundancy": redundancy, "turnover_proxy": turnovers,
    }
