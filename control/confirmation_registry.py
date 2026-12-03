"""Synthetic-only pre-registration using the authoritative append-only ledger."""

import json

from audit.contracts_v11 import check_record, decimal
from control import ledger
from control.canonical import ControlError, digest


def overlaps(left, right):
    return left["sha256"] == right["sha256"] or (
        left["dataset_identity"] == right["dataset_identity"]
        and left["window"]["start"] <= right["window"]["end"]
        and right["window"]["start"] <= left["window"]["end"]
    )


def sample_binding(sample, sample_sha):
    return {
        "sample_id": sample["id"],
        "dataset_identity": sample["dataset_identity"],
        "sample_version": sample["version"],
        "sha256": sample_sha,
        "window": {"start": sample["start_date"], "end": sample["end_date"]},
    }


def reserved_families(db):
    return (
        json.loads(row["payload"])
        for row in db.execute(
            "SELECT payload FROM events WHERE action='CONFIRMATION_FAMILY_RESERVED'"
        )
    )


def used_by_v11(db, sample):
    sample_sha = ledger.row(db, "artifacts", sample["artifact_id"])["sha256"]
    bound = sample_binding(sample, sample_sha)
    return any(
        overlaps(bound, family["planned_looks"][0]["sample"])
        for family in reserved_families(db)
    )


def frozen_lineage(db, family):
    keys = set()
    for member in family["family_members"]:
        candidate_id = member["candidate"]["candidate_id"]
        while candidate_id:
            _, candidate = ledger.record(db, candidate_id, "candidate")
            if candidate_id in keys:
                break
            keys.add(candidate_id)
            keys.add((candidate["code_version"], candidate["config_version"]))
            candidate_id = candidate["supersedes_id"]
    return keys


def register_campaign(db, actor_id, campaign):
    check_record(campaign, "confirmation_campaign_v11")
    identity = campaign["research_campaign_id"]
    previous = db.execute(
        "SELECT entity,payload FROM events WHERE action='CONFIRMATION_CAMPAIGN' "
        "AND (entity=? OR json_extract(payload,'$.research_scope_sha256')=?)",
        (identity, campaign["research_scope_sha256"]),
    ).fetchone()
    if previous:
        if (
            previous["entity"] == identity
            and json.loads(previous["payload"]) == campaign
        ):
            return {"research_campaign_id": identity, "duplicate": True}
        raise ControlError(
            "research scope already has an authoritative campaign and error cap"
        )
    ledger.event(db, actor_id, "CONFIRMATION_CAMPAIGN", identity, campaign)
    return {"research_campaign_id": identity, "duplicate": False}


def reserve_family(db, actor_id, family, sample, sample_sha):
    """Call within the broker write transaction after verified sample and candidate lookup."""
    campaign_id = family["research_campaign_id"]
    campaign = db.execute(
        "SELECT payload FROM events WHERE action='CONFIRMATION_CAMPAIGN' AND entity=?",
        (campaign_id,),
    ).fetchone()
    if not campaign:
        raise ControlError("authoritative campaign approval required")
    identity = family["confirmation_family_id"]
    held = family["planned_looks"][0]["sample"]
    expected = sample_binding(sample, sample_sha)
    ref = family["exposure_history_ref"]
    observed = db.execute(
        "SELECT 1 FROM events WHERE seq=? AND action='SAMPLE_REGISTERED' AND entity=?",
        (ref["sample_registration_event"], sample["id"]),
    ).fetchone()
    if held != expected or not observed or sample["kind"] != "FINAL_TEST":
        raise ControlError(
            "family requires the registered final sample and its exposure reference"
        )
    committed = decimal(family["family_error_rate"])
    lineage = frozen_lineage(db, family)
    for other in reserved_families(db):
        if other["confirmation_family_id"] == identity:
            if other == family:
                return {"family_sha256": digest(family), "duplicate": True}
            raise ControlError("confirmation family ID already locked")
        prior = other["planned_looks"][0]["sample"]
        if overlaps(held, prior):
            raise ControlError(
                "overlapping or identical holdout already allocated to a family"
            )
        if other["research_campaign_id"] == campaign_id:
            committed += decimal(other["family_error_rate"])
        elif not lineage.isdisjoint(frozen_lineage(db, other)):
            raise ControlError(
                "frozen strategy lineage already belongs to another confirmation campaign"
            )
    if committed > decimal(json.loads(campaign["payload"])["campaign_error_cap"]):
        raise ControlError("campaign error budget exhausted")
    ledger.event(db, actor_id, "CONFIRMATION_FAMILY_RESERVED", identity, family)
    return {"family_sha256": digest(family), "duplicate": False}


def register_holm(db, actor_id, family_id, claims, direction, raw_members):
    from audit.holm_family import recompute_holm

    row = db.execute("SELECT payload FROM events WHERE action='CONFIRMATION_FAMILY_RESERVED' AND entity=?",
                     (family_id,)).fetchone()
    if not row:
        raise ControlError("authoritative family reservation required before Holm recomputation")
    family = json.loads(row["payload"])
    claim_map = {}
    for claim in claims:
        check_record(claim, "statistical_claim_v11")
        claim_map[claim["claim_id"]] = claim
    if len(claim_map) != len(claims) or set(claim_map) != {m["claim_id"] for m in family["family_members"]}:
        raise ControlError("claim records must match all reserved Holm members")
    result = recompute_holm(family, claim_map, direction, raw_members)
    sealed = {"result":result,"trusted_sha256":digest(result)}
    key = f"{family_id}/{direction}"
    previous = db.execute("SELECT payload FROM events WHERE action='CONFIRMATION_HOLM' AND entity=?",(key,)).fetchone()
    if previous:
        if json.loads(previous["payload"]) != sealed:
            raise ControlError("Holm direction already has a different authoritative family result")
        return sealed
    ledger.event(db,actor_id,"CONFIRMATION_HOLM",key,sealed)
    return sealed
