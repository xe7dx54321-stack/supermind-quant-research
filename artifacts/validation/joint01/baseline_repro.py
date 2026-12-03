"""独立审核负例在 fe40fc5 上的最小合成复现。期望在旧控制下失败。"""

import pytest

from control import custody, ledger
from control.canonical import ControlError
from control.service import Service
from tests.unit.test_phase05_control import ADMIN, AUDIT, Fixture


def test_j01_p0_001_after_approval_discovered_exposure(tmp_path):
    env = Fixture(tmp_path / "state")
    plan = env.findings()
    candidate = env.frozen["candidate_id"]
    assert env.call(ADMIN, "admit", plan_id=plan)["status"] == "TEST_APPROVED"
    proof = env.upload(ADMIN, b"synthetic external exposure", "CONTROL", "proof")
    result = env.call(
        ADMIN, "record_sample_exposure", sample_id="sample-final",
        observed_at="2001-07-01T00:00:00Z", evidence_id=proof["artifact_id"],
        why="old exposure verified by independent reviewer",
    )
    assert result["status"] == "SEEN"
    with pytest.raises(ControlError, match="candidate audit is not active"):
        env.call(ADMIN, "admit", plan_id=plan)
    # The fixed baseline exposes only the conflated candidate state.
    with ledger.transaction(env.service.db, write=False) as db:
        assert ledger.state(db, "candidate", candidate) != "TEST_APPROVED"


def test_j01_p0_002_older_backup_reopens_final_sample(tmp_path):
    env = Fixture(tmp_path / "state")
    plan = env.lock()
    env.grant("auditor", "FINAL_EXECUTION", plan)
    backup = tmp_path / "backup"
    manifest = custody.backup(env.service.root, backup)
    assert env.call(AUDIT, "execute_final", plan_id=plan)["sample_id"] == "sample-final"
    restored = tmp_path / "restored"
    custody.restore(backup, restored, manifest["manifest_sha256"])
    with pytest.raises(ControlError):
        Service(restored).call(AUDIT, "execute_final", {"plan_id": plan})
