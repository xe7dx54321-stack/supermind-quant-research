#!/usr/bin/env python3
"""Report observed Phase 06 runtime, without making an authenticated provider call."""

from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from control.admission import PRODUCTION_RELEASED
from control.canonical import file_digest


def main():
    skill = json.loads((ROOT / "manifests/supermind_skill_manifest.json").read_text())
    client = json.loads((ROOT / "manifests/supermind_client_manifest.json").read_text())
    installed = ROOT / skill["path"]
    binary = Path(client["local_path"]).expanduser()
    checks = {
        name: (installed / name).is_file() and file_digest(installed / name) == expected
        for name, expected in skill["files_sha256"].items()
    }
    print(json.dumps({
        "scope": "LOCAL_READ_ONLY_NO_PROVIDER_CALL",
        "development_base": "b1fe871577b693dc151fe718e8447c664bba57af",
        "system": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "quickjs": version("quickjs"),
        "skill_version": skill["version"],
        "skill_files_expected": len(checks),
        "skill_files_matching": sum(checks.values()),
        "official_client_matches": (
            binary.is_file() and file_digest(binary) == client["vendor_distribution"]["sha256"]
        ),
        "official_client_version_status": client["semantic_version_status"],
        "credential_in_process": bool(os.environ.get("MGLLM_API_KEY")),
        "workspace_in_process": bool(os.environ.get("JUPYTER_WORKDIR")),
        "process_has_root_identity": os.geteuid() == 0,
        "production_release": PRODUCTION_RELEASED,
        "provider_permission_test": "NOT_RUN",
        "distinct_os_roles": "NOT_VERIFIED",
    }, indent=2))


if __name__ == "__main__":
    main()
