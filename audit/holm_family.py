"""Independent, content-addressed Holm recomputation for the complete V1.1 family."""

from math import isfinite

from statsmodels.stats.multitest import multipletests

from control.canonical import ControlError, digest


def raw_receipt_sha(receipt, direction):
    """Digest the actual raw evidence without its downstream adjusted p or output digest."""
    raw = {
        key: value
        for key, value in receipt.items()
        if key not in {"measurements", "output_sha256"}
    }
    measurements = receipt["measurements"]
    raw["measurements"] = {
        key: measurements[key] for key in ("estimate", "interval", "n_observed")
    }
    raw["direction"] = direction
    raw["raw_p"] = measurements[f"{direction}_p"]["raw"]
    return digest(raw)


def recompute_holm(family, claims, direction, rows):
    if family["multiplicity_method"] != "HOLM" or direction not in {"pass", "fail"}:
        raise ControlError("Holm requires the registered family and decision direction")
    alpha = family["alpha_allocation"][f"{direction}_alpha"]
    if not 0 < alpha < 1:
        raise ControlError("Holm direction has no preregistered error budget")
    mapped = {row["claim_id"]: row for row in rows}
    members = family["family_members"]
    if len(mapped) != len(rows) or set(mapped) != {
        member["claim_id"] for member in members
    }:
        raise ControlError("complete, unique Holm family members required")
    ordered = []
    for member in members:
        claim = claims[member["claim_id"]]
        row = mapped[member["claim_id"]]
        if (
            any(
                row.get(key) != member[key]
                for key in ("hypothesis_id", "endpoint_id", "claim_sha256")
            )
            or digest(claim) != member["claim_sha256"]
            or row.get("effect_boundary") != claim["effect_boundary"]
            or row.get("hypothesis_direction") != claim["hypothesis_direction"]
            or row.get("marginal_verified") is not True
        ):
            raise ControlError(
                "Holm member, economic boundary or valid marginal evidence mismatches"
            )
        source = row.get("raw_receipt_sha256", "")
        p_value = row.get("raw_p")
        if (
            len(source) != 64
            or any(ch not in "0123456789abcdef" for ch in source)
            or type(p_value) not in {int, float}
            or not isfinite(p_value)
            or not 0 <= p_value <= 1
        ):
            raise ControlError(
                "Holm requires complete raw p values and source receipt digests"
            )
        ordered.append(row)
    reject, adjusted, _, _ = multipletests(
        [r["raw_p"] for r in ordered], alpha=alpha, method="holm"
    )
    return {
        "confirmation_family_id": family["confirmation_family_id"],
        "family_sha256": digest(family),
        "direction": direction,
        "alpha": alpha,
        "raw_members": ordered,
        "results": {
            member["claim_id"]: {"adjusted": float(p), "reject": bool(r)}
            for member, p, r in zip(members, adjusted, reject)
        },
        "rejected": [member["claim_id"] for member, r in zip(members, reject) if r],
    }


def check_recomputed(family, claims, receipt, direction, sealed):
    if not sealed:
        return False
    result = sealed["result"]
    expected = recompute_holm(family, claims, direction, result["raw_members"])
    if result != expected or sealed["trusted_sha256"] != digest(expected):
        raise ControlError(
            "Holm result conflicts with the trusted complete-family result"
        )
    claim_id = receipt["claim_id"]
    observed = receipt["measurements"][f"{direction}_p"]
    row = next(r for r in expected["raw_members"] if r["claim_id"] == claim_id)
    actual = expected["results"][claim_id]
    if (
        observed["adjusted"] != actual["adjusted"]
        or observed["raw"] != row["raw_p"]
        or row["raw_receipt_sha256"] != raw_receipt_sha(receipt, direction)
    ):
        raise ControlError(
            "receipt conflicts with raw p or adjusted Holm family result"
        )
    return actual["reject"]
