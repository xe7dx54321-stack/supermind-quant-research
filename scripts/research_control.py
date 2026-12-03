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

from control import custody, ledger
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
                service = Service(state)
                if service.namespace == "production":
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
        else:
            result = custody.restore(
                args.backup, args.state, args.expected_manifest_sha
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
