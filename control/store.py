"""Broker-owned content-addressed object store."""

from hashlib import sha256
from pathlib import Path
import os
import tempfile

from control.canonical import ControlError, file_digest

MAX_ARTIFACT_BYTES = 8 * 1024 * 1024


def path_for(root, code):
    if (
        not isinstance(code, str)
        or len(code) != 64
        or any(c not in "0123456789abcdef" for c in code)
    ):
        raise ControlError("invalid object digest")
    return Path(root) / code[:2] / code


def put(root, data, *, limit=MAX_ARTIFACT_BYTES):
    if not isinstance(data, bytes) or not data or len(data) > limit:
        raise ControlError("artifact exceeds bounded transfer or is empty")
    code = sha256(data).hexdigest()
    target = path_for(root, code)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not target.exists():
        fd, name = tempfile.mkstemp(dir=target.parent, prefix=".staged-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(name, 0o400)
            try:
                os.link(name, target)
            except FileExistsError:
                pass
        finally:
            os.unlink(name)
    if not target.is_file() or target.is_symlink() or file_digest(target) != code:
        raise ControlError("object store content does not match its digest")
    return code


def verify(root, code, size):
    target = path_for(root, code)
    if not target.is_file() or target.is_symlink():
        raise ControlError("artifact bytes unavailable")
    if target.stat().st_size != size or file_digest(target) != code:
        raise ControlError("artifact content hash mismatch")
    return target
