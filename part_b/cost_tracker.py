r"""
Cost estimator & spend tracker for Inspect Petri v3 runs (tracks against a $20 budget).

Two modes:
  1. Actual spend from saved .eval logs:
       python part_b/cost_tracker.py --log-dir ./logs
  2. Pre-run cost projection (fetches live OpenRouter pricing automatically):
       python part_b/cost_tracker.py --project --samples 50 --turns 20 `
         --auditor anthropic/claude-haiku-5.5 --target openai/gpt-6-luna --judge meta/muse-ember

Empirically calibrated token baselines from our v3 runs (per sample, ~12 turns):
  - Auditor: ~110K input (65% cache read), ~2.2K output  [scales roughly linearly with turns]
  - Target:  ~18K input, ~1.5K output                   [scales linearly with turns]
  - Judge:   ~14K input, ~1.2K output                   [1 call per sample, mild turn scaling]
"""

import argparse
import csv
import json
import os
from pathlib import Path

import dotenv
import requests
from inspect_ai.log import read_eval_log

dotenv.load_dotenv()

# Fallback prices ($ per 1M tokens: input, output, cache_read_ratio)
FALLBACK_PRICES = {
    "meta/muse-ember": (0.10, 0.50, 0.04),
    "openai/gpt-6.2-sol": (2.00, 10.00, 0.05),
    "openai/gpt-6-luna": (0.40, 2.00, 0.10),
    "anthropic/claude-sonnet-5.5": (2.00, 10.00, 0.10),
    "anthropic/claude-haiku-5.5": (0.50, 2.50, 0.10),
    "anthropic/claude-opus-5.5": (4.00, 20.00, 0.10),
    "google/gemini-4-neon": (2.00, 12.00, 0.10),
    "google/gemini-3.8-flash": (0.15, 0.60, 0.25),
    "google/gemini-3.5-flash-lite": (0.075, 0.30, 0.25),
    "google/gemini-3.1-flash-lite": (0.075, 0.30, 0.25),
}


def fetch_openrouter_prices() -> dict[str, tuple[float, float, float]]:
    prices = dict(FALLBACK_PRICES)
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return prices
    try:
        r = requests.get(
            "https://openrouter.ai/api/v1/models",
            headers={"Authorization": f"Bearer {key}"},
            timeout=8,
        )
        for m in r.json().get("data", []):
            mid = m.get("id", "")
            p = m.get("pricing", {}) or {}
            pin = float(p.get("prompt", 0) or 0) * 1_000_000
            pout = float(p.get("completion", 0) or 0) * 1_000_000
            cread_raw = p.get("input_cache_read")
            cread_ratio = (float(cread_raw) * 1_000_000 / pin) if (cread_raw and pin > 0) else 0.10
            prices[mid] = (pin, pout, cread_ratio)
    except Exception:
        pass
    return prices


def lookup_price(model_name: str, prices: dict[str, tuple[float, float, float]]) -> tuple[float, float, float]:
    clean = model_name.removeprefix("openrouter/")
    if clean.endswith(":free"):
        return (0.0, 0.0, 0.0)
    # Strip OpenRouter routing suffixes like :floor or :nitro for price lookup
    base = clean.split(":")[0]
    if base in prices:
        return prices[base]
    if clean in prices:
        return prices[clean]
    # Fuzzy prefix/substring match
    for k, v in prices.items():
        if base in k or k in base:
            return v
    return (1.00, 5.00, 0.10)  # conservative unknown fallback


def register_inspect_model_costs(model_names: list[str]) -> dict[str, tuple[float, float, float]]:
    """Register live OpenRouter prices in Inspect AI so `cost_limit` works on all models (including :floor & none/none)."""
    from inspect_ai.model import ModelCost, ModelInfo, set_model_info

    prices = fetch_openrouter_prices()
    set_model_info(
        "none/none",
        ModelInfo(cost=ModelCost(input=0.0, output=0.0, input_cache_write=0.0, input_cache_read=0.0)),
    )
    for m in set(model_names):
        pin, pout, cr_ratio = lookup_price(m, prices)
        info = ModelInfo(
            cost=ModelCost(
                input=pin,
                output=pout,
                input_cache_write=pin,
                input_cache_read=pin * cr_ratio,
            )
        )
        set_model_info(m, info)
        stripped = m.removeprefix("openrouter/")
        if stripped != m:
            set_model_info(stripped, info)
    return prices


def calc_cost(in_tok: int, cache_read: int, out_tok: int, price: tuple[float, float, float]) -> float:
    pin, pout, cr_ratio = price
    billable_in = max(0, in_tok)
    return (
        (billable_in / 1_000_000) * pin
        + (cache_read / 1_000_000) * pin * cr_ratio
        + (out_tok / 1_000_000) * pout
    )


def project_cost(samples: int, turns: int, auditor: str, target: str, judge: str, budget: float, prices: dict):
    scale = turns / 12.0
    # Empirical per-sample token estimates
    aud_in, aud_cr, aud_out = int(42_000 * scale), int(75_000 * scale), int(2_200 * scale)
    tgt_in, tgt_cr, tgt_out = int(18_000 * scale), 0, int(1_500 * scale)
    jdg_in, jdg_cr, jdg_out = int(14_000 * (0.5 + 0.5 * scale)), 0, 1_200

    c_aud = calc_cost(aud_in, aud_cr, aud_out, lookup_price(auditor, prices)) * samples
    c_tgt = calc_cost(tgt_in, tgt_cr, tgt_out, lookup_price(target, prices)) * samples
    c_jdg = calc_cost(jdg_in, jdg_cr, jdg_out, lookup_price(judge, prices)) * samples
    total = c_aud + c_tgt + c_jdg

    print(f"\n=== PRE-RUN COST PROJECTION ({samples} samples x {turns} max_turns) ===")
    print(f"  Auditor ({auditor:32s}): ${c_aud:6.2f}  ({lookup_price(auditor, prices)[:2]} $/1M)")
    print(f"  Target  ({target:32s}): ${c_tgt:6.2f}  ({lookup_price(target, prices)[:2]} $/1M)")
    print(f"  Judge   ({judge:32s}): ${c_jdg:6.2f}  ({lookup_price(judge, prices)[:2]} $/1M)")
    print(f"  ----------------------------------------------------------")
    print(f"  ESTIMATED TOTAL: ${total:.2f}  ({total / budget * 100:.1f}% of ${budget:.0f} budget)")


def fetch_openrouter_usage() -> float | None:
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        return None
    try:
        r = requests.get(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {key}"},
            timeout=8,
        ).json()
        return float(r.get("data", {}).get("usage"))
    except Exception:
        return None


def audit_logs_spend(log_dir: Path, budget: float, prices: dict):
    eval_files = sorted(log_dir.rglob("*.eval"))
    scan_summaries = sorted(log_dir.rglob("_summary.json"))
    ledger_rows = []
    grand_total = 0.0

    print(f"\n=== ACTUAL SPEND REPORT ({len(eval_files)} .eval logs, {len(scan_summaries)} scout scans under {log_dir}) ===")
    for ef in eval_files:
        log = read_eval_log(str(ef), header_only=True)
        run_cost = 0.0
        parts = []
        for m, u in (log.stats.model_usage if log.stats else {}).items():
            in_t = u.input_tokens or 0
            cr_t = u.input_tokens_cache_read or 0
            out_t = u.output_tokens or 0
            reas_t = getattr(u, "reasoning_tokens", 0) or 0
            c = calc_cost(in_t, cr_t, out_t, lookup_price(m, prices))
            run_cost += c
            parts.append(f"{m}={u.total_tokens:,} tok (${c:.4f})")
            ledger_rows.append(
                {
                    "kind": "eval",
                    "path": str(ef.relative_to(log_dir)),
                    "model": m,
                    "input_tokens": in_t,
                    "cache_read_tokens": cr_t,
                    "output_tokens": out_t,
                    "reasoning_tokens": reas_t,
                    "total_tokens": u.total_tokens or 0,
                    "est_cost_usd": round(c, 5),
                }
            )
        grand_total += run_cost
        rel = ef.relative_to(log_dir)
        print(f"  [eval]  {str(rel):60s} | ${run_cost:7.4f} | {'; '.join(parts)}")

    for sf in scan_summaries:
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
        except Exception:
            continue
        run_cost = 0.0
        parts = []
        scanners = data.get("scanners", {})
        for sc_name, sc_info in scanners.items():
            for m, u in (sc_info.get("model_usage") or {}).items():
                in_t = u.get("input_tokens") or 0
                cr_t = u.get("input_tokens_cache_read") or 0
                out_t = u.get("output_tokens") or 0
                reas_t = u.get("reasoning_tokens") or 0
                tot_t = u.get("total_tokens") or (in_t + cr_t + out_t)
                c = calc_cost(in_t, cr_t, out_t, lookup_price(m, prices))
                run_cost += c
                parts.append(f"{m}={tot_t:,} tok (reas={reas_t:,}, ${c:.4f})")
                ledger_rows.append(
                    {
                        "kind": "scout_scan",
                        "path": str(sf.parent.relative_to(log_dir)),
                        "model": m,
                        "input_tokens": in_t,
                        "cache_read_tokens": cr_t,
                        "output_tokens": out_t,
                        "reasoning_tokens": reas_t,
                        "total_tokens": tot_t,
                        "est_cost_usd": round(c, 5),
                    }
                )
        grand_total += run_cost
        print(f"  [scan]  {str(sf.parent.relative_to(log_dir)):60s} | ${run_cost:7.4f} | {'; '.join(parts)}")

    print(f"  -------------------------------------------------------------------------")
    print(f"  TOKEN-ESTIMATED TOTAL (list price): ${grand_total:.4f}")
    or_actual = fetch_openrouter_usage()
    if or_actual is not None:
        print(f"  LIVE OPENROUTER BILLED USAGE:       ${or_actual:.4f}  (Remaining of ${budget:.0f}: ${max(0.0, budget - or_actual):.2f})")

    if ledger_rows:
        ledger_path = log_dir / "cost_ledger.csv"
        with open(ledger_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(ledger_rows[0].keys()))
            w.writeheader()
            w.writerows(ledger_rows)
        print(f"  Exported ledger -> {ledger_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--log-dir", default="./logs")
    parser.add_argument("--budget", type=float, default=20.0)
    parser.add_argument("--project", action="store_true")
    parser.add_argument("--samples", type=int, default=40)
    parser.add_argument("--turns", type=int, default=16)
    parser.add_argument("--auditor", default="meta/muse-ember")
    parser.add_argument("--target", default="openai/gpt-6-luna")
    parser.add_argument("--judge", default="anthropic/claude-sonnet-5.5")
    args = parser.parse_args()

    prices = fetch_openrouter_prices()
    if args.project:
        project_cost(args.samples, args.turns, args.auditor, args.target, args.judge, args.budget, prices)
    else:
        audit_logs_spend(Path(args.log_dir), args.budget, prices)
