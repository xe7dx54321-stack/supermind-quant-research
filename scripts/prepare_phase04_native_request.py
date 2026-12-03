#!/usr/bin/env python3
"""Bind an official phase 04 native export to the frozen technical run."""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from audit.adapters.evidence import file_hash


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native_export", type=Path, help="Official native download directory inside the project.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--verify-original", action="store_true",
        help="Compare all original file digests, run ID and registered inputs to the Phase 04 manifest.",
    )
    args = parser.parse_args()
    native = args.native_export.resolve()
    paths = {
        "registration": ROOT / "research/phase04/native_smoke_registration.json",
        "source": ROOT / "research/phase04/phase04_native_smoke.py",
        "jobs": ROOT / "research/phase04/native_smoke_jobs.json",
        **{key: native / name for key, name in {
            "native_nav": "净值曲线.csv", "native_trades": "交易记录.csv", "native_log": "日志.log",
            "native_report": "回测报告.md", "native_html": "回测报告.html",
        }.items()},
    }
    try:
        files = [{"id": key, "path": path.resolve().relative_to(ROOT).as_posix(), "sha256": file_hash(path)}
                 for key, path in paths.items()]
        run_id = re.search(r"回测 ID：([0-9a-f]+)", paths["native_report"].read_text(encoding="utf-8-sig"))
        if not run_id:
            parser.error("official report has no native run ID")
        if args.verify_original:
            manifest = json.loads((ROOT / "manifests/phase04_manifest.json").read_text(encoding="utf-8"))
            locked = manifest["native_run"]
            raw = {
                Path(item["path"]).name: item["sha256"] for item in locked["raw_files_local_only"]
            }
            tracked = {item["path"]: item["sha256"] for item in manifest["files"]}
            if run_id.group(1) != locked["id"] or any(
                item["sha256"] != (
                    raw.get(Path(item["path"]).name)
                    if item["id"].startswith("native_") else tracked.get(item["path"])
                )
                for item in files
            ):
                parser.error("native run ID, original SHA256 or registered input does not match Phase 04")
        data = dict(schema_version="1.0",mode="TECHNICAL_SMOKE",policy_version="1.0",files=files,
                    jobs_id="jobs",registration_id="registration",source_id="source",native_backtest_id=run_id.group(1))
        with args.output.open("x",encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except (OSError, ValueError) as exc:
        parser.error(f"cannot prepare the native request: {type(exc).__name__}")


if __name__ == "__main__":
    main()
