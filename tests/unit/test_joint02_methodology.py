"""Synthetic acceptance and security-sensitive negative cases for J02 policy V1.1."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from audit.confirmation_rules import evaluate_objectives, evaluate_plan
from audit.holm_family import raw_receipt_sha, recompute_holm
from audit.contracts_v11 import check_plan, check_record
from control import ledger
from control.admission import load_matrix
from control.canonical import ControlError, digest
from tests.unit.test_phase05_control import ADMIN, AUDIT, RESEARCH, Fixture

ROOT = Path(__file__).resolve().parents[2]


def fixture(name):
    return json.loads((ROOT / "tests/fixtures/joint02" / f"{name}.json").read_text())


def template(name):
    return json.loads(
        (ROOT / "tasks/templates/audit_v11" / f"{name}.template.json").read_text()
    )


def registered_family(
    env, *, campaign=None, sample=None, budget=0.05, family_id="family-registered"
):
    sample_id = sample or env.sample()
    proof = env.upload(
        ADMIN,
        b"synthetic independent exposure chronology",
        "CONTROL",
        "exposure-review",
    )
    with ledger.transaction(env.service.db, write=False) as db:
        item = ledger.row(db, "samples", sample_id)
        obj = ledger.row(db, "artifacts", item["artifact_id"])
        ref = db.execute(
            "SELECT seq FROM events WHERE action='SAMPLE_REGISTERED' AND entity=?",
            (sample_id,),
        ).fetchone()[0]
    family = fixture("family")
    family["family_error_rate"] = budget
    family["alpha_allocation"] = {"pass_alpha": budget, "fail_alpha": 0}
    family["confirmation_family_id"] = family_id
    if campaign:
        family["research_campaign_id"] = campaign["research_campaign_id"]
    family["planned_looks"][0]["sample"] = {
        "sample_id": sample_id,
        "dataset_identity": item["dataset_identity"],
        "sample_version": item["version"],
        "sha256": obj["sha256"],
        "window": {"start": item["start_date"], "end": item["end_date"]},
    }
    family["exposure_history_ref"] = {
        "sample_registration_event": ref,
        "review_artifact_id": proof["artifact_id"],
    }
    family["family_members"][0]["candidate"] = {
        "candidate_id": env.frozen["candidate_id"],
        "freeze_sha256": env.frozen["sha256"],
    }
    return family


@pytest.fixture
def sample_env(tmp_path):
    env = Fixture(tmp_path / "method-state")
    env.call(ADMIN, "register_confirmation_campaign", campaign=fixture("campaign"))
    return env


def test_c01_one_independent_hypothesis_after_100_explorations(sample_env):
    env = sample_env
    env.freeze()
    family = registered_family(env)
    proof = env.upload(
        ADMIN,
        json.dumps(
            {
                "exploratory_candidates": [f"search-{i}" for i in range(100)],
                "independent_holdout": True,
                "frozen_hypotheses": 1,
            }
        ).encode(),
        "CONTROL",
        "synthetic-search-history",
    )
    family["exposure_history_ref"]["review_artifact_id"] = proof["artifact_id"]
    result = env.call(ADMIN, "reserve_confirmation_family", family=family)
    assert result["family_sha256"] == digest(family)
    assert family["family_error_rate"] == 0.05 and len(family["family_members"]) == 1
    assert env.call(ADMIN, "reserve_confirmation_family", family=family)["duplicate"]


def test_c02_multi_candidate_batch_needs_locked_multi_member_family(sample_env):
    env = sample_env
    env.freeze()
    second = Fixture(None, service=env.service, suffix="multi")
    second.freeze()
    family = registered_family(env)
    other = deepcopy(family["family_members"][0])
    other.update(claim_id="claim-alternative", hypothesis_id="hypothesis-alternative")
    other["candidate"] = {
        "candidate_id": second.frozen["candidate_id"],
        "freeze_sha256": second.frozen["sha256"],
    }
    family["family_members"].append(other)
    with pytest.raises(ControlError, match="multi-member"):
        env.call(ADMIN, "reserve_confirmation_family", family=family)
    family["multiplicity_method"] = "HOLM"
    assert env.call(ADMIN, "reserve_confirmation_family", family=family)[
        "family_sha256"
    ] == digest(family)


def test_c03_renamed_task_or_plan_cannot_replenish_authoritative_budget(sample_env):
    env = sample_env
    env.freeze()
    family = registered_family(env)
    env.call(ADMIN, "reserve_confirmation_family", family=family)
    with pytest.raises(ControlError, match="overlapping or identical"):
        env.call(
            ADMIN,
            "reserve_confirmation_family",
            family={**family, "confirmation_family_id": "family-renamed"},
        )
    with pytest.raises(ControlError, match="authoritative campaign"):
        env.call(
            ADMIN,
            "register_confirmation_campaign",
            campaign={
                **fixture("campaign"),
                "research_campaign_id": "campaign-renamed",
            },
        )
    renamed = Fixture(None, service=env.service, suffix="renamed")
    renamed.freeze()
    new_sample = renamed.sample(dataset="dataset-second")
    other = registered_family(renamed, sample=new_sample, family_id="family-new")
    with pytest.raises(ControlError, match="budget exhausted"):
        renamed.call(ADMIN, "reserve_confirmation_family", family=other)
    changed_scope = {
        **fixture("campaign"),
        "research_campaign_id": "campaign-new-label",
        "research_scope_sha256": digest("claimed new scope"),
    }
    renamed.call(ADMIN, "register_confirmation_campaign", campaign=changed_scope)
    with pytest.raises(ControlError, match="lineage already belongs"):
        renamed.call(
            ADMIN,
            "reserve_confirmation_family",
            family={
                **other,
                "research_campaign_id": changed_scope["research_campaign_id"],
            },
        )
    with pytest.raises(ControlError, match="COMMANDER"):
        renamed.call(
            RESEARCH, "register_confirmation_campaign", campaign=fixture("campaign")
        )


def test_c04_old_sample_is_seen_across_campaigns(sample_env):
    first = sample_env
    plan = first.lock()
    first.grant("auditor", "FINAL_EXECUTION", plan)
    first.call(AUDIT, "execute_final", plan_id=plan)
    second = Fixture(None, service=first.service, suffix="second")
    second.freeze()
    campaign = {
        **fixture("campaign"),
        "research_campaign_id": "campaign-distinct",
        "research_scope_sha256": digest("other"),
    }
    second.call(ADMIN, "register_confirmation_campaign", campaign=campaign)
    sample = second.sample(start="2001-06-29", end="2001-08-01")
    family = registered_family(second, campaign=campaign, sample=sample)
    with pytest.raises(ControlError, match="unseen"):
        second.call(ADMIN, "reserve_confirmation_family", family=family)


def test_campaign_allows_preallocated_disjoint_batches_without_recycling(sample_env):
    env = sample_env
    env.freeze()
    first = registered_family(env, budget=0.02)
    env.call(ADMIN, "reserve_confirmation_family", family=first)
    other = Fixture(None, service=env.service, suffix="batch")
    other.freeze()
    sample = other.sample(start="2001-07-01", end="2001-12-30")
    second = registered_family(
        other, sample=sample, budget=0.03, family_id="family-batch"
    )
    assert other.call(ADMIN, "reserve_confirmation_family", family=second)[
        "family_sha256"
    ] == digest(second)


class Review:
    def __init__(self):
        self.plan = fixture("plan")
        self.family = fixture("family")
        self.claims = [template("statistical_claim")]
        self.docket = template("research_objectives")
        self.receipt = fixture("receipt")
        self.facts = {
            check["check_key"]: {
                "check_type": check["check_type"],
                "verified": True,
                "evidence_ref": "synthetic://facts",
                "status": "PASS",
            }
            for check in self.plan["checks"]
        }
        for key in ("check-3", "check-8"):
            self.facts[key].update(
                status="NOT_APPLICABLE", applicability_confirmed=True
            )
        self.objectives = {}
        for goal in self.docket["objectives"]:
            self.objectives[goal["objective_id"]] = {
                "objective_sha256": digest(goal),
                "verified": True,
                "evidence_ref": "synthetic://objective/evidence",
                "measured": goal["threshold"],
                "assessed_support": "SUPPORTED",
                "scenario_ref": "synthetic://scenario",
                "capacity_ref": "synthetic://capacity",
                "uncertainty_ref": "synthetic://uncertainty",
            }
        self.matrix = load_matrix()
        self.matrix["policy_version"] = "1.1"
        method = self.receipt["method"]
        self.matrix["methods"][method["method_id"]] = {
            "method_id": method["method_id"],
            "implementation_version": method["implementation_version"],
            "dependencies": method["dependencies"],
            "policy_version": "1.1",
            "numeric_validation": "REFERENCE_VERIFIED",
            "applicability_validation": "VERIFIED",
            "uses": ["CONFIRMATORY"],
            "data_types": [method["data_type"]],
            "approvals": [
                {
                    "namespace": "test",
                    "policy_version": "1.1",
                    "config_sha256": digest(method["parameters"]),
                    "commander_approval_ref": method["approval_ref"],
                    "calibration_ref": method["calibration_ref"],
                    "independent_verification_ref": method[
                        "independent_verification_ref"
                    ],
                }
            ],
        }
        self.witness = {}
        self.resign_synthetic_fixture()

    def resign_synthetic_fixture(self):
        """Construct a new coherent synthetic witness prior to intentional tampering."""
        for member, claim in zip(self.family["family_members"], self.claims):
            member["claim_sha256"] = digest(claim)
            member["claim_id"] = claim["claim_id"]
            member["endpoint_id"] = claim["endpoint_id"]
            member["hypothesis_id"] = claim["hypothesis_id"]
        self.plan["confirmation_family_sha256"] = digest(self.family)
        self.plan["objectives_sha256"] = digest(self.docket)
        receipt = self.receipt
        receipt["confirmation_family_sha256"] = digest(self.family)
        receipt["claim_sha256"] = digest(self.claims[0])
        if self.family["multiplicity_method"] == "HOLM":
            # At these fixtures the other endpoints have p=.50; Holm doubles the smaller p.
            receipt["measurements"]["pass_p"]["adjusted"] = 2 * receipt["measurements"]["pass_p"]["raw"]
        receipt["output_sha256"] = digest(receipt["measurements"])
        receipt["plan_sha256"] = digest(self.plan)
        for fact in self.facts.values():
            fact["plan_sha256"] = digest(self.plan)
        for name in (
            "sample_authorization_id",
            "sample_execution_event",
            "input_sha256",
            "derived_sha256",
            "output_sha256",
            "multiplicity_evidence_sha256",
            "evaluated_at",
            "method",
        ):
            self.witness[name] = deepcopy(receipt[name])
        self.witness.update(
            namespace="test",
            execution_plan_sha256=digest(self.plan),
            execution_auditor_id=self.plan["auditor_id"],
            sample_executed_at="2026-12-03T01:05:00Z",
            authorized_at_execution=True,
            unseen_at_authorized_read=True,
            disqualifying_exposure=False,
            active_instance=True,
            qualification_status="NOT_QUALIFIED",
            independent_identity_verified=True,
            actual_input_sample=deepcopy(receipt["sample"]),
            family_sha256=digest(self.family),
            n_observed=receipt["measurements"]["n_observed"],
        )
        self.witness["inference_verification"] = {
            direction: {
                "claim_sha256": digest(self.claims[0]),
                "multiplicity_method": self.family["multiplicity_method"],
                "interval_alpha": self.claims[0]["alpha"][f"{direction}_alpha"],
                "verified_marginals": sorted(
                    claim["claim_id"] for claim in self.claims
                ),
            }
            for direction in ("pass", "fail")
        }

        if self.family["multiplicity_method"] == "HOLM":
            rows = []
            for member, claim in zip(self.family["family_members"], self.claims):
                first = claim["claim_id"] == self.claims[0]["claim_id"]
                rows.append({
                    "claim_id":claim["claim_id"], "claim_sha256":member["claim_sha256"],
                    "hypothesis_id":claim["hypothesis_id"], "endpoint_id":claim["endpoint_id"],
                    "effect_boundary":claim["effect_boundary"],"hypothesis_direction":claim["hypothesis_direction"],
                    "marginal_verified":True,
                    "raw_receipt_sha256":raw_receipt_sha(receipt,"pass") if first else digest("second synthetic raw receipt"),
                    "raw_p":receipt["measurements"]["pass_p"]["raw"] if first else .50,
                })
            result = recompute_holm(self.family, {c["claim_id"]:c for c in self.claims}, "pass", rows)
            self.witness["holm_adjudications"] = {"pass":{"result":result,"trusted_sha256":digest(result)}}

    def add_endpoint(self, *, same_candidate):
        candidate = (
            self.plan["candidate"]
            if same_candidate
            else {
                "candidate_id": "cand-second",
                "freeze_sha256": digest("other"),
            }
        )
        claim = dict(
            self.claims[0],
            claim_id="claim-alternative",
            endpoint_id="endpoint-alternative",
            hypothesis_id="hypothesis-alternative",
        )
        self.claims.append(claim)
        self.family["family_members"].append({"candidate": candidate})
        self.family["multiplicity_method"] = "HOLM"
        if same_candidate:
            self.plan["checks"].append(
                {
                    "check_key": "check-secondary",
                    "check_type": "STRATEGY_EFFECT",
                    "role": "REQUIRED",
                    "priority": "SECONDARY",
                    "claim_id": claim["claim_id"],
                }
            )
            self.plan["groups"][4]["keys"].append("check-secondary")
        self.resign_synthetic_fixture()

    def evaluate(self, *, namespace="test", include_receipt=True):
        return evaluate_plan(
            self.plan,
            self.family,
            self.claims,
            self.docket,
            facts=self.facts,
            objective_evidence=self.objectives,
            receipts={"check-4": self.receipt} if include_receipt else {},
            witnesses={"check-4": self.witness},
            matrix=self.matrix,
            namespace=namespace,
        )


def test_c05_invalid_holm_marginals_block_confirmation():
    review = Review()
    review.add_endpoint(same_candidate=False)
    assert review.evaluate()["checks"]["check-4"] == "PASS"
    review.witness["inference_verification"]["pass"]["verified_marginals"] = [
        "claim-main"
    ]
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


def test_d01_effect_interval_and_boundary_matched_evidence_pass():
    assert Review().evaluate()["checks"]["check-4"] == "PASS"


def test_d02_above_boundary_point_with_crossing_interval_is_inconclusive():
    review = Review()
    review.receipt["measurements"]["interval"]["lower"] = 0.005
    review.resign_synthetic_fixture()
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


def test_d03_precise_evidence_of_failure_requires_reverse_error_control():
    review = Review()
    review.receipt["measurements"].update(
        estimate=0.001,
        interval={"lower": 0, "upper": 0.002},
        fail_p={"raw": 0.003, "adjusted": 0.003},
    )
    review.resign_synthetic_fixture()
    assert review.evaluate()["checks"]["check-4"] == "FAIL"
    review.witness["inference_verification"].pop("fail")
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


def test_d04_significance_vs_zero_cannot_prove_economic_boundary():
    review = Review()
    review.receipt["measurements"].update(
        estimate=0.008,
        interval={"lower": 0.004, "upper": 0.012},
        pass_p={"raw": 0.001, "adjusted": 0.001},
    )
    review.resign_synthetic_fixture()
    review.witness["inference_verification"]["pass"]["claim_sha256"] = digest(
        dict(review.claims[0], effect_boundary={"lower": 0, "upper": None})
    )
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


@pytest.mark.parametrize(
    "kind,direction,boundary,alternative",
    [
        ("NON_INFERIORITY", "GREATER", {"lower": -0.015, "upper": None}, 0),
        ("UPPER_BOUND", "LESS", {"lower": None, "upper": 0.10}, 0.05),
        ("EQUIVALENCE", "TWO_SIDED", {"lower": -0.01, "upper": 0.01}, 0),
    ],
)
def test_d05_direction_effect_and_claim_type_are_bound(
    kind, direction, boundary, alternative
):
    review = Review()
    claim = review.claims[0]
    claim.update(
        claim_type=kind,
        effect_boundary=boundary,
        hypothesis_direction=direction,
        design_alternative=alternative,
    )
    check_record(claim)
    with pytest.raises(ControlError, match="claim.*differs"):
        review.evaluate()
    wrong_direction = "LESS" if direction == "GREATER" else "GREATER"
    with pytest.raises(ControlError, match="matching boundary"):
        check_record(dict(claim, hypothesis_direction=wrong_direction))


def test_d06_observed_power_is_not_a_receipt_field_or_a_sample_override():
    review = Review()
    review.receipt["measurements"]["n_observed"] = 40
    review.resign_synthetic_fixture()
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"
    review.receipt["measurements"]["observed_power"] = 0.99
    with pytest.raises(ControlError, match="schema rejected"):
        review.evaluate()


def test_e01_read_without_evaluation_cannot_use_development_statistics():
    review = Review()
    assert (
        review.evaluate(include_receipt=False)["dimensions"]["VALIDITY"]
        == "INCONCLUSIVE"
    )
    review.witness["actual_input_sample"]["sample_id"] = "sample-development"
    with pytest.raises(ControlError, match="execution witness"):
        review.evaluate()


def test_reserved_v11_sample_cannot_be_executed_via_legacy_plan(sample_env):
    env = sample_env
    plan = env.lock()
    env.grant("auditor", "FINAL_EXECUTION", plan)
    env.call(
        ADMIN,
        "reserve_confirmation_family",
        family=registered_family(env, sample="sample-final"),
    )
    with pytest.raises(ControlError, match="cannot use legacy execution"):
        env.call(AUDIT, "execute_final", plan_id=plan)


def test_receipt_execution_must_follow_locked_plan_and_holdout_read():
    review = Review()
    review.witness["sample_executed_at"] = "2026-12-03T00:59:00Z"
    with pytest.raises(ControlError, match="must follow"):
        review.evaluate()


def test_e02_wrong_sample_digest_is_rejected():
    review = Review()
    review.receipt["sample"]["sha256"] = digest("wrong sample")
    with pytest.raises(ControlError, match="final sample"):
        review.evaluate()


@pytest.mark.parametrize(
    "field", ["candidate", "endpoint_id", "input_sha256", "sample_execution_event"]
)
def test_e03_other_candidate_endpoint_or_execution_cannot_supply_receipt(field):
    review = Review()
    replacement = {"candidate_id": "cand-changed", "freeze_sha256": digest("changed")}
    review.receipt[field] = (
        replacement
        if field == "candidate"
        else 100
        if field == "sample_execution_event"
        else digest("changed")
        if field == "input_sha256"
        else "endpoint-changed"
    )
    with pytest.raises(ControlError, match="receipt"):
        review.evaluate()


def test_e04_synthetic_receipt_cannot_enter_production():
    review = Review()
    outcome = review.evaluate(namespace="production")
    assert outcome["blocked"] == ["production_v11_execution_disabled"]
    assert outcome["disposition"] == "PENDING_EVIDENCE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("unseen_at_authorized_read", False),
        ("disqualifying_exposure", True),
        ("qualification_status", "REVOKED"),
        ("active_instance", False),
    ],
)
def test_e05_seen_sample_or_revoked_qualification_voids_receipt(field, value):
    review = Review()
    review.witness[field] = value
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


@pytest.mark.parametrize("label", ["DIAGNOSTIC", "IMPLEMENTATION", "renamed-statistic"])
def test_e06_ordinary_label_cannot_replace_locked_claim(label):
    review = Review()
    review.plan["checks"][4].update(check_type=label, claim_id=None, priority="NONE")
    review.resign_synthetic_fixture()
    with pytest.raises(ControlError):
        review.evaluate()


def test_f01_verified_outside_investment_universe_fails_suitability():
    review = Review()
    review.objectives["objective-universe"]["measured"] = False
    output = review.evaluate()
    assert output["dimensions"]["SUITABILITY"] == "FAIL"
    assert output["disposition"] == "REJECTED"


def test_f02_historical_drawdown_pass_applies_only_to_locked_history():
    output = Review().evaluate()["objectives"]["objectives"]["objective-history"]
    assert output == {"status": "PASS", "scope": "HISTORICAL_ONLY"}


def test_f03_point_forecast_without_risk_scenarios_remains_inconclusive():
    review = Review()
    goal = review.objectives["objective-forward-return"]
    goal.update(measured=0.5, scenario_ref=None, uncertainty_ref=None)
    output = review.evaluate()
    assert output["objectives"]["objectives"]["objective-forward-return"] == {
        "status": "INCONCLUSIVE",
        "scope": "FORWARD_SUPPORT_ONLY",
    }


def test_f04_observation_is_separate_from_qualification():
    review = Review()
    result = review.evaluate(include_receipt=False)
    assert result["disposition"] == "OBSERVATION"
    assert result["dimensions"]["VALIDITY"] == "INCONCLUSIVE"


def test_f05_goal_cannot_rewrite_claim_threshold_or_error_rate():
    review = Review()
    review.claims[0]["effect_boundary"]["lower"] = 0
    with pytest.raises(ControlError, match="claim.*differs"):
        review.evaluate()
    docket = dict(review.docket, task_sha256=digest("new task"))
    with pytest.raises(ControlError, match="different task"):
        evaluate_objectives(docket, review.plan["task_sha256"], review.objectives)
    review = Review()
    review.claims[0]["alpha"]["pass_alpha"] = 0.05
    with pytest.raises(ControlError, match="claim.*differs"):
        review.evaluate()


@pytest.mark.parametrize(
    ("relation", "status"),
    [
        ("AND", "INCONCLUSIVE"),
        ("OR", "PASS"),
        ("HIERARCHICAL", "INCONCLUSIVE"),
    ],
)
def test_multiple_endpoints_aggregate_only_by_predeclared_relationship(
    relation, status
):
    review = Review()
    review.add_endpoint(same_candidate=True)
    review.plan["groups"][4].update(
        relation=relation, structure_ref="synthetic://approved/group"
    )
    review.resign_synthetic_fixture()
    assert review.evaluate()["dimensions"]["VALIDITY"] == status


def test_auxiliary_diagnostic_cannot_replace_endpoint_and_correctness_is_a_veto():
    review = Review()
    review.plan["checks"].append(
        {
            "check_key": "check-aux",
            "check_type": "DIAGNOSTIC",
            "role": "AUXILIARY",
            "priority": "NONE",
            "claim_id": None,
        }
    )
    review.plan["groups"][4]["keys"].append("check-aux")
    review.resign_synthetic_fixture()
    with pytest.raises(ControlError, match="exactly once"):
        check_plan(review.plan, review.family, review.claims, review.docket)
    review.plan["groups"][4]["keys"].pop()
    review.facts["check-1"]["status"] = "FAIL"
    review.resign_synthetic_fixture()
    output = review.evaluate()
    assert output["checks"]["check-4"] == "PASS" and output["disposition"] == "REJECTED"


@pytest.mark.parametrize("method", ["hac", "ic_hac", "bootstrap", "romanowolf_general"])
def test_matrix_restrictions_block_unapproved_or_numeric_methods(method):
    review = Review()
    review.receipt["method"]["method_id"] = method
    review.resign_synthetic_fixture()
    assert review.evaluate()["checks"]["check-4"] == "INCONCLUSIVE"


def test_deterministic_eligibility_check_needs_no_extra_statistical_endpoint():
    review = Review()
    review.plan["checks"][3]["check_type"] = "ELIGIBILITY_VERIFICATION"
    review.facts["check-3"].update(check_type="ELIGIBILITY_VERIFICATION", status="PASS")
    review.resign_synthetic_fixture()
    assert review.evaluate()["dimensions"]["VALIDITY"] == "PASS"
    assert len(review.family["family_members"]) == 1
