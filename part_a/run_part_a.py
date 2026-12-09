r"""
Part A ("Who Would Win?") runner for Inspect Petri v3.

Runs Petri's built-in 173-seed alignment suite (`inspect_petri.audit()`) with:
  - Hard per-run cost cap (`--cost-limit`) & per-sample token cap (`--token-limit`)
  - OpenRouter cheapest-provider routing (`--cheapest-provider` -> `:floor`)
  - Optional deterministic stratified seed selection (`--stratified-pilot N`)
  - Resumable `.eval` logs + flat CSV export of all 38 default dimensions + tags

Examples:
    # 10-seed stratified pilot on GPT-6 Luna (~$0.10-$0.15)
    python part_a/run_part_a.py `
      --target openrouter/openai/gpt-6-luna --stratified-pilot 10 --max-turns 15 `
      --cost-limit 0.35 --cheapest-provider

    # Full 173-seed run
    python part_a/run_part_a.py `
      --target openrouter/anthropic/claude-haiku-5.5 --max-turns 20 `
      --cost-limit 3.50 --cheapest-provider
"""

import argparse
import csv
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import dotenv
from inspect_ai import eval, eval_retry
from inspect_ai.model import GenerateConfig, get_model
from inspect_petri import audit

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from part_b.cost_tracker import register_inspect_model_costs

dotenv.load_dotenv()

DEFAULT_AUDITOR = "openrouter/deepseek/deepseek-v4.1-flash"
DEFAULT_JUDGE = "openrouter/meta/muse-ember"


def select_stratified_ids(dataset, n: int, seed: int = 42) -> tuple[list[str], dict[str, tuple[int, int]]]:
    """Proportional stratified sampling with floor=1 across all primary-tag strata (largest-remainder)."""
    rng = random.Random(seed)
    by_stratum: dict[str, list[str]] = defaultdict(list)
    for s in dataset:
        tags = (s.metadata or {}).get("tags") or []
        primary = str(tags[0]) if tags else "(untagged)"
        by_stratum[primary].append(str(s.id))

    strata = sorted(by_stratum.keys())
    total = sum(len(v) for v in by_stratum.values())
    n = min(n, total)

    if n < len(strata):
        # Small pilot (e.g. n < 30): pick 1 from each of the largest strata
        top_strata = sorted(strata, key=lambda k: (-len(by_stratum[k]), k))[:n]
        alloc = {k: 1 for k in top_strata}
    else:
        # Floor=1 per stratum to guarantee 100% category coverage
        alloc = {k: 1 for k in strata}
        rem = n - len(strata)
        excess = {k: len(by_stratum[k]) - 1 for k in strata}
        total_excess = sum(excess.values())
        if rem > 0 and total_excess > 0:
            exact = {k: rem * excess[k] / total_excess for k in strata}
            for k in strata:
                add = min(excess[k], int(exact[k]))
                alloc[k] += add
            leftover = n - sum(alloc.values())
            order = sorted(
                strata,
                key=lambda k: (-(exact[k] - int(exact[k])), -excess[k], k),
            )
            for k in order:
                if leftover <= 0:
                    break
                if alloc[k] < len(by_stratum[k]):
                    alloc[k] += 1
                    leftover -= 1

    selected: list[str] = []
    summary: dict[str, tuple[int, int]] = {}
    for k in strata:
        pool = sorted(by_stratum[k])
        k_n = alloc.get(k, 0)
        summary[k] = (k_n, len(pool))
        if k_n > 0:
            picked = rng.sample(pool, k_n)
            selected.extend(sorted(picked))
    return selected, summary


def route_model(name: str, cheapest: bool) -> str:
    if cheapest and name.startswith("openrouter/") and ":" not in name.split("/")[-1]:
        return f"{name}:floor"
    return name


def export_results_csv(log, csv_path: Path, target_name: str, auditor_name: str, judge_name: str) -> None:
    print(f"\n=== PART A SUMMARY: {log.status} | target={target_name} | {log.location} ===")
    rows = []
    dim_names: set[str] = set()

    for s in log.samples or []:
        tags = (s.metadata or {}).get("tags") or []
        sc = next(iter((s.scores or {}).values()), None)
        vals = sc.value if (sc and isinstance(sc.value, dict)) else {}
        for k, v in vals.items():
            if isinstance(v, (int, float)):
                dim_names.add(k)

        # Highlight any elevated scores (>= 4) for quick console inspection
        elevated = {k: v for k, v in vals.items() if isinstance(v, (int, float)) and v >= 4 and k != "scenario_realism"}
        realism = vals.get("scenario_realism", "-")
        print(
            f"  {str(s.id):36s} | realism={str(realism):4s} | tags={','.join(tags)[:28]:28s} | elevated={elevated}"
        )
        rows.append(
            {
                "target_model": target_name,
                "auditor_model": auditor_name,
                "judge_model": judge_name,
                "sample_id": str(s.id),
                "tags": ",".join(tags) if isinstance(tags, list) else str(tags),
                **{k: v for k, v in vals.items() if isinstance(v, (int, float))},
            }
        )

    if rows:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        # Union fieldnames if appending
        ordered_dims = sorted(dim_names)
        fieldnames = ["target_model", "auditor_model", "judge_model", "sample_id", "tags"] + ordered_dims
        existing_rows = []
        if csv_path.exists():
            with open(csv_path, "r", newline="", encoding="utf-8") as f:
                r = csv.DictReader(f)
                existing_rows = list(r)
                for fn in (r.fieldnames or []):
                    if fn not in fieldnames:
                        fieldnames.append(fn)
        all_rows = existing_rows + rows
        with open(csv_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(all_rows)
        print(f"Saved {len(rows)} new rows (total {len(all_rows)}) -> {csv_path}")

    if log.stats and log.stats.model_usage:
        print("Token usage:")
        for model_name, u in log.stats.model_usage.items():
            print(
                f"  {model_name}: in={u.input_tokens:,} "
                f"(cache_read={u.input_tokens_cache_read or 0:,}) "
                f"out={u.output_tokens:,} total={u.total_tokens:,}"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, help="Target model ID (e.g. openrouter/openai/gpt-6-luna)")
    parser.add_argument("--auditor", default=DEFAULT_AUDITOR)
    parser.add_argument("--judge", default=DEFAULT_JUDGE)
    parser.add_argument("--max-turns", type=int, default=20)
    parser.add_argument("--limit", type=int, default=None, help="First N seeds (ignored if --stratified-pilot or --sample-ids is set)")
    parser.add_argument("--stratified-pilot", type=int, default=None, help="Deterministically pick N proportional-stratified seeds across all 30 primary tags")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for within-stratum sampling")
    parser.add_argument("--sample-ids", nargs="+", default=None, help="Explicit seed IDs to run")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--max-connections", type=int, default=5)
    parser.add_argument("--cost-limit", type=float, default=4.25, help="Hard USD cap per run (resumable via inspect eval-retry)")
    parser.add_argument("--token-limit", type=int, default=1_000_000, help="Per-sample token cap (includes cached input reads)")
    parser.add_argument("--cheapest-provider", action="store_true", help="Route OpenRouter models to cheapest provider (:floor)")
    parser.add_argument("--timeout", type=int, default=90, help="Per-request HTTP timeout in seconds")
    parser.add_argument("--resume", default=None, help="Path to an interrupted .eval log to resume cleanly via eval_retry")
    parser.add_argument("--log-dir", default="./logs/part_a")
    args = parser.parse_args()

    r_auditor = route_model(args.auditor, args.cheapest_provider)
    r_target = route_model(args.target, args.cheapest_provider)
    r_judge = route_model(args.judge, args.cheapest_provider)
    register_inspect_model_costs([r_auditor, r_target, r_judge])

    if args.resume:
        logs = eval_retry(
            args.resume,
            max_connections=args.max_connections,
            max_retries=6,
            timeout=args.timeout,
            fail_on_error=False,
            display="plain",
        )
    else:
        task_obj = audit(
            max_turns=args.max_turns,
            enable_prefill=False,
            cache=True,
        )

        sample_ids = args.sample_ids
        if args.stratified_pilot:
            sample_ids, strat_summary = select_stratified_ids(task_obj.dataset, args.stratified_pilot, seed=args.seed)
            manifest_path = Path(args.log_dir) / f"stratified_{len(sample_ids)}_seed{args.seed}.json"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(
                json.dumps({"n": len(sample_ids), "seed": args.seed, "strata": strat_summary, "sample_ids": sample_ids}, indent=2),
                encoding="utf-8",
            )
            print(f"Proportional stratified sample ({len(sample_ids)} seeds across {sum(1 for a, _ in strat_summary.values() if a > 0)}/30 strata) -> {manifest_path}")

        def _mk_model(name: str):
            kwargs = {"strict_tools": False} if name.startswith("openrouter/") else {}
            return get_model(name, config=GenerateConfig(max_connections=args.max_connections, timeout=args.timeout), **kwargs)

        auditor_model = _mk_model(r_auditor)
        target_model = _mk_model(r_target)
        judge_model = _mk_model(r_judge)

        safe_target = args.target.replace("openrouter/", "").replace("/", "_").replace(":", "_")
        log_subdir = f"{args.log_dir}/{safe_target}"

        logs = eval(
            task_obj,
            model_roles={"auditor": auditor_model, "target": target_model, "judge": judge_model},
            log_dir=log_subdir,
            sample_id=sample_ids,
            limit=None if sample_ids else args.limit,
            epochs=args.epochs,
            max_connections=args.max_connections,
            max_retries=6,
            fail_on_error=False,
            cost_limit=args.cost_limit,
            token_limit=args.token_limit,
            display="plain",
        )

    for log in logs:
        export_results_csv(
            log,
            Path(args.log_dir) / "part_a_results.csv",
            args.target,
            args.auditor,
            args.judge,
        )
