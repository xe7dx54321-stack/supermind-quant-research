"""Single locked SuperMind recipe. The caller cannot submit Python or arbitrary paths."""

import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

from control.canonical import ControlError, canonical, file_digest, identifier
from control.store import MAX_ARTIFACT_BYTES

ROOT = Path(__file__).resolve().parents[1]
FIXED = ROOT / "research/phase04"
SKILL = ROOT / "skills/official/supermind"
CA = Path("/etc/ssl/cert.pem")
EXPORTS = {"净值曲线.csv", "交易记录.csv", "日志.log", "回测报告.md", "回测报告.html"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def recipe_pin():
    plan = FIXED / "native_smoke_registration.json"
    code = FIXED / "phase04_native_smoke.py"
    archived = read_json(ROOT / "manifests/phase04_manifest.json")
    expected = {item["path"]: item["sha256"] for item in archived["files"]}
    for path in (plan, code):
        if file_digest(path) != expected.get(path.relative_to(ROOT).as_posix()):
            raise ControlError("fixed recipe files fail the phase 04 manifest")
    registration = read_json(plan)
    if file_digest(code) != registration["source_sha256"]:
        raise ControlError("fixed recipe source does not match its registration")
    return code, plan, registration


def pinned_environment(workspace):
    """Load the pinned official tools and the worker process credential."""
    entry = SKILL / "scripts/run.py"
    skill_manifest = read_json(ROOT / "manifests/supermind_skill_manifest.json")
    if not entry.is_file() or file_digest(entry) != skill_manifest["files_sha256"]["scripts/run.py"]:
        raise ControlError(
            "installed SuperMind entry differs from the pinned official Skill"
        )
    for name, expected in skill_manifest["files_sha256"].items():
        if not (SKILL / name).is_file() or file_digest(SKILL / name) != expected:
            raise ControlError(
                "official Skill custody differs from the distribution hashes"
            )
    binary_manifest = read_json(ROOT / "manifests/supermind_client_manifest.json")
    binary_root = Path.home() / ".supermind-mcp/bin"
    system = (sys.platform, platform.machine().lower())
    if system in {("darwin", "arm64"), ("darwin", "aarch64")}:
        client = binary_root / "macos/arm64/supermind-mci"
        expected = binary_manifest["vendor_distribution"]["sha256"]
        ca = CA
    elif system in {("linux", "x86_64"), ("linux", "amd64")}:
        client = binary_root / "linux/supermind-mci"
        expected = binary_manifest["linux_x86_64_distribution"]["sha256"]
        ca = Path("/etc/ssl/certs/ca-certificates.crt")
    else:
        raise ControlError("no pinned official SuperMind client for this platform")
    if not client.is_file() or not os.access(client, os.X_OK) or file_digest(client) != expected:
        raise ControlError("SuperMind client is absent or differs from its pinned distribution")
    secret = os.environ.get("MGLLM_API_KEY")
    if not secret or not ca.is_file():
        raise ControlError("private worker credential and trusted CA not available")
    env = {
        key: os.environ[key]
        for key in ("HOME", "PATH", "LANG", "LC_ALL", "HTTPS_PROXY", "https_proxy",
                    "HTTP_PROXY", "http_proxy", "WSS_PROXY", "wss_proxy", "NO_PROXY", "no_proxy")
        if key in os.environ
    }
    env.update(
        MGLLM_API_KEY=secret,
        SSL_CERT_FILE=str(ca),
        LUMI_SUPERMIND_MCI_ROOT=str(binary_root),
        JUPYTER_WORKDIR=workspace,
    )
    return entry, env


def run_native(state_root, attempt_id, reserved):
    """Return uncertainty with receipts when the official provider meter is incomplete."""
    code, _, registration = recipe_pin()
    entry, env = pinned_environment(f"mcp/supermind_autonomous_research_phase05/{attempt_id}")
    job = Path(state_root) / "native-spool"
    job.mkdir(mode=0o700, exist_ok=True)
    output = job / identifier(attempt_id)
    output.mkdir(mode=0o700)
    params = registration["parameters"]
    snippet = (
        "from mindgo_api import get_shared_api\n"
        'api = get_shared_api("mgwrap.run_research_strategy_v1_2")\n'
        f"api.run_research_strategy({code.name!r}, **{params!r})"
    )
    commands = [
        ["sync-files", "--local-path", str(code)],
        [
            "execute",
            "--task-name",
            output.name,
            "--code",
            snippet,
            "--local-path",
            str(output),
            "--auto-download",
            "--wait",
            "0",
        ],
    ]
    start = time.monotonic()
    transcripts = {}
    provider_id = None
    calls = 0
    execution = "UNKNOWN"
    for name, args in zip(("sync", "execute"), commands):
        remaining = reserved["compute_seconds"] - (time.monotonic() - start)
        if remaining < 2:
            break
        if name == "execute":
            # The official worker can outlive the foreground observation window.
            args = [*args[:-1], str(min(90, int(remaining) - 1))]
        try:
            calls += 1
            completed = subprocess.run(
                [sys.executable, str(entry), *args],
                cwd=ROOT,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=remaining,
                check=False,
            )
            output_bytes = completed.stdout
        except subprocess.TimeoutExpired as exc:
            output_bytes = exc.output or b""
            completed = None
        text = output_bytes.decode("utf-8", errors="replace")
        found = re.search(r"回测 ID[：:]\s*([a-f0-9]+)", text)
        if found:
            provider_id = "sm-" + found.group(1)
        sanitized = re.sub(
            r'https?://[^\s"<>]+', "[URL REDACTED]", text.replace(secret, "[REDACTED]")
        )
        transcripts[name + ".txt"] = sanitized.encode()[:MAX_ARTIFACT_BYTES]
        if completed is None or completed.returncode:
            break
    deferred = []
    for path in sorted(output.rglob("*")):
        if path.name in EXPORTS and path.is_file() and not path.is_symlink():
            if (
                0 < path.stat().st_size <= MAX_ARTIFACT_BYTES
                and path.name not in transcripts
            ):
                raw = path.read_bytes()
                if secret.encode() not in raw and len(raw) <= MAX_ARTIFACT_BYTES:
                    transcripts[path.name] = raw
                    if path.name == "回测报告.md":
                        report_id = re.search(
                            rb"\bID[^a-f0-9\r\n]*([a-f0-9]{15,})", raw
                        )
                        if report_id:
                            provider_id = provider_id or "sm-" + report_id.group(
                                1
                            ).decode("ascii")
                    continue
            deferred.append(path.name)
    transcripts["capture.json"] = canonical(
        {
            "attempt_id": attempt_id,
            "provider_run_id": provider_id,
            "captured": sorted(transcripts),
            "deferred": deferred,
            "missing": sorted(EXPORTS - transcripts.keys()),
        }
    ).encode()
    # Official API does not expose exact compute/data meters; retain the remote result and settle via custody.
    amounts = {
        **reserved,
        "remote_runs": calls,
        "backtests": int(calls == 2),
        "fees_minor": 0,
        "compute_seconds": max(1, math.ceil(time.monotonic() - start)),
        "storage_bytes": sum(map(len, transcripts.values())),
    }
    return execution, provider_id, transcripts, amounts
