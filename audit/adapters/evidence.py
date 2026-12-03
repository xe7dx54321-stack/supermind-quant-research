"""Validate declared evidence and ingest the observed SuperMind export layout."""

from datetime import date
from hashlib import sha256
from pathlib import Path
import re

import numpy as np
import pandas as pd


class EvidenceError(ValueError):
    """An evidentiary prerequisite is invalid or missing."""


def file_hash(path):
    digest = sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def checked_file(root, relative):
    root = Path(root).resolve()
    name = Path(relative)
    path = (root / name).resolve()
    if name.is_absolute() or not path.is_relative_to(root) or not path.is_file():
        raise EvidenceError(f"missing or out-of-package evidence path: {relative}")
    return path


def verify_files(root, manifest):
    files = {}
    seen = set()
    for entry in manifest:
        evidence_id = entry["id"]
        path = checked_file(root, entry["path"])
        if evidence_id in files or path in seen:
            raise EvidenceError("duplicate evidence identifier or file")
        if file_hash(path) != entry["sha256"]:
            raise EvidenceError(f"SHA256 mismatch: {evidence_id}")
        files[evidence_id] = path
        seen.add(path)
    return files


def day_index(values, expected=None):
    stamps = []
    for item in values:
        value = str(item)
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
            raise EvidenceError("daily date keys must be ISO YYYY-MM-DD")
        stamps.append(date.fromisoformat(value))
    index = pd.DatetimeIndex(stamps, name="date")
    if index.empty or index.has_duplicates or not index.is_monotonic_increasing:
        raise EvidenceError("dates must be nonempty, unique and strictly increasing")
    if expected is not None and not index.equals(day_index(expected)):
        raise EvidenceError("missing or unexpected dates in the registered calendar")
    return index


def finite(values, name, min_rows=1):
    try:
        number = np.asarray(values, dtype=float)
    except (ValueError, TypeError) as exc:
        raise EvidenceError(f"{name}: numeric input required") from exc
    if number.ndim == 0 or len(number) < min_rows or not np.isfinite(number).all():
        raise EvidenceError(f"{name}: missing, nonfinite or insufficient observations")
    return number


def candidate_matrix(table, *, expected_dates, family):
    """Align a complete, predeclared family using exact keys. Preserve duplicates in values."""
    if not family or len(set(family)) != len(family):
        raise EvidenceError("a complete, unique candidate family is required")
    if not {"candidate_id", "date", "return_net", "benchmark_return"} <= set(table):
        raise EvidenceError("candidate table is missing mandatory columns")
    if set(table["candidate_id"]) != set(family):
        raise EvidenceError("observed candidates differ from the registered family")
    common = day_index(expected_dates)
    columns = {}
    benchmark = None
    for candidate_id in family:
        candidate = table.loc[table["candidate_id"].eq(candidate_id)]
        day_index(candidate["date"], expected_dates)
        columns[candidate_id] = finite(candidate["return_net"], "candidate net return")
        values = finite(candidate["benchmark_return"], "benchmark")
        if benchmark is not None and not np.array_equal(values, benchmark):
            raise EvidenceError("benchmark observations conflict across candidates")
        benchmark = values
    return pd.DataFrame(columns, index=common), pd.Series(benchmark, index=common, name="benchmark")


NAV_COLUMNS = {
    "时间": "date",
    "策略权益": "equity",
    "策略单位净值": "nav",
    "基准单位净值": "benchmark_nav",
}
TRADES_COLUMNS = {
    "交易时间": "execution_at",
    "合约/证券代码": "security_id",
    "标的名称": "security_name",
    "买卖方向": "side",
    "开平仓": "position_effect",
    "税费": "tax",
    "佣金": "commission",
    "成交数量": "quantity",
    "成交价格": "price",
    "交易成本": "trading_cost",
}
LOG_COLUMNS = {
    "SUBMIT": ("session", "security_id", "target", "order_id"),
    "ORDER": ("order_id", "security_id", "order_at", "side", "quantity", "filled", "native_status"),
    "TRADE": ("order_id", "trade_id", "execution_at", "security_id", "quantity", "price", "trading_cost"),
    "ACCOUNT": ("session", "observed_at", "cash_available", "cash_frozen", "market_value", "portfolio_value"),
}
TOKENS = re.compile(r"PH04_(SUBMIT|ORDER|TRADE|ACCOUNT)\|(.+)$")
EVENT_TIME = re.compile(r"\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:\.\d+)?)\]")


def read_native_csv(path, mapping):
    text_columns = {key: "string" for key, field in mapping.items() if field == "security_id"}
    source = pd.read_csv(
        path, encoding="utf-8-sig", keep_default_na=False, na_values=[""], dtype=text_columns
    )
    if not set(mapping) <= set(source):
        raise EvidenceError(f"unrecognized SuperMind {Path(path).name} columns")
    return source.rename(columns=mapping)


def read_callbacks(path):
    rows = {tag: [] for tag in LOG_COLUMNS}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        match = TOKENS.search(line)
        if match:
            tag, content = match.groups()
            values = content.strip().split("|")
            if len(values) != len(LOG_COLUMNS[tag]):
                raise EvidenceError(f"invalid native {tag} callback record")
            row = dict(zip(LOG_COLUMNS[tag], values))
            if tag == "ORDER":
                stamp = EVENT_TIME.search(line[:match.start()])
                row["event_at"] = stamp[1] if stamp else None
            rows[tag].append(row)
    return {
        tag.lower(): pd.DataFrame(
            items, columns=LOG_COLUMNS[tag] + (("event_at",) if tag == "ORDER" else ())
        )
        for tag, items in rows.items()
    }


def native_evidence(folder, registration):
    """Parse authorized native bytes. NAV returns are one-period ratios, never filled."""
    folder = Path(folder)
    paths = {role: folder / name for role, name in {
        "nav": "净值曲线.csv", "trades": "交易记录.csv", "log": "日志.log",
        "report": "回测报告.md", "html": "回测报告.html",
    }.items()}
    required = {role for role in ("nav", "trades", "log", "report") if not paths[role].is_file()}
    if required:
        raise EvidenceError("missing native files: " + ", ".join(sorted(required)))
    report_ids = set(re.findall(
        r"回测 ID：([0-9a-f]+)\b", paths["report"].read_text(encoding="utf-8-sig")
    ))
    if len(report_ids) != 1:
        raise EvidenceError("native report must identify exactly one backtest")
    nav = read_native_csv(paths["nav"], NAV_COLUMNS)
    days = day_index(nav["date"])
    for column in ("equity", "nav", "benchmark_nav"):
        levels = finite(nav[column], column, 2)
        if np.any(levels <= 0):
            raise EvidenceError(f"{column}: NAV and equity must be positive")
    start = pd.Timestamp(registration["parameters"]["start_date"])
    end = pd.Timestamp(registration["parameters"]["end_date"])
    cap = float(registration["parameters"]["capital_base"])
    if not np.allclose(nav["equity"], cap * nav["nav"], atol=cap * 0.0000005 + 1e-8, rtol=0):
        raise EvidenceError("native equity differs from unit NAV times registered capital")
    if sum(days < start) > 1 or any(days > end):
        raise EvidenceError("NAV window differs from the registered window and allowed anchor")
    nav["is_anchor"] = False
    nav.loc[0, "is_anchor"] = True
    nav["exported_unit_nav"] = nav["nav"]
    nav["nav"] = nav["equity"] / cap  # export unit NAV is rounded to six decimals
    nav["return_net"] = nav["nav"].pct_change(fill_method=None)
    nav["benchmark_return"] = nav["benchmark_nav"].pct_change(fill_method=None)
    nav = nav.assign(
        candidate_id=registration["candidate_id"], experiment_id=registration["experiment_id"],
        return_gross=None, risk_free_return=None, trading_cost=None, exposure=None,
    )
    trades = read_native_csv(paths["trades"], TRADES_COLUMNS)
    callbacks = read_callbacks(paths["log"])
    # A complete native fill table carries daily cash costs, not returns or slippage.
    if len(trades):
        trade_days = pd.to_datetime(trades["execution_at"], errors="raise", format="mixed").dt.normalize()
        cost = finite(trades["trading_cost"], "native fill costs")
        if np.any(cost < 0) or not pd.DatetimeIndex(trade_days).isin(days).all():
            raise EvidenceError("native transaction costs or dates do not reconcile with NAV")
        per_day = pd.Series(cost, index=trade_days).groupby(level=0).sum()
        nav["trading_cost"] = [
            0.0 if day not in per_day.index else float(per_day.loc[day]) for day in days
        ]
        nav.loc[0, "trading_cost"] = None
    account = callbacks["account"]
    if len(account):
        account_days = pd.to_datetime(account["observed_at"], errors="raise", format="mixed").dt.normalize()
        day_index(account_days.dt.strftime("%Y-%m-%d"))
        exposure = pd.Series(
            finite(account["market_value"], "market_value") / finite(account["portfolio_value"], "portfolio_value"),
            index=account_days,
        )
        if not np.isfinite(exposure).all() or not exposure.index.isin(days).all():
            raise EvidenceError("native callback exposure has invalid values or dates")
        nav["exposure"] = exposure.reindex(days).to_numpy()
    availability = {
        "return_gross": "not exported, cannot infer all costs and slippage from the fill table",
        "risk_free_return": "not exported",
        "orders": "native on_order callbacks, not a standalone platform order export" if len(callbacks["order"]) else "unavailable",
        "nav_precision": "equity / registered capital after reconciliation with six-decimal unit NAV",
        "positions": "security-level daily position quantities and weights not exported",
        "cash_exposure": "cash and aggregate market value from after_trading callbacks" if len(account) else "unavailable",
        "slippage": "uses native defaults, numeric settings not inferred from fills",
        "portfolio_members": "single fixed security in registration; no portfolio backtest",
        "calendar": "observed native dates; no independent expected trading calendar supplied",
    }
    return {
        "run_id": report_ids.pop(), "capital_base": cap,
        "series": nav, "trades": trades, "callbacks": callbacks, "availability": availability,
        "files": {role: {"name": path.name, "sha256": file_hash(path), "bytes": path.stat().st_size}
                  for role, path in paths.items() if path.is_file()},
    }


def factor_source_manifest(path, *, source, field_dictionary_ref, unit, calendar, semantics):
    """Bind platform factor outputs without treating them as Alphalens results."""
    if source not in {"SUPERMIND_WEB_NATIVE", "SUPERMIND_OFFICIAL_FACTORANALYSE", "LOCAL_ALPHALENS"}:
        raise EvidenceError("unknown factor evaluation source")
    if not all(isinstance(item, str) and item.strip() for item in (field_dictionary_ref, unit, calendar, semantics)):
        raise EvidenceError("factor source, units, calendar and label semantics must be declared")
    path = Path(path)
    return {"source": source, "name": path.name, "sha256": file_hash(path),
            "dictionary": field_dictionary_ref, "unit": unit, "calendar": calendar, "semantics": semantics}


def factoranalyse_layout(values, *, factor_id, dictionary_ref):
    """Adapt help/14 FactorAnalyse's security × date factor-data input/output layout."""
    if not factor_id or not dictionary_ref or values.empty or not values.index.is_unique:
        raise EvidenceError("official factor identifiers, dictionary and unique securities required")
    date_keys = day_index([pd.Timestamp(col).date().isoformat() for col in values.columns])
    if any(pd.isna(name) or not str(name).strip() for name in values.index):
        raise EvidenceError("official security identifiers must be present")
    frame = values.copy()
    frame.columns = date_keys
    frame.index.name = "security_id"
    rows = frame.reset_index().melt(id_vars="security_id", var_name="date", value_name="factor_value")
    rows["factor_id"] = factor_id
    rows["distribution_source"] = "SUPERMIND_OFFICIAL_FACTORANALYSE"
    rows["dictionary_ref"] = dictionary_ref
    rows["missing_reason"] = np.where(rows["factor_value"].isna(), "OFFICIAL_FACTOR_VALUE_MISSING", None)
    return rows
