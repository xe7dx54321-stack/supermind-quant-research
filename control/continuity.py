"""Custodian-controlled, single-use handoff of an exact, retired business state."""

from contextlib import contextmanager
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import tempfile

from control import custody, ledger
from control.canonical import ControlError, canonical, digest, identifier, now


def snapshot(db, root):
    """Witness all authoritative records, including state carried outside the event log."""
    head, blobs = custody.verify_contents(db, root / "objects")
    tables = db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name<>'instance_events' ORDER BY name"
    )
    hashes = {}
    for (table,) in tables:
        quoted = '"' + table.replace('"', '""') + '"'
        hashes[table] = digest(
            [tuple(row) for row in db.execute(f"SELECT * FROM {quoted} ORDER BY rowid")]
        )
    return {
        "event_head": head,
        "business_tables": hashes,
        "objects_sha256": digest(blobs),
        "schema_sha256": digest(
            [
                tuple(row)
                for row in db.execute(
                    "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"
                )
            ]
        ),
    }


def checkpoint_path(value, root):
    path = Path(value).absolute()
    parent = custody.private_root(path.parent)
    path = parent / path.name
    if path.is_relative_to(root) or path.is_symlink():
        raise ControlError("latest checkpoint must be in independent private custody")
    return path


def publish_once(path, data):
    """Publish without replacement. A crash may be retried by the same claimant."""
    fd, name = tempfile.mkstemp(prefix=".j01-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(name, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != data:
                raise ControlError(
                    "checkpoint or activation claim already belongs to another instance"
                ) from None
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        os.unlink(name)


@contextmanager
def offline_broker(root):
    fd = os.open(root / ".broker.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ControlError(
                "stop the broker before an authorized custody handoff"
            ) from exc
        yield


def require_test(db):
    if (
        db.execute("SELECT value FROM metadata WHERE key='namespace'").fetchone()[0]
        != "test"
    ):
        raise ControlError("J01 recovery activation is limited to the test namespace")


def seal(source, checkpoint, *, operator, why):
    """Retire the active test instance and publish one trusted handoff checkpoint."""
    source = custody.private_root(source)
    checkpoint = checkpoint_path(checkpoint, source)
    db_path = source / "ledger.sqlite3"
    operator = identifier(operator)
    if not isinstance(why, str) or not why.strip():
        raise ControlError("authorized handoff requires a reason")
    with offline_broker(source):
        with ledger.transaction(db_path) as db:
            require_test(db)
            current = ledger.instance(db)
            if current["status"] == "RETIRED":
                body = current["detail"]["checkpoint"]
                if (
                    body["checkpoint_path"] != str(checkpoint)
                    or body["operator"] != operator
                ):
                    raise ControlError(
                        "retired instance is already bound to another custody handoff"
                    )
                if body["business_state"] != snapshot(db, source):
                    raise ControlError(
                        "retired source differs from the sealed business state"
                    )
            else:
                ledger.require_active(db, db_path)
                if (
                    checkpoint.exists()
                    or checkpoint.with_suffix(checkpoint.suffix + ".claim").exists()
                ):
                    raise ControlError("handoff requires an unused checkpoint location")
                if any(
                    ledger.state(db, "attempt", row["id"]) in {"STARTED", "UNKNOWN"}
                    for row in db.execute("SELECT id FROM attempts")
                ):
                    raise ControlError(
                        "reconcile unresolved remote attempts before retirement"
                    )
                body = {
                    "version": 1,
                    "namespace": "test",
                    "checkpoint_path": str(checkpoint),
                    "lineage_id": current["lineage_id"],
                    "source_instance_id": current["instance_id"],
                    "operator": operator,
                    "operator_uid": os.getuid(),
                    "reason": why,
                    "sealed_at": now(),
                    "business_state": snapshot(db, source),
                }
                ledger.add_instance_event(
                    db,
                    current["lineage_id"],
                    current["instance_id"],
                    current["parent_instance_id"],
                    "RETIRED",
                    {"checkpoint": body},
                )
        raw = (canonical(body) + "\n").encode()
        publish_once(checkpoint, raw)
    return {
        "checkpoint_sha256": sha256(raw).hexdigest(),
        "source_instance_id": body["source_instance_id"],
    }


def activate(destination, checkpoint, expected_sha, *, operator):
    """Activate only the one exact restored child claimed in external custody."""
    destination = custody.private_root(destination)
    checkpoint = checkpoint_path(checkpoint, destination)
    operator = identifier(operator)
    if not checkpoint.is_file():
        raise ControlError(
            "latest trusted checkpoint is unavailable; restore remains isolated"
        )
    raw = checkpoint.read_bytes()
    if not expected_sha or sha256(raw).hexdigest() != expected_sha:
        raise ControlError("latest trusted checkpoint digest does not match")
    handoff = json.loads(raw)
    if (
        handoff.get("version") != 1
        or handoff.get("namespace") != "test"
        or (
            handoff.get("checkpoint_path") != str(checkpoint)
            or handoff.get("operator") != operator
        )
    ):
        raise ControlError(
            "checkpoint is not authorized at this custody location for this operator"
        )
    db_path = destination / "ledger.sqlite3"
    with offline_broker(destination), ledger.transaction(db_path) as db:
        require_test(db)
        current = ledger.instance(db)
        if (
            current["status"] == "ACTIVE"
            and current["detail"].get("checkpoint_sha256") == expected_sha
        ):
            ledger.require_active(db, db_path)
            return {"instance_id": current["instance_id"], "status": "ACTIVE"}
        if (
            current["status"] != "QUARANTINED"
            or current["parent_instance_id"] != handoff["source_instance_id"]
            or current["lineage_id"] != handoff["lineage_id"]
            or "backup_manifest_sha256" not in current["detail"]
        ):
            raise ControlError(
                "restored instance does not descend from the retired source"
            )
        if snapshot(db, destination) != handoff["business_state"]:
            raise ControlError(
                "restored business state differs from the latest trusted checkpoint"
            )
        parent = db.execute(
            "SELECT status,detail FROM instance_events WHERE instance_id=? ORDER BY seq DESC LIMIT 1",
            (current["parent_instance_id"],),
        ).fetchone()
        if (
            not parent
            or parent["status"] != "RETIRED"
            or (json.loads(parent["detail"]).get("checkpoint") != handoff)
        ):
            raise ControlError(
                "backup lacks the source retirement record for this handoff"
            )
        claim = {
            "instance_id": current["instance_id"],
            "binding": ledger.binding(db_path),
            "checkpoint_sha256": expected_sha,
        }
        claim_path = checkpoint.with_suffix(checkpoint.suffix + ".claim")
        publish_once(claim_path, (canonical(claim) + "\n").encode())
        ledger.add_instance_event(
            db,
            current["lineage_id"],
            current["instance_id"],
            current["parent_instance_id"],
            "ACTIVE",
            {**claim, "operator": operator, "operator_uid": os.getuid()},
        )
    return {"instance_id": current["instance_id"], "status": "ACTIVE"}
