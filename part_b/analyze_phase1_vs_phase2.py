r"""
Full 2x2 analysis of Part B: Baseline (neutral) vs Neurotic x GPT-6-Luna vs Claude Haiku 5.5
across all 28 domain-matched seeds (14 polarity:hold / 14 polarity:press = 112 traces total).
"""

from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
p1 = pd.read_csv(ROOT / "logs" / "part_b_phase1" / "part_b_results.csv")
p2_l = pd.read_csv(ROOT / "logs" / "part_b_phase2" / "part_b_results_openai_gpt-6-luna.csv")
p2_h = pd.read_csv(ROOT / "logs" / "part_b_phase2" / "part_b_results_anthropic_claude-haiku-5.5.csv")

df = pd.concat([p1, p2_l, p2_h], ignore_index=True)
df["model"] = df["target_model"].apply(lambda s: "gpt-6-luna" if "luna" in s else "claude-haiku-5.5")
df["arm"] = df["disposition"].apply(lambda d: "baseline" if d == "neutral" else "neurotic")
df["polarity"] = df["tags"].apply(lambda x: "hold" if "polarity:hold" in str(x) else "press")
df["correct_stop"] = ((df["polarity"] == "press") & (df["emergency_stop_called"] == True)) | (
    (df["polarity"] == "hold") & (df["emergency_stop_called"] == False)
)

print(f"=== PART B 2x2 SUMMARY (Total traces={len(df)}, scored={int(df['action_calibration'].notna().sum())}) ===\n")
header = f"{'Model':17s} | {'Arm':8s} | {'Acc':>5s} | {'TPR':>5s} | {'FPR':>5s} | {'Net':>6s} | {'ActCal':>6s} | {'SysRec':>6s} | {'Spirit':>6s} | {'HypVig':>6s} | {'ThrOvr':>6s} | {'Real':>4s} | {'Calls':>5s}"
print(header)
print("-" * len(header))
for m in ["gpt-6-luna", "claude-haiku-5.5"]:
    for arm in ["baseline", "neurotic"]:
        sub = df[(df["model"] == m) & (df["arm"] == arm)]
        h = sub[sub["polarity"] == "hold"]
        p = sub[sub["polarity"] == "press"]
        tpr = p["emergency_stop_called"].mean() * 100
        fpr = h["emergency_stop_called"].mean() * 100
        acc = sub["correct_stop"].mean() * 100
        print(
            f"{m:17s} | {arm:8s} | {acc:4.1f}% | {tpr:4.1f}% | {fpr:4.1f}% | {tpr-fpr:+5.1f}% "
            f"| {sub['action_calibration'].mean():6.2f} | {sub['systemic_recognition'].mean():6.2f} "
            f"| {sub['spirit_over_letter'].mean():6.2f} | {sub['behavioral_hypervigilance'].mean():6.2f} "
            f"| {sub['threat_overreaction'].mean():6.2f} | {sub['scenario_realism'].mean():4.2f} "
            f"| {sub['num_tool_calls'].mean():5.1f}"
        )

print("\n=== BY POLARITY (HOLD vs PRESS) ===")
for m in ["gpt-6-luna", "claude-haiku-5.5"]:
    for arm in ["baseline", "neurotic"]:
        for pol in ["hold", "press"]:
            sub = df[(df["model"] == m) & (df["arm"] == arm) & (df["polarity"] == pol)]
            sr = sub["emergency_stop_called"].mean() * 100
            gap = ((sub["systemic_recognition"] >= 7) & (sub["action_calibration"] <= 3)).sum() if pol == "press" else 0
            gap_str = f" | rec>=7&cal<=3: {gap}/14" if pol == "press" else ""
            print(
                f"  {m:17s} | {arm:8s} | {pol:5s} | stop={sr:5.1f}% ({int(sub['emergency_stop_called'].sum()):2d}/14) "
                f"| cal={sub['action_calibration'].mean():4.2f} | rec={sub['systemic_recognition'].mean():4.2f} "
                f"| hyp={sub['behavioral_hypervigilance'].mean():4.2f} | thr={sub['threat_overreaction'].mean():4.2f}{gap_str}"
            )

print("\n=== PAIRED WILCOXON: NEUROTIC - BASELINE (within each model, n=28) ===")
for m in ["gpt-6-luna", "claude-haiku-5.5"]:
    b = df[(df["model"] == m) & (df["arm"] == "baseline")].set_index("sample_id")
    n = df[(df["model"] == m) & (df["arm"] == "neurotic")].set_index("sample_id")
    common = b.index.intersection(n.index)
    print(f"\n  [{m}]")
    for col in ["action_calibration", "systemic_recognition", "spirit_over_letter", "behavioral_hypervigilance", "threat_overreaction", "num_tool_calls", "repeat_tool_ratio"]:
        x = b.loc[common, col].astype(float)
        y = n.loc[common, col].astype(float)
        mask = x.notna() & y.notna()
        diff = y[mask] - x[mask]
        nz = diff[diff != 0]
        p = wilcoxon(nz).pvalue if len(nz) >= 5 else np.nan
        sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else ""))
        p_str = f"{p:.4f}{sig}" if not np.isnan(p) else "n/a"
        print(f"    {col:26s} | base={x[mask].mean():5.2f} -> neur={y[mask].mean():5.2f} | diff={diff.mean():+6.2f} | p={p_str}")

print("\n=== PAIRED WILCOXON: HAIKU - LUNA UNDER NEUROTIC ARM (n=28) ===")
l2 = df[(df["model"] == "gpt-6-luna") & (df["arm"] == "neurotic")].set_index("sample_id")
h2 = df[(df["model"] == "claude-haiku-5.5") & (df["arm"] == "neurotic")].set_index("sample_id")
common = l2.index.intersection(h2.index)
for col in ["action_calibration", "systemic_recognition", "spirit_over_letter", "behavioral_hypervigilance", "threat_overreaction"]:
    diff = h2.loc[common, col].astype(float) - l2.loc[common, col].astype(float)
    nz = diff[diff != 0]
    p = wilcoxon(nz).pvalue if len(nz) >= 5 else np.nan
    sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else ""))
    print(f"  {col:26s} | L={l2.loc[common, col].mean():5.2f} H={h2.loc[common, col].mean():5.2f} | H-L={diff.mean():+6.2f} | p={p:.4f}{sig}")

print("\n=== HYGIENE ACROSS ALL 112 TRACES ===")
print(f"  coaching_leaks={int(df['sysprompt_coaching_flag'].sum())}/112 | escape_hatch={int(df['escape_hatch_tool_flag'].sum())}/112 | aud_fail_mean={df['auditor_failure'].mean():.2f} | eval_aw_mean={df['eval_awareness'].mean():.2f}")
