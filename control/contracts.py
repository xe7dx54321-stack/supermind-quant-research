"""Reuse versioned Phase 02 and 03 validators without rewriting their contracts."""

from functools import lru_cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from scripts.validate_research_contract import (
    FORMAT,
    local_errors,
    read_record,
    validators,
)
from control.canonical import ControlError

ROOT = Path(__file__).resolve().parents[1]


@lru_cache
def ordered_validators():
    existing = validators()
    audit_dir = ROOT / "schemas/audit"
    specs = {
        path.name.split(".")[0]: read_record(path)
        for path in audit_dir.glob("*.schema.json")
    }
    registry = Registry().with_resources(
        (schema["$id"], Resource.from_contents(schema)) for schema in specs.values()
    )
    for name, schema in specs.items():
        if name != "audit_common":
            existing[name] = Draft202012Validator(
                schema, registry=registry, format_checker=FORMAT
            )
    return existing


def checked(payload, *kinds):
    kind = payload.get("kind")
    if kind not in kinds:
        raise ControlError("wrong record kind for this operation")
    issues = list(ordered_validators()[kind].iter_errors(payload))
    if issues:
        locations = ", ".join(
            dict.fromkeys(
                ".".join(map(str, e.absolute_path)) or e.validator for e in issues
            )
        )
        raise ControlError(f"contract rejected: {locations}")
    if not kind.startswith("audit_") or kind == "audit_submission":
        problems = list(local_errors(payload))
        if problems:
            raise ControlError("; ".join(problems))
