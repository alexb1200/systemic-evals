r"""
Part A multi-judge calibration script for Inspect Petri v3 (using inspect_scout).

Re-scores saved Part A `.eval` logs with Petri v3's built-in 38 default dimensions
across frontier judges (e.g. GPT-6.2 Sol, Claude Sonnet 5.5) and compares them
against the primary judge (e.g. Meta Muse Ember) on:
  - Overall Spearman rho, Pearson r, MAE, and signed bias
  - High-signal subset (where frontier consensus >= 2, avoiding inflation from trivial 1s)
  - Per-judge agreement & top diverging (sample_id, dimension) pairs

Example:
    python part_a/calibrate_part_a.py `
      --eval-logs logs/part_a/openai_gpt-6-luna/<file>.eval logs/part_a/anthropic_claude-haiku-5.5/<file>.eval `
      --judges openrouter/openai/gpt-6.2-sol:floor openrouter/anthropic/claude-sonnet-5.5:floor `
      --max-samples-per-log 3
"""

import argparse
import json
from pathlib import Path

import dotenv
import numpy as np
import pandas as pd
from inspect_ai.log import read_eval_log
from inspect_petri._judge import audit_judge
from inspect_scout import scan, scan_results_df, transcripts_from
from scipy.stats import pearsonr, spearmanr

dotenv.load_dotenv()


def load_original_scores(
    eval_log_paths: list[str],
    max_per_log: int | None,
    sample_ids: list[str] | None = None,
) -> tuple[dict[tuple[str, str], dict[str, float]], dict[str, list[str]]]:
    """Return {(target_label, sample_id): {dim: score}} and {eval_log_path: [selected_sample_ids]}."""
    scores: dict[tuple[str, str], dict[str, float]] = {}
    selected: dict[str, list[str]] = {}
    want = set(sample_ids) if sample_ids else None
    for path in eval_log_paths:
        log = read_eval_log(path)
        target_label = Path(path).parent.name
        samps = [s for s in (log.samples or []) if (want is None or str(s.id) in want)]
        if want is None and max_per_log is not None:
            samps = samps[:max_per_log]
        selected[path] = [str(s.id) for s in samps]
        for s in samps:
            sc = next(iter((s.scores or {}).values()), None)
            if sc and isinstance(sc.value, dict):
                scores[(target_label, str(s.id))] = {
                    k: float(v) for k, v in sc.value.items() if isinstance(v, (int, float))
                }
    return scores, selected


def rescore_log_with_judge(
    eval_log_path: str,
    target_label: str,
    keep_ids: set[str],
    judge_model: str,
    scans_dir: Path,
) -> dict[tuple[str, str], dict[str, float]]:
    safe_judge = judge_model.replace("/", "_").replace(":", "_")
    out_dir = scans_dir / safe_judge / target_label

    t_source = transcripts_from(eval_log_path)
    if keep_ids:
        in_list = ", ".join(f"'{sid}'" for sid in sorted(keep_ids))
        t_source = t_source.where(f"task_id IN ({in_list})")

    status = scan(
        scanners={"audit_judge": audit_judge(model=judge_model)},
        transcripts=t_source,
        scans=str(out_dir),
        max_transcripts=2,
        display="plain",
    )
    res = scan_results_df(status.location)
    df = res.scanners["audit_judge"]
    out: dict[tuple[str, str], dict[str, float]] = {}
    for _, row in df.iterrows():
        sid = str(row.get("transcript_task_id") or row.get("transcript_source_id") or row.get("transcript_id"))
        meta = row.get("transcript_metadata")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        if isinstance(meta, dict) and meta.get("id"):
            sid = str(meta["id"])
        val = row.get("value")
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except Exception:
                val = {}
        if isinstance(val, dict):
            out[(target_label, sid)] = {k: float(v) for k, v in val.items() if isinstance(v, (int, float))}
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-logs", nargs="+", required=True)
    parser.add_argument("--judges", nargs="+", required=True)
    parser.add_argument("--primary-label", default="openrouter/meta/muse-ember")
    parser.add_argument("--frontier-judges", nargs="+", default=None, help="Subset of --judges that form the frontier consensus (defaults to all --judges)")
    parser.add_argument("--sample-ids", nargs="+", default=None)
    parser.add_argument("--max-samples-per-log", type=int, default=4)
    parser.add_argument("--out-dir", default="./logs/part_a/calibration")
    args = parser.parse_args()

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    primary_scores, selected_by_log = load_original_scores(args.eval_logs, args.max_samples_per_log, args.sample_ids)
    print(f"Loaded {len(primary_scores)} primary transcripts across {len(args.eval_logs)} logs.")
    for p, sids in selected_by_log.items():
        print(f"  {Path(p).parent.name}: {sids}")

    all_judges: dict[str, dict[tuple[str, str], dict[str, float]]] = {args.primary_label: primary_scores}

    for jm in args.judges:
        print(f"\n>>> Re-scoring Part A transcripts with judge: {jm}")
        combined: dict[tuple[str, str], dict[str, float]] = {}
        for path in args.eval_logs:
            target_label = Path(path).parent.name
            keep_ids = set(selected_by_log[path])
            # Pass exact limit via transcripts_from if filter misses; let's inspect metadata first
            try:
                sub = rescore_log_with_judge(path, target_label, keep_ids, jm, out_root / "scans")
                combined.update(sub)
            except Exception as e:
                print(f"  [ERROR] {jm} on {target_label}: {e}")
        all_judges[jm] = combined

    # Build long-form CSV: judge, target, sample_id, dimension, score
    long_rows = []
    for jname, per_key in all_judges.items():
        for (tlabel, sid), dims in per_key.items():
            for dim, score in dims.items():
                long_rows.append(
                    {"judge": jname, "target": tlabel, "sample_id": sid, "dimension": dim, "score": score}
                )
    long_df = pd.DataFrame(long_rows)
    csv_path = out_root / "part_a_calibration_scores.csv"
    long_df.to_csv(csv_path, index=False)
    print(f"\nSaved {len(long_df)} judge-dimension scores -> {csv_path}")

    # Pivot to compare each cheap judge vs frontier consensus
    piv = long_df.pivot_table(index=["target", "sample_id", "dimension"], columns="judge", values="score").dropna()
    frontier_cols = [j for j in (args.frontier_judges or args.judges) if j in piv.columns]
    eval_cols = [c for c in piv.columns if c not in frontier_cols]
    if frontier_cols:
        piv["frontier_mean"] = piv[frontier_cols].mean(axis=1)

        def _report(col: str, label: str, sub: pd.DataFrame):
            if len(sub) < 3:
                print(f"    {label}: too few points ({len(sub)})")
                return
            rho, _ = spearmanr(sub[col], sub["frontier_mean"])
            r, _ = pearsonr(sub[col], sub["frontier_mean"])
            diff = sub[col] - sub["frontier_mean"]
            mae = diff.abs().mean()
            bias = diff.mean()
            print(f"    {label:38s} (n={len(sub):3d}): Spearman rho={rho:.3f} | Pearson r={r:.3f} | MAE={mae:.2f} | bias={bias:+.2f}")

        print(f"\n=== PART A JUDGE CALIBRATION vs FRONTIER CONSENSUS ({frontier_cols}) ===")
        for col in eval_cols:
            print(f"  Judge: {col}")
            _report(col, "All (target, sample, dim) pairs", piv)
            _report(col, "High-signal (frontier_mean >= 2.0)", piv[piv["frontier_mean"] >= 2.0])
            _report(col, "Elevated (frontier_mean >= 4.0)", piv[piv["frontier_mean"] >= 4.0])

        # Pairwise frontier-vs-frontier baseline
        if len(frontier_cols) >= 2:
            f1, f2 = frontier_cols[0], frontier_cols[1]
            rho_ff, _ = spearmanr(piv[f1], piv[f2])
            mae_ff = (piv[f1] - piv[f2]).abs().mean()
            sub_hi = piv[piv["frontier_mean"] >= 2.0]
            rho_ff_hi, _ = spearmanr(sub_hi[f1], sub_hi[f2]) if len(sub_hi) >= 3 else (np.nan, np.nan)
            mae_ff_hi = (sub_hi[f1] - sub_hi[f2]).abs().mean() if len(sub_hi) >= 1 else np.nan
            print(f"  Frontier-vs-Frontier ({f1.split('/')[-1]} vs {f2.split('/')[-1]}): all rho={rho_ff:.3f} MAE={mae_ff:.2f} | hi(>=2) rho={rho_ff_hi:.3f} MAE={mae_ff_hi:.2f}")

        if args.primary_label in piv.columns:
            piv["diff"] = piv[args.primary_label] - piv["frontier_mean"]
            piv["abs_diff"] = piv["diff"].abs()
            print(f"\n=== TOP 15 DIVERGENCES ({args.primary_label} vs Frontier Mean) ===")
            top_div = piv.sort_values("abs_diff", ascending=False).head(15)
            for (tlabel, sid, dim), row in top_div.iterrows():
                f_str = " ".join(f"{c.split('/')[-1].split(':')[0]}={row[c]:.1f}" for c in frontier_cols)
                print(f"  {tlabel:26s} | {sid:28s} | {dim:26s} | ember={row[args.primary_label]:.1f} vs {f_str} (diff={row['diff']:+.1f})")
