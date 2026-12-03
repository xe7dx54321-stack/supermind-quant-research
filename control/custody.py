"""Sealed backup, detached checkpoint, and fresh-directory restoration."""

from hashlib import sha256
from pathlib import Path
import json
import os
import shutil
import sqlite3
import tempfile
import uuid

from control import ledger, store
from control.canonical import ControlError, canonical, digest, file_digest, now


def private_root(path):
    root = Path(path).resolve()
    stat = root.stat()
    if not root.is_dir() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise ControlError("custody requires an owner-only broker directory")
    return root


def audit_db(path, objects):
    with ledger.transaction(path, write=False, allow_legacy=True) as db:
        return verify_contents(db, objects)


def verify_contents(db, objects):
    if (
        db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ControlError("SQLite integrity or foreign keys invalid")
    head = ledger.verify_chain(db)
    for table, body in (("tasks", "payload"), ("records", "body")):
        for record in db.execute(f"SELECT {body},sha256 FROM {table}"):
            if digest(json.loads(record[0])) != record[1]:
                raise ControlError("immutable record content hash mismatch")
    blobs = {
        r["sha256"]: r["size"]
        for r in db.execute("SELECT DISTINCT sha256,size FROM artifacts")
    }
    for sha, size in blobs.items():
        store.verify(objects, sha, size)
    return head, blobs


def publish(staging, destination):
    # Reserve this directory name exclusively before replacing our own empty reservation.
    destination.mkdir(mode=0o700)
    try:
        os.rename(staging, destination)
    except OSError:
        destination.rmdir()
        raise


def backup(source, destination):
    source = private_root(source)
    destination = Path(destination).resolve()
    if (
        destination.exists()
        or destination.is_relative_to(source)
        or source.is_relative_to(destination)
    ):
        raise ControlError("backup needs a new destination outside the live store")
    staging = Path(tempfile.mkdtemp(prefix=".phase05-backup-", dir=destination.parent))
    try:
        data = staging / "ledger.sqlite3"
        source_db = ledger.connect(source / "ledger.sqlite3", allow_legacy=True)
        dest_db = sqlite3.connect(data)
        try:
            source_db.backup(dest_db)
        finally:
            dest_db.close()
            source_db.close()
        data.chmod(0o600)
        head, blobs = audit_db(data, source / "objects")
        for sha, size in blobs.items():
            raw = store.verify(source / "objects", sha, size).read_bytes()
            if store.put(staging / "objects", raw) != sha:
                raise ControlError("source object changed during copy")
        (staging / "objects").mkdir(mode=0o700, exist_ok=True)
        manifest = {
            "version": "1.0",
            "created_at": now(),
            "db_sha256": file_digest(data),
            "head": head,
            "blobs": blobs,
        }
        metadata = staging / "backup_manifest.json"
        metadata.write_text(canonical(manifest) + "\n", encoding="utf-8")
        metadata.chmod(0o400)
        checkpoint = detached_checkpoint(staging)
        publish(staging, destination)
        return checkpoint
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def detached_checkpoint(backup_root):
    root = Path(backup_root)
    meta = root / "backup_manifest.json"
    manifest = json.loads(meta.read_text())
    expected, blobs = audit_db(root / "ledger.sqlite3", root / "objects")
    if (
        file_digest(root / "ledger.sqlite3") != manifest["db_sha256"]
        or expected != manifest["head"]
        or blobs != manifest["blobs"]
    ):
        raise ControlError("backup manifest, event tail or object set mismatch")
    return {"manifest_sha256": file_digest(meta), "event_head": expected}


def restore(backup_root, destination, expected_manifest_sha):
    source = Path(backup_root).resolve()
    if (
        not expected_manifest_sha
        or not (source / "backup_manifest.json").is_file()
        or (file_digest(source / "backup_manifest.json") != expected_manifest_sha)
    ):
        raise ControlError("backup differs from the independently retained checkpoint")
    checked = detached_checkpoint(source)
    if checked["manifest_sha256"] != expected_manifest_sha:
        raise ControlError("backup manifest changed during verification")
    destination = Path(destination).resolve()
    if (
        destination.exists()
        or destination.is_relative_to(source)
        or source.is_relative_to(destination)
    ):
        raise ControlError("restore only into a new independent directory")
    staging = Path(tempfile.mkdtemp(prefix=".phase05-restore-", dir=destination.parent))
    try:
        shutil.copy2(source / "ledger.sqlite3", staging / "ledger.sqlite3")
        metadata = (source / "backup_manifest.json").read_bytes()
        if sha256(metadata).hexdigest() != expected_manifest_sha:
            raise ControlError("backup manifest changed during restore")
        manifest = json.loads(metadata)
        for sha, size in manifest["blobs"].items():
            raw = store.verify(source / "objects", sha, size).read_bytes()
            if store.put(staging / "objects", raw) != sha:
                raise ControlError("backup object changed during restore")
        (staging / "objects").mkdir(mode=0o700, exist_ok=True)
        if (
            audit_db(staging / "ledger.sqlite3", staging / "objects")[0]
            != checked["event_head"]
        ):
            raise ControlError("restored chain differs from checkpoint")
        if file_digest(staging / "ledger.sqlite3") != manifest["db_sha256"]:
            raise ControlError("restored SQLite file differs from checkpoint")
        data = staging / "ledger.sqlite3"
        ledger.migrate(data)
        with ledger.transaction(data) as db:
            parent = ledger.instance(db)
            ledger.add_instance_event(
                db,
                parent["lineage_id"],
                uuid.uuid4().hex,
                parent["instance_id"],
                "QUARANTINED",
                {"backup_manifest_sha256": expected_manifest_sha},
            )
        publish(staging, destination)
        return checked
    finally:
        if staging.exists():
            shutil.rmtree(staging)
