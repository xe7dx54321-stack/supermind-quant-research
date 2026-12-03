"""Canonical records and identifiers for the control ledger."""

from datetime import datetime, timezone
from hashlib import file_digest as hashlib_file_digest, sha256
from pathlib import Path
import json
import re


class ControlError(ValueError):
    """A requested state change has no valid authorization or evidence."""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def digest(value):
    return sha256(canonical(value).encode()).hexdigest()


def file_digest(path):
    with Path(path).open("rb") as stream:
        return hashlib_file_digest(stream, "sha256").hexdigest()


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{1,95}", value):
        raise ControlError("invalid identifier")
    return value


def timestamp(value):
    try:
        result = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ControlError("timestamp with an explicit time zone is required") from exc
    if result.tzinfo is None:
        raise ControlError("timestamp with an explicit time zone is required")
    return result.astimezone(timezone.utc)
