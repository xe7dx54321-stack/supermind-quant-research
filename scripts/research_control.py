#!/usr/bin/env python3
"""Provision the controlled ledger, run its local broker, or send a broker request."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import pwd
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from control import continuity, custody, ledger
from control.canonical import ControlError, identifier
from control.service import Service
from control.socket_server import Broker, request


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def provision(root, namespace, profile):
    actors = []
    for name, definition in profile.items():
        identifier(name)
        uid, role = definition["uid"], definition["role"]
        if (
            type(uid) is not int
            or uid < 1
            or role not in {"COMMANDER", "RESEARCH", "AUDIT"}
        ):
            raise ControlError("each peer requires a positive OS UID and a known role")
        if namespace == "production":
            if uid == os.getuid():
                raise ControlError("broker UID must differ from every caller")
            try:
                pwd.getpwuid(uid)
            except KeyError as exc:
                raise ControlError(
                    "production peer UID must be a real local identity"
                ) from exc
        actors.append((name, uid, role))
    if len({entry[1] for entry in actors}) != len(actors) or {
        entry[2] for entry in actors
    } != {"COMMANDER", "RESEARCH", "AUDIT"}:
        raise ControlError("provide distinct research, audit and commander peers")
    root.mkdir(mode=0o700, parents=False, exist_ok=False)
    (root / "objects").mkdir(mode=0o700)
    ledger.initialize(root / "ledger.sqlite3", namespace, actors)


def trusted_code():
    # The caller may connect to the socket, but cannot be allowed to edit what it executes.
    for path in [ROOT, *ROOT.parents]:
        stat = path.stat()
        if stat.st_uid not in {0, os.getuid()} or (
            stat.st_mode & 0o022 and not stat.st_mode & 0o1000
        ):
            raise ControlError(
                "production code ancestors must be protected by broker or root ownership"
            )
    paths = [
        ROOT / "control",
        ROOT / "scripts",
        ROOT / "config",
        ROOT / "schemas",
        ROOT / "manifests",
        ROOT / "research/phase04",
        ROOT / "skills/official/supermind",
    ]
    for directory in paths:
        for path in [directory, *directory.rglob("*")]:
            stat = path.stat()
            if (
                path.is_symlink()
                or stat.st_uid not in {0, os.getuid()}
                or stat.st_mode & 0o022
            ):
                raise ControlError(
                    "production broker checkout contains writable or untrusted dependencies"
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    init = modes.add_parser("init")
    init.add_argument("state", type=Path)
    init.add_argument("profile")
    init.add_argument("--namespace", choices=["test", "production"], required=True)
    serve = modes.add_parser("serve")
    serve.add_argument("state", type=Path)
    serve.add_argument("socket", type=Path)
    serve.add_argument("--supermind-development-workspace")
    call = modes.add_parser("call")
    call.add_argument("socket", type=Path)
    call.add_argument("operation")
    call.add_argument("arguments", help="JSON file containing operation parameters.")
    backup = modes.add_parser("backup")
    backup.add_argument("state", type=Path)
    backup.add_argument("directory", type=Path)
    verify = modes.add_parser("verify-backup")
    verify.add_argument("directory", type=Path)
    restore = modes.add_parser("restore")
    restore.add_argument("backup", type=Path)
    restore.add_argument("state", type=Path)
    restore.add_argument("expected_manifest_sha")
    migrate = modes.add_parser("migrate")
    migrate.add_argument("state", type=Path)
    seal = modes.add_parser("seal-handoff")
    seal.add_argument("state", type=Path)
    seal.add_argument("checkpoint", type=Path)
    seal.add_argument("--operator", required=True)
    seal.add_argument("--reason", required=True)
    activate = modes.add_parser("activate-restore")
    activate.add_argument("state", type=Path)
    activate.add_argument("checkpoint", type=Path)
    activate.add_argument("expected_checkpoint_sha")
    activate.add_argument("--operator", required=True)
    args = parser.parse_args()
    try:
        if args.mode == "init":
            provision(args.state, args.namespace, read(args.profile))
            result = {"namespace": args.namespace, "initialized": True}
        elif args.mode == "serve":
            state = custody.private_root(args.state)
            fd = os.open(state / ".broker.lock", os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                service = Service(state, supermind_development_workspace=args.supermind_development_workspace)
                if service.namespace == "production" or service.development_peer_boundary_ready:
                    trusted_code()
                with Broker(args.socket, service) as server:
                    server.serve_forever()
            finally:
                os.close(fd)
            return 0
        elif args.mode == "call":
            result = request(args.socket, args.operation, read(args.arguments))
        elif args.mode == "backup":
            result = custody.backup(args.state, args.directory)
        elif args.mode == "verify-backup":
            result = custody.detached_checkpoint(args.directory)
        elif args.mode == "restore":
            result = custody.restore(
                args.backup, args.state, args.expected_manifest_sha
            )
        elif args.mode == "migrate":
            state = custody.private_root(args.state)
            with continuity.offline_broker(state):
                migrated = ledger.migrate(state / "ledger.sqlite3")
            result = {"migrated": migrated}
        elif args.mode == "seal-handoff":
            result = continuity.seal(
                args.state, args.checkpoint, operator=args.operator, why=args.reason
            )
        else:
            result = continuity.activate(
                args.state,
                args.checkpoint,
                args.expected_checkpoint_sha,
                operator=args.operator,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except KeyboardInterrupt:
        return 0
    except (ControlError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
