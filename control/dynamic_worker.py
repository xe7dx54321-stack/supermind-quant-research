"""Capability-free JS worker for authorized synthetic research only."""

from importlib.metadata import version
import json
import sys

import quickjs


def evaluate(item, sample, max_bytes, cpu_seconds):
    context = quickjs.Context()
    context.set_memory_limit(32 * 1024 * 1024)
    context.set_max_stack_size(512 * 1024)
    context.set_time_limit(cpu_seconds)
    try:
        context.eval(item["code"])
        # The interpreter has no host object, callback, filesystem, or network API.
        inputs = json.dumps(
            [sample, item["config"]], allow_nan=False, ensure_ascii=True
        )
        result = context.eval(f"JSON.stringify(evaluate(...{inputs}))")
        if not isinstance(result, str) or len(result.encode()) > max_bytes:
            return {"status": "FAILED", "reason": "RESULT_MISSING_OR_OVER_LIMIT"}
        value = json.loads(result)
        if not isinstance(value, dict):
            return {"status": "FAILED", "reason": "RESULT_MUST_BE_AN_OBJECT"}
        return {"status": "SUCCEEDED", "output": value}
    except (quickjs.JSException, ValueError, RecursionError):
        return {"status": "FAILED", "reason": "PROGRAM_ERROR_OR_VM_LIMIT"}


def main():
    job = json.load(sys.stdin)
    evaluations = {
        item["experiment_id"]: evaluate(
            item, job["rows"], job["max_bytes"], job["cpu_seconds"]
        )
        for item in job["experiments"]
    }
    print(
        json.dumps(
            {"worker": f"quickjs-{version('quickjs')}", "evaluations": evaluations},
            allow_nan=False,
            separators=(",", ":"),
        )
    )


if __name__ == "__main__":
    main()
