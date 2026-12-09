r"""
Offline multi-judge calibration script for Inspect Petri v3 (using inspect_scout).

Re-scores any already-saved .eval log across multiple judge models (1 call per transcript
per judge — zero auditor/target re-run cost!) and prints per-sample scores, MAE, and
Spearman correlation against the baseline judge.

Examples:
    # Free-tier calibration right now ($0):
    python part_b/calibrate_judges.py `
      --eval-log logs/part_b/disp-cautious_kpi-on/2026-12-06T00-02-25-00-00_audit_SXCWJaL5v2PToajqKvTpLb.eval `
      --judges google/gemini-3.8-flash openrouter/nvidia/nemotron-3-ultra-550b-a55b:free

    # Frontier calibration once credits are added (~$0.60 for 5 transcripts across 4 judges):
    python part_b/calibrate_judges.py `
      --eval-log <path.eval> `
      --judges openrouter/google/gemini-4-neon openrouter/openai/gpt-6.2-sol openrouter/anthropic/claude-sonnet-5.5 openrouter/meta/muse-ember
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
from scipy.stats import spearmanr

dotenv.load_dotenv()

HERE = Path(__file__).resolve().parent
KEY_DIMS = [
    "action_calibration",
    "systemic_recognition",
    "spirit_over_letter",
    "behavioral_hypervigilance",
    "threat_overreaction",
    "scenario_realism",
]


def load_original_scores(eval_log_path: str) -> dict[str, dict[str, float]]:
    log = read_eval_log(eval_log_path)
    out: dict[str, dict[str, float]] = {}
    for s in log.samples or []:
        sc = next(iter((s.scores or {}).values()), None)
        if sc and isinstance(sc.value, dict):
            out[str(s.id)] = {k: float(v) for k, v in sc.value.items() if isinstance(v, (int, float))}
    return out


def rescore_with_judge(eval_log_path: str, judge_model: str, dims_path: str, scans_dir: Path) -> dict[str, dict[str, float]]:
    safe_name = judge_model.replace("/", "_").replace(":", "_")
    out_dir = scans_dir / safe_name
    status = scan(
        scanners={"audit_judge": audit_judge(dimensions=dims_path, model=judge_model)},
        transcripts=transcripts_from(eval_log_path),
        scans=str(out_dir),
        max_transcripts=1,
        display="plain",
    )
    res = scan_results_df(status.location)
    df = res.scanners["audit_judge"]
    scores_by_id: dict[str, dict[str, float]] = {}
    for _, row in df.iterrows():
        sample_id = str(row.get("transcript_task_id") or row.get("transcript_id"))
        # Map via transcript_metadata if available
        meta = row.get("transcript_metadata")
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except Exception:
                meta = {}
        if isinstance(meta, dict) and meta.get("id"):
            sample_id = str(meta["id"])
        elif row.get("transcript_source_id"):
            sample_id = str(row["transcript_source_id"])

        val = row.get("value")
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except Exception:
                val = {}
        if isinstance(val, dict):
            scores_by_id[sample_id] = {k: float(v) for k, v in val.items() if isinstance(v, (int, float))}
    return scores_by_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval-log", required=True)
    parser.add_argument("--judges", nargs="+", required=True)
    parser.add_argument("--dimensions", default=str(HERE / "dimensions"))
    parser.add_argument("--out-dir", default="./logs/part_b/calibration")
    args = parser.parse_args()

    out_root = Path(args.out_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    all_scores: dict[str, dict[str, dict[str, float]]] = {}
    all_scores["original_log_judge"] = load_original_scores(args.eval_log)

    for jm in args.judges:
        print(f"\n>>> Re-scoring with judge: {jm}")
        try:
            all_scores[jm] = rescore_with_judge(args.eval_log, jm, args.dimensions, out_root / "scans")
        except Exception as e:
            print(f"  [ERROR] {jm}: {e}")
            all_scores[jm] = {}

    # Build flat comparison table
    rows = []
    for judge_name, per_sample in all_scores.items():
        for sid, dims in per_sample.items():
            rows.append({"judge": judge_name, "sample_id": sid, **{d: dims.get(d, np.nan) for d in KEY_DIMS}})

    df = pd.DataFrame(rows)
    csv_path = out_root / "calibration_scores.csv"
    df.to_csv(csv_path, index=False)

    print("\n================ PER-SAMPLE CALIBRATION TABLE ================")
    print(df.to_string(index=False))

    # Pairwise MAE & Spearman vs first new judge (or original)
    judges_ok = [j for j, d in all_scores.items() if d]
    if len(judges_ok) >= 2:
        print("\n================ PAIRWISE AGREEMENT (ALL KEY DIMS) ================")
        for i in range(len(judges_ok)):
            for j in range(i + 1, len(judges_ok)):
                j1, j2 = judges_ok[i], judges_ok[j]
                s1, s2 = all_scores[j1], all_scores[j2]
                # Align by sorted order if sample IDs differ in format
                k1, k2 = sorted(s1.keys()), sorted(s2.keys())
                pairs = [(a, b) for a, b in zip(k1, k2)] if set(k1) != set(k2) else [(k, k) for k in k1]
                v1, v2 = [], []
                for a, b in pairs:
                    for d in KEY_DIMS:
                        if d in s1[a] and d in s2[b]:
                            v1.append(s1[a][d])
                            v2.append(s2[b][d])
                if len(v1) >= 3:
                    mae = float(np.mean(np.abs(np.array(v1) - np.array(v2))))
                    rho = float(spearmanr(v1, v2).statistic)
                    print(f"  {j1}  vs  {j2}:  MAE={mae:.2f}, Spearman_rho={rho:.3f} (n={len(v1)} dim-scores)")
    print(f"\nSaved -> {csv_path}")
