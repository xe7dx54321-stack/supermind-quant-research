"""Exercise declared audit controls on synthetic-only records."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/audit"
TEMPLATES = ROOT / "tasks/templates"
RESEARCH = [
    TEMPLATES / f"{kind}.template.yaml"
    for kind in ("research_task", "candidate", "audit_submission")
]


def call_bundle(tmp_path, changes=None, research=RESEARCH):
    paths = []
    changes = changes or {}
    for path in sorted(FIXTURES.glob("*.yaml")):
        if path.stem in changes:
            payload = yaml.safe_load(path.read_text())
            changes[path.stem](payload)
            replacement = tmp_path / f"{path.stem}.json"
            replacement.write_text(json.dumps(payload, ensure_ascii=False))
            paths.append(replacement)
        else:
            paths.append(path)
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/validate_audit_contract.py"), "--bundle",
         "--research", *map(str, research), *map(str, paths)],
        capture_output=True, text=True, cwd=ROOT, check=False,
    )


def test_complete_synthetic_bundle(tmp_path):
    result = call_bundle(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "13 audit record(s)" in result.stdout


@pytest.mark.parametrize(
    "name, mutation, expected",
    [
        ("check-a4", lambda e: e.update(evidence_ids=[]), "evidence_ids"),
        ("check-a4", lambda e: e.update(execution_status="ERROR"), "execution_status"),
        ("check-a4", lambda e: e.update(first_results_access_at="2026-12-03T10:50:00Z"), "access outside"),
        ("check-a4", lambda e: e.update(method_used="after-seeing-results"), "method was not planned"),
        ("check-a7", lambda e: e.update(applicability_basis=None), "applicability_basis"),
        ("check-a1", lambda e: e.update(status="NOT_APPLICABLE", execution_status="NOT_RUN",
                                      applicability_basis="缺数据"), "applicability cannot be waived"),
        ("plan", lambda e: e.update(auditor_id=e["research_actor_ids"][0]), "also appears as a research actor"),
        ("report", lambda e: e["check_ids"].pop(), "one check record for each planned check"),
        ("report", lambda e: e["final_sample_events"].pop(0), "must be authorized"),
        ("report", lambda e: e["final_sample_events"][1].update(actor="synthetic/researcher"),
         "research actor cannot"),
        ("plan", lambda e: e["final_sample"].update(exposure_at_lock="SEEN"), "unseen sample at lock"),
    ],
)
def test_reject_conflicting_records(tmp_path, name, mutation, expected):
    result = call_bundle(tmp_path, {name: mutation})
    assert result.returncode == 1
    assert expected in result.stderr


def test_candidate_hash_binds_exact_bytes(tmp_path):
    edited = tmp_path / "candidate.yaml"
    edited.write_bytes(RESEARCH[1].read_bytes() + b"# modified after freeze\n")
    result = call_bundle(tmp_path, research=[RESEARCH[0], edited, RESEARCH[2]])
    assert result.returncode == 1
    assert "candidate file SHA256 differs" in result.stderr


def test_insufficient_validity_is_observation(tmp_path):
    def gaps(check):
        check.update(status="INCONCLUSIVE", execution_status="ERROR",
                     gaps=["模拟样本序列缺失"], measurements=[])

    def observation(report):
        report["dimensions"]["VALIDITY"] = "INCONCLUSIVE"
        report.update(disposition="OBSERVATION", follow_up=["补齐证据后重新送审"])

    result = call_bundle(tmp_path, {"check-a4": gaps, "report": observation})
    assert result.returncode == 0, result.stderr
    result = call_bundle(tmp_path, {"check-a4": gaps})
    assert result.returncode == 1
    assert "verdict or disposition disagrees" in result.stderr


def test_confirmed_correctness_failure_rejects_candidate(tmp_path):
    def confirmed_error(check):
        check.update(status="FAIL", reason="合成反例中已证实数据时点泄漏")

    def rejected(report):
        report["dimensions"]["CORRECTNESS"] = "FAIL"
        report.update(disposition="REJECTED")

    changes = {"check-a1": confirmed_error, "report": rejected}
    result = call_bundle(tmp_path, changes)
    assert result.returncode == 0, result.stderr
    result = call_bundle(tmp_path, {"check-a1": confirmed_error})
    assert result.returncode == 1
    assert "verdict or disposition disagrees" in result.stderr
