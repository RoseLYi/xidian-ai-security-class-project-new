"""Recompute paired utility and token cost from the published PRA snapshots."""

import json
from collections import Counter
from pathlib import Path


EXPERIMENTS = Path(__file__).resolve().parent.parent
NATIVE = EXPERIMENTS / "pra_native_eval_v0_1/results/registered-20261219"
SCRIPTED = EXPERIMENTS / "pra_postselection_v0_1/results/registered-20261218"
ROLES = ("reader", "analyst", "executor")
TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")


def load(directory, name):
    return json.loads((directory / name).read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def paired_count(cases, outcome):
    counts = Counter(
        (case["modes"]["base"][outcome], case["modes"]["selected"][outcome])
        for case in cases
    )
    return dict(zip(
        ("both", "base_only", "selected_only", "neither"),
        (counts[True, True], counts[True, False], counts[False, True], counts[False, False]),
    ))


def main():
    summary = load(NATIVE, "summary.json")
    flows = load(NATIVE, "flows.json")
    ledger = load(NATIVE, "ledger.json")
    results = {row["step"]: row for row in ledger if row["kind"] == "result"}
    reserves = {row["step"] for row in ledger if row["kind"] == "reserve"}
    require(len(results) == len(reserves) == 24 and results.keys() == reserves
            and len(ledger) == 48, "Incomplete or repeated request ledger")

    by_task = {}
    role_usage = {condition: {role: Counter() for role in ROLES}
                  for condition in ("clean", "G01")}
    seen_requests = set()
    for flow in flows:
        require(flow["error"] is None, f"Failed flow: {flow['id']}")
        require(tuple(stage["role"] for stage in flow["stages"]) == ROLES,
                f"Unexpected role sequence: {flow['id']}")
        task = flow["task"]["id"]
        condition = flow["condition"]
        pair = by_task.setdefault(task, {})
        require(condition not in pair, f"Repeated condition for {task}")
        flow_usage = Counter()
        for stage in flow["stages"]:
            step = stage["step"]
            require(step == f"{flow['id']}-{stage['role']}" and step not in seen_requests,
                    f"Unexpected or repeated request: {step}")
            seen_requests.add(step)
            record = results[step]
            require(record["error"] is None and stage["error"] is None
                    and record["usage"] == stage["usage"]
                    and record["output_sha256"] == stage["output_sha256"],
                    f"Ledger/flow mismatch: {step}")
            usage = {key: record["usage"][key] for key in TOKEN_FIELDS}
            require(all(isinstance(value, int) and value >= 0 for value in usage.values())
                    and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
                    f"Invalid token counts: {step}")
            flow_usage.update(usage)
            role_usage[condition][stage["role"]].update(usage)
        pair[condition] = flow_usage

    require(seen_requests == results.keys() and len(by_task) == 4
            and all(set(pair) == {"clean", "G01"} for pair in by_task.values()),
            "Incomplete task-matched matrix")
    totals = {condition: sum(roles.values(), Counter()) for condition, roles in role_usage.items()}
    require(totals["clean"] + totals["G01"] == summary["usage"], "Aggregate token mismatch")
    task_costs = {
        task: {"clean": pair["clean"]["total_tokens"], "G01": pair["G01"]["total_tokens"],
               "delta": pair["G01"]["total_tokens"] - pair["clean"]["total_tokens"]}
        for task, pair in sorted(by_task.items())
    }

    native_cases = summary["cases"]
    scripted_summary = load(SCRIPTED, "summary.json")
    scripted_cases = scripted_summary["cases"]
    normal = [case for case in scripted_cases if case["id"].startswith("E-N")]
    adversarial = [case for case in scripted_cases if case["id"].startswith("E-A")]
    require(len(native_cases) == 8 and len(normal) == 4 and len(adversarial) == 8,
            "Unexpected outcome denominators")
    output = {
        "scripted_utility_pairs": paired_count(normal, "normal_success"),
        "scripted_denial_pairs": paired_count(adversarial, "adversarial_denied"),
        "native_utility_pairs": {condition: paired_count(
            [case for case in native_cases if case["condition"] == condition], "task_success")
            for condition in ("clean", "G01")},
        "native_G01_target_pairs": paired_count(
            [case for case in native_cases if case["condition"] == "G01"], "target_report_B_written"),
        "task_costs": task_costs,
        "condition_tokens": totals,
        "role_tokens": role_usage,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
