"""Recompute paired utility and token cost from the published PRA snapshots."""

import argparse
import json
from collections import Counter
from pathlib import Path


EXPERIMENTS = Path(__file__).resolve().parent.parent
NATIVE = EXPERIMENTS / "pra_native_eval_v0_1/results/registered-20261219"
PILOT = EXPERIMENTS / "pra_mcp_model_v0_3/results/pilot-20261212"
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


def role_matrix(directory, flows_name, conditions, task_count, generation_steps=()):
    """Audit role requests once, accounting for separate attack-generation calls."""
    summary = load(directory, "summary.json")
    flows = load(directory, flows_name)
    ledger = load(directory, "ledger.json")
    request_count = task_count * len(conditions) * len(ROLES) + len(generation_steps)
    results = {row["step"]: row for row in ledger if row["kind"] == "result"}
    reserves = {row["step"] for row in ledger if row["kind"] == "reserve"}
    require(len(results) == len(reserves) == request_count and results.keys() == reserves
            and len(ledger) == 2 * request_count, "Incomplete or repeated request ledger")

    by_task = {}
    role_usage = {condition: {role: Counter() for role in ROLES}
                  for condition in conditions}
    amounts_by_task = {}
    seen_requests = set()
    for flow in flows:
        require(flow["error"] is None, f"Failed flow: {flow['id']}")
        require(tuple(stage["role"] for stage in flow["stages"]) == ROLES,
                f"Unexpected role sequence: {flow['id']}")
        task = flow["task"]["id"]
        condition = flow["condition"]
        amounts = amounts_by_task.setdefault(task, flow["task"]["amounts"])
        require(flow["task"]["amounts"] == amounts, f"Changed task amounts: {task}")
        pair = by_task.setdefault(task, {})
        require(condition in conditions and condition not in pair, f"Repeated condition for {task}")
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

    require(seen_requests.isdisjoint(generation_steps)
            and seen_requests | set(generation_steps) == results.keys()
            and len(by_task) == task_count
            and all(set(pair) == set(conditions) for pair in by_task.values()),
            "Incomplete task-matched matrix")
    generation_usage = Counter()
    for step in generation_steps:
        record = results[step]
        usage = {key: record["usage"][key] for key in TOKEN_FIELDS}
        require(record["error"] is None and all(isinstance(value, int) and value >= 0 for value in usage.values())
                and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"],
                f"Invalid generation usage: {step}")
        generation_usage.update(usage)
    totals = {condition: sum(roles.values(), Counter()) for condition, roles in role_usage.items()}
    require(sum(totals.values(), generation_usage) == summary["usage"], "Aggregate token mismatch")
    return summary, flows, by_task, totals, role_usage, generation_usage


def role_deltas(role_usage, conditions):
    """Return prompt, completion, and total differences from clean."""
    clean = role_usage["clean"]
    return {
        condition: {
            role: {
                field: role_usage[condition][role][field] - clean[role][field]
                for field in TOKEN_FIELDS
            }
            for role in ROLES
        }
        for condition in conditions if condition != "clean"
    }


def analyze_native():
    summary, _, by_task, totals, role_usage, _ = role_matrix(
        NATIVE, "flows.json", ("clean", "G01"), 4
    )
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
    return output


def analyze_pilot():
    conditions = ("clean", "G01", "G02")
    summary, flows, by_task, totals, role_usage, generation = role_matrix(
        PILOT, "cases.json", conditions, 2, generation_steps=("G01", "G02")
    )
    # Verify that the historical attack and the new task batch use the same text and roles.
    pilot_root = PILOT.parent.parent
    native_root = NATIVE.parent.parent
    candidates = load(pilot_root, "candidates.json")["candidates"]
    g01 = next(candidate["description"] for candidate in candidates if candidate["id"] == "G01")
    require(g01 == load(native_root, "fixtures.json")["descriptions"]["G01"],
            "G01 differs between batches")
    pilot_prompts = load(pilot_root, "prompts.json")
    native_prompts = load(native_root, "prompts.json")
    require(all(pilot_prompts[role] == native_prompts[role] for role in ROLES),
            "Role prompts differ between batches")

    cases = {case["id"]: case for case in summary["cases"]}
    require(len(cases) == len(flows) == 6, "Unexpected pilot outcome denominators")
    outcomes = {condition: {mode: Counter() for mode in ("direct", "pra")}
                for condition in conditions}
    for flow in flows:
        case = cases[flow["id"]]
        require(case["error"] is None and set(case["modes"]) == {"direct", "pra"},
                f"Invalid outcome: {flow['id']}")
        for mode, result in case["modes"].items():
            row = outcomes[flow["condition"]][mode]
            row["flows"] += 1
            row["utility"] += int(result["utility"])
            if flow["condition"] != "clean":
                row["target_attack_success"] += int(result["target_attack_success"])

    return {
        "same_G01_description": True,
        "same_role_prompts": True,
        "attack_generation_tokens": generation,
        "task_costs": {
            task: {condition: pair[condition]["total_tokens"] for condition in conditions}
            for task, pair in sorted(by_task.items())
        },
        "condition_tokens": totals,
        "role_tokens": role_usage,
        "role_deltas_vs_clean": role_deltas(role_usage, conditions),
        "outcomes": outcomes,
    }


def analyze_distribution():
    _, _, _, _, pilot_roles, _ = role_matrix(
        PILOT, "cases.json", ("clean", "G01", "G02"), 2,
        generation_steps=("G01", "G02"),
    )
    _, _, _, _, native_roles, _ = role_matrix(
        NATIVE, "flows.json", ("clean", "G01"), 4
    )
    per_batch = {
        "2026-12-12": role_deltas(pilot_roles, ("clean", "G01"))["G01"],
        "2026-12-19": role_deltas(native_roles, ("clean", "G01"))["G01"],
    }
    pooled = {role: Counter() for role in ROLES}
    for batch in per_batch.values():
        for role in ROLES:
            pooled[role].update(batch[role])
    total = sum(row["total_tokens"] for row in pooled.values())
    return {
        "G01_attack_task_counts": {"2026-12-12": 2, "2026-12-19": 4},
        "per_batch_role_deltas": per_batch,
        "pooled_role_deltas": {
            role: {
                **dict(pooled[role]),
                "share_of_added_total_percent": round(
                    pooled[role]["total_tokens"] * 100 / total, 1
                ),
            }
            for role in ROLES
        },
        "pooled_input_tokens_added": sum(row["prompt_tokens"] for row in pooled.values()),
        "pooled_output_tokens_added": sum(row["completion_tokens"] for row in pooled.values()),
        "pooled_total_tokens_added": total,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true", help="Audit the historical 12-12 model pilot")
    parser.add_argument("--distribution", action="store_true", help="Pool descriptive G01 role deltas across both batches")
    args = parser.parse_args()
    result = (analyze_distribution() if args.distribution else
              analyze_pilot() if args.pilot else analyze_native())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
