"""Reproduce native and interface findings from the pinned J05 parent checkout."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from audit.runner import reconcile_native
from audit.statistics.selection import SELECTION_FLOOR_VERSION
from control.admission import load_matrix
from native_cases import native_case
from test_phase05_control import ADMIN, RESEARCH, Fixture


def main():
    case = native_case()
    case["trades"].loc[0, "side"] = "SELL"
    assert reconcile_native(case)["fills"] == 1
    print("T03 reproduced: opposite CSV trade side accepted")

    case = native_case(final_quantity=90)
    assert reconcile_native(case)["fills"] == 1
    print("T05 reproduced: inconsistent cumulative quantity accepted")

    case = native_case()
    for name in ("submit", "order"):
        orphan = case["callbacks"][name].copy()
        orphan["order_id"] = "order-without-fill"
        case["callbacks"][name] = pd.concat(
            [case["callbacks"][name], orphan], ignore_index=True
        )
    assert reconcile_native(case)["orders"] == 2
    print("T06 reproduced: filled order without corresponding trades accepted")

    psr = load_matrix()["methods"]["psr_dsr"]
    assert psr["implementation_version"].startswith("08d3205")
    assert SELECTION_FLOOR_VERSION == "normal-maximum-survival-v1"
    print("J05-003 reproduced: DSR advertises Phase 04 while running the J03 algorithm")

    with TemporaryDirectory(prefix="sm-j05-baseline-") as root:
        env = Fixture(Path(root) / "state")
        plan = env.findings()
        other = {**env.strategy, "id": "str-later"}
        env.call(RESEARCH, "register", payload=other)
        env.make_experiment(other["id"], "exp-later")
        result = env.call(ADMIN, "admit", plan_id=plan)
        assert result["status"] == "PENDING_EVIDENCE"
        assert "complete_history" in result["blocked"] and "research_history" not in result
        print("J05-004 reproduced: later search blocks legacy complete_history without separate evidence")


if __name__ == "__main__":
    main()
