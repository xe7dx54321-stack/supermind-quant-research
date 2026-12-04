"""Broker adapter for limited real development runs using the official client."""

from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from control import ledger, store
from control.canonical import ControlError, canonical, digest, file_digest, identifier
from control.dynamic import read_object
from control.remote import EXPORTS, ROOT, pinned_environment

RECIPE = "SUPERMIND_DEVELOPMENT"
SCOPE = "supermind-real-development"
ACTION = "EXECUTE_SUPERMIND_DEVELOPMENT"
KINDS = {"research", "backtest"}
OUTPUT_NAME = re.compile(r"[a-z][a-z0-9_-]{0,40}\.(?:csv|json|txt)")


def workspace_name(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"mcp/supermind_autonomous_research_phase06_[a-z][a-z0-9_]{1,39}", value
    ):
        raise ControlError("provide a dedicated Phase 06 technical development workspace")
    return value


def manifest(service, db, actor, task_id, sample_id, experiments, reserved):
    if service.namespace != "test" or service.supermind_development_workspace is None:
        raise ControlError("real development requires an explicitly enabled test broker")
    auth = service.permitted(db, actor, task_id, ACTION, SCOPE)
    sample = ledger.row(db, "samples", sample_id)
    if (
        sample["task_id"] != task_id
        or sample["kind"] != "DEVELOPMENT"
        or not sample["dataset_identity"].startswith("supermind-")
    ):
        raise ControlError("real development needs a registered SuperMind development window")
    if db.execute(
        "SELECT 1 FROM samples WHERE kind='FINAL_TEST' AND "
        "(task_id=? OR (dataset_identity=? AND start_date<=? AND end_date>=?))",
        (task_id, sample["dataset_identity"], sample["end_date"], sample["start_date"]),
    ).fetchone():
        raise ControlError("development task or window conflicts with a final sample")
    scope_item, scope_bytes = read_object(service, db, sample["artifact_id"], task_id)
    if (
        scope_item["visibility"] != "CONTROL"
        or ledger.row(db, "actors", scope_item["owner"])["role"] != "COMMANDER"
    ):
        raise ControlError("development scope requires commander custody")
    scope = json.loads(scope_bytes)
    if (
        not isinstance(scope, dict)
        or set(scope) != {"dataset_identity", "window", "symbols"}
        or scope["dataset_identity"] != sample["dataset_identity"]
        or scope["window"] != {"start": sample["start_date"], "end": sample["end_date"]}
        or not isinstance(scope["symbols"], list)
        or not 1 <= len(scope["symbols"]) <= 20
        or any(not isinstance(s, str) or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", s) for s in scope["symbols"])
        or len(set(scope["symbols"])) != len(scope["symbols"])
    ):
        raise ControlError("invalid bounded real-development scope")
    if len(experiments) != 1:
        raise ControlError("submit each real remote evaluation separately")
    experiment = experiments[0]
    record, spec = ledger.record(db, experiment, "experiment", task_id=task_id)
    if spec["schema_version"] != "1.1" or spec["sample"] != {
        "purpose": "DEVELOPMENT", "version": sample["version"], "window": scope["window"],
    }:
        raise ControlError("experiment must bind the exact authorized development window")
    objects = {}
    for purpose in ("code", "config"):
        item = db.execute(
            "SELECT id FROM artifacts WHERE task_id=? AND owner=? AND visibility='RESEARCH' "
            "AND purpose=? AND sha256=? ORDER BY id LIMIT 1",
            (task_id, actor["id"], purpose, spec[f"{purpose}_version"]),
        ).fetchone()
        if not item:
            raise ControlError("upload code and configuration before reserving")
        ref, raw = read_object(service, db, item["id"], task_id)
        objects[purpose] = {"id": ref["id"], "sha256": ref["sha256"]}
        if purpose == "code":
            # Syntax validation only. The provider workspace is not a Python sandbox.
            try:
                compile(raw.decode("utf-8"), "<research source>", "exec")
            except (SyntaxError, ValueError):
                raise ControlError("code must be valid UTF-8 Python") from None
        else:
            config = json.loads(raw)
    if not isinstance(config, dict) or set(config) != {"kind", "outputs", "parameters"}:
        raise ControlError("declare run kind, outputs and parameters")
    kind, outputs, params = config["kind"], config["outputs"], config["parameters"]
    if kind not in KINDS or not isinstance(outputs, list) or not isinstance(params, dict):
        raise ControlError("invalid real development run options")
    if (
        len(outputs) > 3
        or any(not isinstance(n, str) or not OUTPUT_NAME.fullmatch(n) for n in outputs)
        or len(set(outputs)) != len(outputs)
    ):
        raise ControlError("use at most three distinct plain result filenames")
    if kind == "backtest":
        capital = json.loads(ledger.row(db, "tasks", task_id)["payload"])["capital"]
        if outputs or set(params) != {"start_date", "end_date", "capital_base", "frequency", "stock_market"}:
            raise ControlError("use the fixed native parameter contract and standard exports")
        start, end = scope["window"]["start"], scope["window"]["end"]
        if (
            params["start_date"] != start or params["end_date"] != end
            or date.fromisoformat(end) <= date.fromisoformat(start)
            or params["frequency"] != "DAILY" or params["stock_market"] != "STOCK"
        ):
            raise ControlError("native technical backtest exceeds its development mandate")
        capital_base = params["capital_base"]
        if type(capital_base) is not int or capital_base <= 0:
            raise ControlError("native simulated capital must be a positive whole CNY amount")
        if capital["currency"] != "CNY" or capital_base != capital["amount"]:
            raise ControlError("native simulated capital differs from the authorized task capital")
    calls = 2 if kind == "backtest" else 1 + len(outputs)
    if (
        reserved["remote_runs"] < calls or reserved["backtests"] != int(kind == "backtest")
        or reserved["compute_seconds"] < 15 or reserved["data_units"] < 1
        or reserved["storage_bytes"] < 65536 or reserved["fees_minor"] != 0
    ):
        raise ControlError("reserve the complete zero-fee development request")
    return {
        "task_id": task_id, "authorization_id": auth["id"], "sample_id": sample_id,
        "scope_sha256": scope_item["sha256"], "scope": scope, "experiment": experiment,
        "experiment_sha256": record["sha256"], "workspace": service.supermind_development_workspace,
        "objects": objects, "config": config, "adapter_sha256": file_digest(__file__),
        "search_coverage": "DECLARED_ONLY", "provider_isolation": "UNVERIFIED",
    }


def load_job(service, db, actor, attempt, reserved):
    entry = db.execute(
        "SELECT payload FROM events WHERE entity=? AND action='SUPERMIND_DEVELOPMENT_MANIFEST'",
        (attempt["id"],),
    ).fetchone()
    if not entry:
        raise ControlError("real attempt lacks a development manifest")
    locked = json.loads(entry["payload"])
    if locked != manifest(
        service, db, actor, attempt["task_id"], locked["sample_id"],
        [locked["experiment"]], reserved,
    ):
        raise ControlError("real development manifest changed before dispatch")
    _, code = read_object(service, db, locked["objects"]["code"]["id"], attempt["task_id"])
    entry, env = pinned_environment(f'{locked["workspace"]}/{attempt["id"]}')
    return locked, code, entry, env


def provider_payload(transcript):
    start = transcript.find("supermind-mci 输出开始")
    end = transcript.find("supermind-mci 输出结束", start + 1)
    if start < 0 or end < 0:
        return None
    decoder = json.JSONDecoder()
    for match in re.finditer(r"(?m)^\{", transcript[start:end]):
        try:
            row, _ = decoder.raw_decode(transcript[start + match.start():end])
        except ValueError:
            continue
        if isinstance(row, dict) and ("stdout" in row or "error" in row):
            return row
    return None


def run(state_root, attempt_id, reserved, job):
    locked, code, entry, env = job
    attempt_id = identifier(attempt_id)
    spool = Path(state_root) / "supermind-development-spool"
    spool.mkdir(mode=0o700, exist_ok=True)
    output = spool / attempt_id
    output.mkdir(mode=0o700)
    artifacts = {}
    command_facts = []
    observed_id = None
    execution = "UNKNOWN"
    exports = set()
    secret = env["MGLLM_API_KEY"].encode()
    started = time.monotonic()
    config = locked["config"]
    scope = locked["scope"]

    def invoke(phase, args, *, execute=False):
        remaining = reserved["compute_seconds"] - (time.monotonic() - started)
        if remaining < 4:
            return False, ""
        if execute:
            args += ["--wait", str(min(90, int(remaining) - 2))]
        try:
            completed = subprocess.run(
                [sys.executable, str(entry), *args], cwd=ROOT, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=remaining, check=False,
            )
            raw, rc = completed.stdout, completed.returncode
        except subprocess.TimeoutExpired as exc:
            raw, rc = exc.output or b"", None
        except OSError:
            raw, rc = b"", None
        clean = raw.replace(secret, b"[REDACTED]").decode("utf-8", errors="replace")
        clean = re.sub(r'https?://[^\s"<>]+', "[URL REDACTED]", clean)
        if clean:
            artifacts[phase + ".txt"] = clean.encode()[: min(65536, reserved["storage_bytes"] // 8)]
        command_facts.append({"phase": phase, "subcommand": args[0], "exit_code": rc})
        return rc == 0, clean

    if config["kind"] == "backtest":
        source = output / "strategy.py"
        source.write_bytes(code)
        ready, _ = invoke("sync", ["sync-files", "--local-path", str(source)])
        snippet = (
            "from mindgo_api import get_shared_api\n"
            'api = get_shared_api("mgwrap.run_research_strategy_v1_2")\n'
            f'api.run_research_strategy("strategy.py", **{config["parameters"]!r})'
        )
        auto_download = ["--auto-download"]
    else:
        ready, auto_download = True, []
        # The preamble carries the registered declaration into ordinary Python.
        snippet = (
            f'SM_DEVELOPMENT_SCOPE = {scope!r}\n'
            f'SM_RESEARCH_PARAMETERS = {config["parameters"]!r}\n'
            + code.decode() + f'\nprint("SM06_END_{attempt_id}")'
        )
    if ready:
        ok, transcript = invoke(
            "execute", ["execute", "--task-name", attempt_id, "--code", snippet,
                        "--local-path", str(output), *auto_download], execute=True,
        )
        envelope = provider_payload(transcript)
        finished = (
            ok and envelope is not None and envelope.get("stdout") is not None
            and not envelope.get("error") and "execute-temp 已完成" in transcript
        )
        if config["kind"] == "backtest":
            hit = re.search(r"回测 ID[：:]\s*([a-f0-9]{15,})", transcript)
            if hit:
                observed_id = "sm-" + hit.group(1)
            exports = EXPORTS
        elif (
            envelope and envelope.get("stdout") is not None and envelope.get("error")
            and "execute-temp 已完成" in transcript
        ):
            execution = "FAILED"
        elif finished and f"SM06_END_{attempt_id}" in str(envelope["stdout"]):
            execution = "COMPLETED"
            exports = set(config["outputs"])
            for index, name in enumerate(sorted(exports)):
                invoke(
                    f"download-{index}", ["download-files", "--remote-path",
                    f'{env["JUPYTER_WORKDIR"]}/{name}', "--local-path", str(output)],
                )
    retained = sum(map(len, artifacts.values()))
    ambiguous = set()
    for path in sorted(output.rglob("*")):
        if path.name not in exports or path.is_symlink() or not path.is_file():
            continue
        if not 0 < path.stat().st_size <= min(reserved["storage_bytes"] - retained - 4096, store.MAX_ARTIFACT_BYTES):
            continue
        raw = path.read_bytes()
        if secret in raw:
            continue
        if path.name in artifacts:
            retained -= len(artifacts.pop(path.name))
            ambiguous.add(path.name)
        if path.name not in ambiguous:
            artifacts[path.name] = raw
            retained += len(raw)
    if config["kind"] == "backtest" and ready and finished and observed_id and {
        "回测报告.md", "净值曲线.csv", "交易记录.csv"
    }.issubset(artifacts):
        if observed_id.removeprefix("sm-").encode() in artifacts["回测报告.md"]:
            execution = "COMPLETED"
    artifacts["capture.json"] = canonical({
        "attempt_id": attempt_id, "manifest_sha256": digest(locked),
        "source_sha256": locked["objects"]["code"]["sha256"], "commands": command_facts,
        "provider_run_id": observed_id, "observed_execution": execution,
        "observed_local_seconds": round(time.monotonic() - started, 3),
        "provider_usage": "UNKNOWN", "provider_fee": "UNVERIFIED",
        "captured": sorted(artifacts), "missing": sorted(exports - artifacts.keys()),
        "namespace": "REAL_DEVELOPMENT_TECHNICAL",
    }).encode()
    # The official client does not supply authoritative usage for these calls.
    return "UNKNOWN", observed_id, artifacts, reserved
