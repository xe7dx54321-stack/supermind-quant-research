"""Local Unix socket interface. Role is resolved from kernel peer credentials."""

import ctypes
import json
import os
from pathlib import Path
import socket
import socketserver
import struct
import sys

from control.canonical import ControlError, canonical

MAX_MESSAGE = 12 * 1024 * 1024


def peer_uid(sock):
    if sys.platform.startswith("linux"):
        _, uid, _ = struct.unpack(
            "3i",
            sock.getsockopt(
                socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
            ),
        )
        return uid
    if sys.platform == "darwin":
        libc = ctypes.CDLL(None, use_errno=True)
        proc = libc.getpeereid
        proc.argtypes = (
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
        )
        proc.restype = ctypes.c_int
        uid, gid = ctypes.c_uint(), ctypes.c_uint()
        if proc(sock.fileno(), ctypes.byref(uid), ctypes.byref(gid)) != 0:
            raise ControlError("kernel peer credentials unavailable")
        return uid.value
    raise ControlError("supported peer credentials require macOS or Linux")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(15)
        try:
            uid = peer_uid(self.request)
            raw = self.rfile.readline(MAX_MESSAGE + 1)
            if not raw or len(raw) > MAX_MESSAGE or not raw.endswith(b"\n"):
                raise ControlError("request must fit one newline-delimited frame")
            message = json.loads(raw)
            if not isinstance(message, dict) or set(message) != {
                "operation",
                "arguments",
            }:
                raise ControlError(
                    "explicit operation and arguments required; identity comes from the socket"
                )
            if not isinstance(message["operation"], str) or not isinstance(
                message["arguments"], dict
            ):
                raise ControlError("malformed operation and arguments")
            result = self.server.service.call(
                uid, message["operation"], message["arguments"]
            )
            reply = {"ok": True, "result": result}
        except (ControlError, ValueError, OSError) as exc:
            reply = {
                "ok": False,
                "error": str(exc)
                if isinstance(exc, ControlError)
                else type(exc).__name__,
            }
        try:
            self.wfile.write((canonical(reply) + "\n").encode())
        except (BrokenPipeError, ConnectionResetError):
            pass


class Broker(socketserver.ThreadingUnixStreamServer):
    # A single worker configuration is provisioned by the operator; bounded DB transactions permit concurrent clients.
    daemon_threads = True

    def __init__(self, path, service):
        self.service = service
        self.path = Path(path).absolute()
        parent = self.path.parent
        if (
            not parent.is_dir()
            or parent.is_symlink()
            or parent.stat().st_uid != os.getuid()
            or parent.stat().st_mode & 0o022
            or self.path.exists()
            or self.path.is_symlink()
        ):
            raise ControlError("socket needs a fresh name in a broker-owned directory")
        super().__init__(str(self.path), Handler)
        shared_socket = service.namespace == "production" or getattr(
            service, "development_peer_boundary_ready", False
        )
        os.chmod(self.path, 0o666 if shared_socket else 0o600)

    def server_close(self):
        super().server_close()
        if self.path.is_socket():
            self.path.unlink()


def request(path, operation, arguments):
    payload = (
        canonical({"operation": operation, "arguments": arguments}) + "\n"
    ).encode()
    if len(payload) > MAX_MESSAGE:
        raise ControlError("request too large")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(1800)
        sock.connect(str(path))
        sock.sendall(payload)
        with sock.makefile("rb") as reader:
            reply = reader.readline(MAX_MESSAGE + 1)
    if not reply or len(reply) > MAX_MESSAGE:
        raise ControlError("broker response missing or too large")
    body = json.loads(reply)
    if not body["ok"]:
        raise ControlError(body["error"])
    return body["result"]
