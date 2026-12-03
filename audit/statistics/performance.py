"""Check native NAV metrics using Empyrical and independent return conventions."""

import empyrical
import numpy as np
import pandas as pd

from audit.adapters.evidence import EvidenceError, day_index
from audit.statistics.base import matrix, vector


def periodic_rf(annual_rate, periods_per_year):
    if not np.isfinite(annual_rate) or annual_rate <= -1 or periods_per_year <= 0:
        raise EvidenceError("risk-free rate and periods per year are invalid")
    return float(np.expm1(np.log1p(annual_rate) / periods_per_year))


def lo_sharpe(excess, *, periods, lags):
    """Lo time aggregation for additive returns, autocovariances beyond lags set to zero."""
    values = vector(excess, "cash-excess returns", 3)
    if type(periods) is not int or type(lags) is not int or not 0 <= lags < min(periods, len(values)):
        raise EvidenceError("Lo lags must be below both the annual horizon and sample length")
    centered = values - values.mean()
    length = len(values)
    variance = periods * np.dot(centered, centered) / length
    for lag in range(1, lags + 1):
        variance += 2 * (periods - lag) * np.dot(centered[lag:], centered[:-lag]) / length
    if not np.isfinite(variance) or variance <= 0:
        raise EvidenceError("nonpositive aggregate variance")
    return float(periods * values.mean() / np.sqrt(variance))


def max_drawdown_duration(levels, date_index):
    peak = levels[0]
    peak_at = 0
    sessions, days = 0, 0
    for i, level in enumerate(levels[1:], 1):
        if level >= peak and i - peak_at <= 1:
            peak_at, peak = i, level
            continue
        sessions = max(sessions, i - peak_at)
        days = max(days, (date_index[i] - date_index[peak_at]).days)
        if level >= peak:
            peak_at, peak = i, level
    return {"sessions": sessions, "calendar_days": days,
            "definition": "peak to recovery including recovery session, or latest observation if unrecovered"}


def review_nav(dates, nav, *, periods_per_year, frequency, benchmark_return=None, risk_free_return=None,
               observed_returns=None, expected_dates=None, lo_lags=None, cash_flows_absent=False):
    index = day_index(dates, expected_dates)
    levels = vector(nav, "NAV", 3)
    if len(levels) != len(index) or (levels <= 0).any() or type(periods_per_year) is not int or periods_per_year < 1:
        raise EvidenceError("positive NAV, consecutive key validation and declared annualization required")
    if not cash_flows_absent:
        raise EvidenceError("cash-flow treatment must be documented before NAV ratios are computed")
    returns = levels[1:] / levels[:-1] - 1
    if not np.isfinite(returns).all() or (returns <= -1).any():
        raise EvidenceError("NAV ratios are outside finite representable simple returns")
    for series in (benchmark_return,risk_free_return,observed_returns):
        if isinstance(series,pd.Series) and isinstance(series.index,pd.DatetimeIndex) and not series.index.equals(index[1:]):
            raise EvidenceError("dated return series do not match the NAV observation window")
    if observed_returns is not None:
        supplied = vector(observed_returns, "supplied period returns", len(returns))
        if len(supplied) != len(returns) or not np.allclose(supplied, returns, rtol=1e-8, atol=1e-10):
            raise EvidenceError("return series fails the native NAV reconciliation")
    years = (index[-1].date() - index[0].date()).days / 365.2425
    risk_free = None if risk_free_return is None else vector(risk_free_return, "risk-free return")
    if risk_free is not None and len(risk_free) != len(returns):
        raise EvidenceError("risk-free dates/periods must match")
    benchmark = None if benchmark_return is None else vector(benchmark_return, "benchmark")
    if benchmark is not None and len(benchmark) != len(returns):
        raise EvidenceError("benchmark dates/periods must match")
    dd = float(empyrical.max_drawdown(returns))
    independent_dd = float((levels / np.maximum.accumulate(levels) - 1).min())
    if not np.isclose(dd, independent_dd, atol=1e-12):
        raise EvidenceError("reference drawdown implementations disagree")
    if benchmark is not None and (benchmark <= -1).any():
        raise EvidenceError("benchmark wealth requires valid simple returns")
    active = None if benchmark is None else returns - benchmark
    strategy_wealth = levels[-1]/levels[0]
    benchmark_wealth = np.prod(1+benchmark) if benchmark is not None else None
    excess = None if risk_free is None else returns - risk_free
    sharpe = float(empyrical.sharpe_ratio(excess, annualization=periods_per_year))         if excess is not None and excess.std(ddof=1) > 0 else None
    lo_value = lo_sharpe(excess, periods=periods_per_year, lags=lo_lags)         if sharpe is not None and lo_lags is not None else None
    return {
        "method": "Empyrical + NAV reconciliation", "frequency": frequency, "n": len(returns),
        "applicability": "DESCRIPTIVE", "annualization_periods": periods_per_year,
        "dependence": "conventional Sharpe/IR use square-root scaling; Lo result is separate",
        "lo_lags": lo_lags, "start": index[0].date().isoformat(), "end": index[-1].date().isoformat(),
        "elapsed_years_act_3652425": years, "cumulative_return": float(empyrical.cum_returns_final(returns)),
        "cagr_calendar": float(strategy_wealth ** (1 / years) - 1),
        "periods_based_annual_return": float(empyrical.annual_return(returns, annualization=periods_per_year)),
        "nav_anchor": {"date": index[0].date().isoformat(), "value": float(levels[0])},
        "return_basis": "reported NAV; gross return not inferred from net NAV",
        "cumulative_return_difference": float(strategy_wealth-benchmark_wealth) if benchmark is not None else None,
        "relative_wealth_return": float(strategy_wealth/benchmark_wealth-1) if benchmark is not None else None,
        "compounded_active_period_returns": float(np.prod(1+active)-1) if active is not None and (active>-1).all() else None,
        "annual_volatility": float(empyrical.annual_volatility(returns, annualization=periods_per_year)),
        "sharpe_conventional": sharpe, "sharpe_lo": lo_value, "max_drawdown": dd,
        "drawdown_duration": max_drawdown_duration(levels, index),
        "active_mean_period": float(active.mean()) if active is not None else None,
        "cumulative_excess": float(np.prod(1 + returns) - np.prod(1 + benchmark)) if benchmark is not None else None,
        "information_ratio": float(active.mean() / active.std(ddof=1) * np.sqrt(periods_per_year))
        if active is not None and active.std(ddof=1) > 0 else None,
        "missing": {"risk_free": "not supplied; Sharpe undefined"} if excess is None else {},
    }


def portfolio_risk(returns, weights, *, frequency, estimator_source):
    """Static snapshot attribution, for use alongside a separate native portfolio run."""
    if not isinstance(returns, pd.DataFrame) or not isinstance(weights, pd.Series):
        raise EvidenceError("require labelled component returns and a dated weight snapshot")
    if not returns.columns.equals(weights.index) or not returns.columns.is_unique or not estimator_source:
        raise EvidenceError("weights and component columns must align and have documented provenance")
    values = matrix(returns, "component returns", 3)
    w = vector(weights, "weights")
    absolute = np.abs(w)
    if absolute.sum() == 0:
        raise EvidenceError("all risky weights are zero")
    covariance = np.atleast_2d(np.cov(values, rowvar=False, ddof=1))
    portfolio_variance = float(w @ covariance @ w)
    if portfolio_variance <= 0:
        raise EvidenceError("portfolio variance is nonpositive; risk contributions are undefined")
    sigma = np.sqrt(portfolio_variance)
    marginal = covariance @ w / sigma
    return {
        "method": "sample covariance Euler volatility contribution", "frequency": frequency, "n": len(values),
        "applicability": "DESCRIPTIVE", "source": estimator_source,
        "evidence_scope": "STATIC_WEIGHTS_NOT_NATIVE_PORTFOLIO_PERFORMANCE",
        "dependence": "observed contemporaneous covariance; no annualizing assumption applied",
        "weights": weights.to_dict(), "weight_gross": float(absolute.sum()), "weight_net": float(w.sum()),
        "concentration_hhi_abs": float(np.square(absolute / absolute.sum()).sum()),
        "period_volatility": float(sigma), "covariance_rank": int(np.linalg.matrix_rank(covariance)),
        "component_correlation": returns.corr().to_dict(),
        "marginal_risk": dict(zip(returns.columns, marginal.tolist())),
        "risk_contribution": dict(zip(returns.columns, (w * marginal).tolist())),
    }
