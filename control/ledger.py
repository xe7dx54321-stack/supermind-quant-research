"""Append-only SQLite ledger with transactional, cross-process budget accounting."""

from contextlib import contextmanager
from pathlib import Path
import json
import os
import sqlite3
import uuid

from control.canonical import ControlError, canonical, digest, now

MIGRATIONS = Path(__file__).with_name("migrations")
SCHEMA_VERSION = 2
GENESIS = "0" * 64
V2_TABLES = ("instance_events", "qualification_events", "qualification_components")


def connect(path, *, allow_legacy=False):
    path = Path(path)
    if not path.is_file():
        raise ControlError("ledger has not been provisioned")
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA busy_timeout=10000")
    versions = {1, SCHEMA_VERSION} if allow_legacy else {SCHEMA_VERSION}
    if db.execute("PRAGMA user_version").fetchone()[0] not in versions:
        db.close()
        raise ControlError(
            "unsupported ledger version; run migration under broker custody"
        )
    return db


def initialize(path, namespace, actors):
    path = Path(path)
    if namespace not in {"test", "production"}:
        raise ControlError("invalid namespace")
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    os.close(fd)
    db = sqlite3.connect(path, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        sql = "\n".join(
            (MIGRATIONS / f"{version:03}.sql").read_text() for version in (1, 2)
        )
        db.executescript("BEGIN IMMEDIATE;\n" + sql)
        db.executemany("INSERT INTO actors VALUES (?, ?, ?)", actors)
        db.execute("INSERT INTO metadata VALUES ('namespace', ?)", (namespace,))
        tables = [
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        append_only(db, tables)
        instance_id = uuid.uuid4().hex
        add_instance_event(
            db, instance_id, instance_id, None, "ACTIVE", {"binding": binding(path)}
        )
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def append_only(db, tables):
    for table in tables:
        for op in ("UPDATE", "DELETE"):
            db.execute(
                f"CREATE TRIGGER immutable_{table}_{op.lower()} BEFORE {op} ON {table} "
                "BEGIN SELECT RAISE(ABORT, 'append-only table'); END"
            )


def migrate(path):
    """A V1 database has no trustworthy instance provenance, so upgrade into quarantine."""
    with transaction(path, allow_legacy=True) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == SCHEMA_VERSION:
            return False
        # Each entry in 002.sql is a single DDL statement. Keep the version check and DDL in one transaction.
        for statement in (MIGRATIONS / "002.sql").read_text().split(";"):
            if statement.strip():
                db.execute(statement)
        append_only(db, V2_TABLES)
        instance_id = uuid.uuid4().hex
        add_instance_event(
            db, instance_id, instance_id, None, "QUARANTINED", {"legacy_schema": 1}
        )
        db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        return True


@contextmanager
def transaction(path, *, write=True, allow_legacy=False):
    db = connect(path, allow_legacy=allow_legacy)
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def binding(path):
    path = Path(path).resolve()
    info = path.stat()
    return {"path": str(path), "device": info.st_dev, "inode": info.st_ino}


def instance(db):
    row = db.execute(
        "SELECT * FROM instance_events ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise ControlError("ledger instance has no custody provenance")
    return dict(row) | {"detail": json.loads(row["detail"])}


def add_instance_event(db, lineage, instance_id, parent, status, detail):
    db.execute(
        "INSERT INTO instance_events(lineage_id,instance_id,parent_instance_id,status,detail,at) "
        "VALUES(?,?,?,?,?,?)",
        (lineage, instance_id, parent, status, canonical(detail), now()),
    )


def operating_status(current, path):
    if current["status"] == "ACTIVE" and current["detail"].get("binding") != binding(
        path
    ):
        return "QUARANTINED"
    return current["status"]


def require_active(db, path):
    current = instance(db)
    if operating_status(current, path) != "ACTIVE":
        raise ControlError(
            "ledger instance is isolated or retired; an active custody binding is required"
        )
    return current


def event(db, actor, action, entity, payload):
    prev = db.execute(
        "SELECT seq,sha256 FROM events ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    seq, previous = (prev["seq"] + 1, prev["sha256"]) if prev else (1, GENESIS)
    at, body = now(), canonical(payload)
    fingerprint = digest([seq, at, actor, action, entity, body, previous])
    db.execute(
        "INSERT INTO events VALUES (?,?,?,?,?,?,?,?)",
        (seq, at, actor, action, entity, body, previous, fingerprint),
    )
    return seq, fingerprint


def verify_chain(db):
    previous, last_seq = GENESIS, 0
    for row in db.execute("SELECT * FROM events ORDER BY seq"):
        data = [
            row[k]
            for k in ("seq", "at", "actor", "action", "entity", "payload", "prev_sha")
        ]
        if (
            row["seq"] != last_seq + 1
            or row["prev_sha"] != previous
            or row["sha256"] != digest(data)
        ):
            raise ControlError("governance event chain does not match")
        previous, last_seq = row["sha256"], row["seq"]
    return {"seq": last_seq, "sha256": previous}


def state(db, object_type, object_id):
    row = db.execute(
        "SELECT next FROM state_transitions WHERE object_type=? AND object_id=? ORDER BY seq DESC LIMIT 1",
        (object_type, object_id),
    ).fetchone()
    return row[0] if row else None


def transition(db, actor, object_type, object_id, previous, target, reason):
    if state(db, object_type, object_id) != previous:
        raise ControlError(f"transition requires {previous}")
    db.execute(
        "INSERT INTO state_transitions(object_type,object_id,previous,next,actor,at,reason) VALUES(?,?,?,?,?,?,?)",
        (object_type, object_id, previous, target, actor, now(), reason),
    )
    event(
        db,
        actor,
        "STATE_TRANSITION",
        object_id,
        dict(type=object_type, previous=previous, next=target, reason=reason),
    )


def row(db, table, key):
    # Table names are only passed by internal call sites.
    result = db.execute(f"SELECT * FROM {table} WHERE id=?", (key,)).fetchone()
    if result is None:
        raise ControlError(f"missing {table} record")
    return result


def record(db, key, *kinds, task_id=None):
    result = row(db, "records", key)
    if (kinds and result["kind"] not in kinds) or (
        task_id is not None and result["task_id"] != task_id
    ):
        raise ControlError("kind or task does not match")
    return result, json.loads(result["body"])


def resource_state(db, task_id, key, *, optional=False):
    limit = db.execute(
        "SELECT new_limit FROM limits WHERE task_id=? AND resource=? ORDER BY seq DESC LIMIT 1",
        (task_id, key),
    ).fetchone()
    if limit is None and not optional:
        raise ControlError(f"undeclared budget resource: {key}")
    reserved, used = db.execute(
        "SELECT COALESCE(SUM(reserved_delta),0),COALESCE(SUM(used_delta),0) "
        "FROM budget_events WHERE task_id=? AND resource=?",
        (task_id, key),
    ).fetchone()
    return {
        "limit": limit[0] if limit else None,
        "reserved": reserved,
        "used": used,
        "remaining": limit[0] - reserved - used if limit else None,
    }


def post_budget(db, task_id, attempt_id, key, reserved, used, operation, reason):
    db.execute(
        "INSERT INTO budget_events(task_id,attempt_id,resource,reserved_delta,used_delta,event,reason,at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (task_id, attempt_id, key, reserved, used, operation, reason, now()),
    )
