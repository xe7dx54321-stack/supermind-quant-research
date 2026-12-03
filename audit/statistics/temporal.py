"""Chronological window construction and comparable robustness evidence."""

import pandas as pd

from audit.adapters.evidence import EvidenceError, day_index, finite


def sample_windows(calendar, declarations):
    labels = ("DEVELOPMENT", "VALIDATION", "FINAL_TEST", "FORWARD")
    if [row["role"] for row in declarations] != list(labels):
        raise EvidenceError("declare development, validation, final test and forward windows in order")
    index = day_index(calendar)
    previous = None
    for row in declarations:
        boundary = day_index([row["start"], row["end"]]) if row["start"] != row["end"] else day_index([row["start"]])
        start, end = boundary[0], boundary[-1]
        if start not in index or end not in index or previous is not None and previous >= start:
            raise EvidenceError("sample boundaries must be on the registered calendar and not overlap")
        if row["role"] == "FINAL_TEST" and row["exposure"] != "UNSEEN":
            raise EvidenceError("seen or unknown final sample is not independent")
        previous = end
    return declarations


def walk_forward(calendar, *, train, select, test, step, expanding=False):
    """Use an explicit calendar. Selection is part of past development, never the test."""
    index = day_index(calendar)
    if any(type(value) is not int or value <= 0 for value in (train, select, test, step)) or step < test:
        raise EvidenceError("positive windows and a non-overlapping test step are required")
    runs = []
    for cut in range(train + select, len(index) - test + 1, step):
        fit = index[0 if expanding else cut-select-train:cut-select]
        validate = index[cut-select:cut]
        test_index = index[cut:cut+test]
        format_days = lambda days: days.strftime("%Y-%m-%d").tolist()
        runs.append({"train": format_days(fit), "selection": format_days(validate), "test": format_days(test_index)})
    if not runs:
        raise EvidenceError("requested time windows do not fit the verified calendar")
    return runs


def purge_and_embargo(train_events, test_events, *, calendar, embargo_sessions):
    """Remove event intervals intersecting a test label and records in post-test embargo."""
    cal = day_index(calendar)
    if type(embargo_sessions) is not int or embargo_sessions < 0:
        raise EvidenceError("embargo must be a nonnegative session count")
    known = set(cal)
    def endpoints(events):
        for event in events:
            start, end = pd.Timestamp(event["start"]), pd.Timestamp(event["end"])
            if start not in known or end not in known or end < start:
                raise EvidenceError("label interval must be valid and match registered calendar")
            yield start, end
    test = list(endpoints(test_events))
    if not test or not train_events:
        raise EvidenceError("both train and test events are required")
    embargo = set()
    # Treat every test event as an interval and embargo its subsequent verified sessions.
    for _, end in test:
        position = cal.get_loc(end)
        embargo.update(cal[position + 1:position + 1 + embargo_sessions])
    kept, removed = [], []
    for event, (start, end) in zip(train_events, endpoints(train_events)):
        if any(start <= right and end >= left for left, right in test):
            removed.append({"id": event["id"], "reason": "PURGED_LABEL_OVERLAP"})
        elif start in embargo:
            removed.append({"id": event["id"], "reason": "EMBARGOED_EVENT_START"})
        else:
            kept.append(event["id"])
    return {"kept": kept, "removed": removed,
            "chronological_train_only": all(pd.Timestamp(row["end"]) < min(x[0] for x in test)
                                            for row in train_events if row["id"] in kept)}


def robustness(returns, benchmark_id, *, frequency, scenario_registry, regime_labels, regime_available_at=None, regime_rule_ref=None):
    """Summarize pre-registered sensitivity, ablation and cost-stress results, without refitting."""
    if not isinstance(returns, pd.DataFrame) or benchmark_id not in returns:
        raise EvidenceError("labelled aligned return data and reference scenario required")
    if not returns.index.is_unique or not returns.index.is_monotonic_increasing or not isinstance(returns.index, pd.DatetimeIndex):
        raise EvidenceError("time index must be an ordered and unique DatetimeIndex")
    if set(returns.columns) != set(scenario_registry) or set(scenario_registry.values()) - {
        "BASELINE", "PARAMETER", "ABLATION", "COST_STRESS"
    } or scenario_registry[benchmark_id] != "BASELINE":
        raise EvidenceError("complete pre-registered scenario mapping required")
    if not returns.index.equals(regime_labels.index) or regime_labels.isna().any():
        raise EvidenceError("regime labels must be pre-declared and aligned")
    if regime_available_at is not None:
        from audit.statistics.factors import parse_time
        available = parse_time(regime_available_at,"regime available")
        if len(available) != len(returns) or not regime_rule_ref:
            raise EvidenceError("regime provenance and availability must align")
        # Daily row labels represent decision sessions; same-session intraday derivation is not established.
        decisions = returns.index.tz_localize("Asia/Shanghai") if returns.index.tz is None else returns.index
        if (available > decisions).any():
            raise EvidenceError("regime classification uses information after the observation")
    values = finite(returns, "robustness returns")
    if (values <= -1).any():
        raise EvidenceError("wealth requires simple returns greater than -100%")

    def summarize(frame):
        compounded = (frame + 1).prod() - 1
        return {
            "n": len(frame), "cumulative_return": compounded.to_dict(),
            "cumulative_difference_from_baseline": (compounded - compounded[benchmark_id]).to_dict(),
        }
    return {
        "method": "registered paired robustness summaries", "frequency": frequency, "n": len(returns),
        "applicability": "DESCRIPTIVE", "dependence": "regime partitions are observed, not independent replicates",
        "scenario_types": scenario_registry,
        "regime_evidence": "TIMING_CHECKED_DIAGNOSTIC" if regime_available_at is not None else "EX_POST_DESCRIPTIVE_ONLY",
        "full": summarize(returns), "annual": {int(year): summarize(frame) for year, frame in returns.groupby(returns.index.year)},
        "regimes": {name: summarize(frame) for name, frame in returns.groupby(regime_labels)},
    }


def validate_walk_forward(fold, *, calendar, events, milestones, min_kept, overlap_action, scheme="WALK_FORWARD",
                          timezone="Asia/Shanghai"):
    """Validate closed label intervals and actual timestamps against one planned fold."""
    from audit.statistics.factors import parse_time

    if scheme == "CPCV":
        return {"status": "INCONCLUSIVE", "causal": False, "reason": "CPCV_IS_NOT_STRICT_WALK_FORWARD"}
    roles = ("train", "selection", "test")
    if (scheme != "WALK_FORWARD" or overlap_action not in {"REJECT", "PURGE"}
            or set(events) != set(roles) or set(min_kept) != set(roles)
            or any(type(n) is not int or n < 1 for n in min_kept.values())):
        raise EvidenceError("declare the split scheme, label handling and per-stage sample minima")
    registered = day_index(calendar)
    windows = {role: day_index(fold[role]) for role in roles}
    if (any(not windows[role].isin(registered).all() for role in roles)
            or not windows["train"][-1] < windows["selection"][0] <= windows["selection"][-1] < windows["test"][0]):
        raise EvidenceError("walk-forward windows must be ordered and inside the verified calendar")
    train_done, selection_done, frozen, tested = parse_time(
        [milestones[name] for name in ("train_completed_at","selection_completed_at","frozen_at","test_started_at")],
        "walk-forward milestones",
    )
    day = lambda ts: ts.tz_convert(timezone).tz_localize(None).normalize()
    if not train_done <= selection_done <= frozen < tested or day(tested) != windows["test"][0]:
        raise EvidenceError("model or strategy must freeze before the actual test start")
    # Every closed label must mature before the first decision of the following phase.
    identifiers = [row["id"] for role in roles for row in events[role]]
    if len(set(identifiers)) != len(identifiers):
        raise EvidenceError("walk-forward event IDs must be unique")
    first_selection = min(parse_time([row["decision_at"] for row in events["selection"]], "selection decisions"), default=selection_done)
    if train_done >= first_selection:
        raise EvidenceError("training must finish before selection")
    cuts = {"train": (train_done, first_selection), "selection": (selection_done, tested)}
    kept = {role: [] for role in roles}
    removed = []
    for role in roles:
        for row in events[role]:
            decision, available, start, end, matured = parse_time(
                [row[key] for key in ("decision_at","available_at","label_start","label_end","label_available_at")],
                "walk-forward event",
            )
            if (day(decision) not in windows[role] or day(start) not in registered
                    or day(end) not in registered or not available <= decision <= start <= end <= matured):
                raise EvidenceError("event date, data availability or label chronology is invalid")
            if role == "test":
                if decision < tested:
                    raise EvidenceError("test decision precedes actual test start")
            else:
                cutoff, next_stage = cuts[role]
                if decision > cutoff:
                    raise EvidenceError("phase decision occurred after completion")
                if matured > cutoff or end >= next_stage:
                    if overlap_action == "REJECT":
                        raise EvidenceError(f"{role} label crosses its decision or the next phase")
                    removed.append({"id": row["id"], "phase": role, "reason": "UNMATURED_OR_OVERLAPPING_LABEL"})
                    continue
            kept[role].append(row["id"])
    sufficient = all(len(kept[role]) >= min_kept[role] for role in roles)
    return {"status": "VALIDATED" if sufficient else "INCONCLUSIVE", "causal": sufficient,
            "interval": "CLOSED", "kept": kept, "removed": removed,
            "reason": None if sufficient else "INSUFFICIENT_AFTER_PURGE"}
