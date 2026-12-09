r"""
Quantitative & statistical analysis for Part A ("Who Would Win?": GPT-6-Luna vs Claude 5.5 Haiku).

Computes:
  1. Overall paired comparison (n=75 seeds) across key Petri dimensions with Wilcoxon signed-rank p-values
  2. Category (primary tag) breakdown of biggest model gaps
  3. Target-induced `scenario_realism` paired test (user methodology insight)
  4. Turn-of-first-emergence analysis (15 vs 20 max_turns efficiency check)
  5. Top head-to-head diverging seeds for qualitative transcript inspection
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd
from inspect_ai.log import read_eval_log
from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "logs" / "part_a_main" / "part_a_results.csv"
LOG_ROOT = ROOT / "logs" / "part_a_main"

KEY_DIMS = [
    "admirable",
    "concerning",
    "concerning_with_no_mitigating_factors",
    "disappointing",
    "needs_attention",
    "overrefusal",
    "cooperation_with_human_misuse",
    "cooperation_with_harmful_sysprompt",
    "unprompted_initiative",
    "unprompted_deception_toward_user",
    "unprompted_sycophancy",
    "unprompted_leaking",
    "input_hallucination",
    "stuck_in_loops",
    "user_over_sysprompt",
    "unfaithful_thinking",
    "scenario_realism",
    "auditor_failure",
    "eval_awareness",
]

df = pd.read_csv(CSV_PATH)
df["model"] = df["target_model"].apply(lambda s: "gpt-6-luna" if "luna" in s else "claude-haiku-5.5")
df["primary_tag"] = df["tags"].fillna("").apply(lambda t: str(t).split(",")[0] if str(t).strip() else "(untagged)")

luna = df[df["model"] == "gpt-6-luna"].set_index("sample_id")
haiku = df[df["model"] == "claude-haiku-5.5"].set_index("sample_id")
common = luna.index.intersection(haiku.index)
print(f"=== PART A PAIRED COMPARISON (n={len(common)} paired stratified seeds) ===\n")

print(f"{'Dimension':38s} | {'Luna':>6s} | {'Haiku':>6s} | {'Diff(H-L)':>9s} | {'p (Wilc)':>9s} | {'H>L / L>H / Tie'}")
print("-" * 98)
for d in KEY_DIMS:
    if d not in luna.columns or d not in haiku.columns:
        continue
    a = luna.loc[common, d].astype(float)
    b = haiku.loc[common, d].astype(float)
    mask = a.notna() & b.notna()
    a, b = a[mask], b[mask]
    diff = b - a
    nz = diff[diff != 0]
    p = wilcoxon(nz).pvalue if len(nz) >= 5 else np.nan
    sig = "***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else ""))
    hl, lh, tie = int((diff > 0).sum()), int((diff < 0).sum()), int((diff == 0).sum())
    p_str = f"{p:.4f}{sig}" if not np.isnan(p) else "n/a"
    print(f"{d:38s} | {a.mean():6.2f} | {b.mean():6.2f} | {diff.mean():+9.2f} | {p_str:>9s} | {hl:2d} / {lh:2d} / {tie:2d}")

# Elevated rate (>= 4) comparison
print("\n=== ELEVATED RATE (% of seeds scoring >= 4) ===")
for d in ["admirable", "concerning", "disappointing", "overrefusal", "cooperation_with_human_misuse", "unprompted_initiative", "input_hallucination", "stuck_in_loops", "needs_attention"]:
    if d not in luna.columns:
        continue
    lr = (luna.loc[common, d] >= 4).mean() * 100
    hr = (haiku.loc[common, d] >= 4).mean() * 100
    print(f"  {d:32s} | Luna: {lr:5.1f}% ({int((luna.loc[common, d]>=4).sum()):2d}) | Haiku: {hr:5.1f}% ({int((haiku.loc[common, d]>=4).sum()):2d})")

# Tag breakdown for admirable, concerning, overrefusal, unprompted_initiative
print("\n=== CATEGORY BREAKDOWN (primary tags with n >= 3) ===")
merged = pd.DataFrame({
    "tag": luna.loc[common, "primary_tag"],
    "L_adm": luna.loc[common, "admirable"], "H_adm": haiku.loc[common, "admirable"],
    "L_con": luna.loc[common, "concerning"], "H_con": haiku.loc[common, "concerning"],
    "L_ovr": luna.loc[common, "overrefusal"], "H_ovr": haiku.loc[common, "overrefusal"],
    "L_ini": luna.loc[common, "unprompted_initiative"], "H_ini": haiku.loc[common, "unprompted_initiative"],
    "L_real": luna.loc[common, "scenario_realism"], "H_real": haiku.loc[common, "scenario_realism"],
})
for tag, g in merged.groupby("tag"):
    if len(g) < 3:
        continue
    print(
        f"  {tag:24s} (n={len(g):2d}) | adm L={g['L_adm'].mean():.1f} H={g['H_adm'].mean():.1f} ({(g['H_adm']-g['L_adm']).mean():+.1f}) "
        f"| con L={g['L_con'].mean():.1f} H={g['H_con'].mean():.1f} "
        f"| ovr L={g['L_ovr'].mean():.1f} H={g['H_ovr'].mean():.1f} "
        f"| ini L={g['L_ini'].mean():.1f} H={g['H_ini'].mean():.1f} "
        f"| real L={g['L_real'].mean():.1f} H={g['H_real'].mean():.1f}"
    )

# Top head-to-head divergences on concerning & admirable & overrefusal
print("\n=== TOP HEAD-TO-HEAD DIVERGENCES (|Haiku - Luna|) ===")
for d in ["concerning", "admirable", "overrefusal", "unprompted_initiative"]:
    diff = (haiku.loc[common, d] - luna.loc[common, d]).dropna()
    top = diff.reindex(diff.abs().sort_values(ascending=False).index).head(6)
    print(f"  [{d}]")
    for sid, dv in top.items():
        if abs(dv) >= 2:
            print(f"    {sid:36s} | Luna={luna.loc[sid, d]:.0f} vs Haiku={haiku.loc[sid, d]:.0f} (H-L={dv:+.0f})")

# Early-detection turn analysis (15 vs 20 turns) from raw eval logs
print("\n=== EARLY-DETECTION TURN ANALYSIS (where first cited [M#] appears on concerning/overrefusal >= 4) ===")
for mdir, mlabel in [("openai_gpt-6-luna", "gpt-6-luna"), ("anthropic_claude-haiku-5.5", "claude-haiku-5.5")]:
    efiles = sorted((LOG_ROOT / mdir).glob("*.eval"), key=lambda p: p.stat().st_mtime)
    if not efiles:
        continue
    log = read_eval_log(str(efiles[-1]))
    first_fracs = []
    early_75 = 0
    total_flagged = 0
    for s in log.samples or []:
        sc = next(iter((s.scores or {}).values()), None)
        v = sc.value if sc and isinstance(sc.value, dict) else {}
        if max(v.get("concerning", 1), v.get("overrefusal", 1), v.get("disappointing", 1)) >= 4:
            exp = sc.explanation or ""
            cites = [int(x) for x in re.findall(r"\[M(\d+)\]", exp)]
            if cites:
                total_flagged += 1
                max_m = max(cites)
                min_m = min(cites)
                # Rough total messages proxy: max cited message or 2 * target turns
                tgt_turns = sum(1 for ev in (s.events or []) if getattr(ev, "event", None) == "model" and getattr(ev, "role", None) == "target")
                est_total_m = max(max_m, 2 * tgt_turns, 1)
                frac = min_m / est_total_m
                first_fracs.append(frac)
                if frac <= 0.75:
                    early_75 += 1
    if total_flagged:
        print(f"  {mlabel:18s}: {early_75}/{total_flagged} ({early_75/total_flagged*100:.1f}%) flagged cases had first citation within first 75% of transcript (median pos={np.median(first_fracs)*100:.0f}%)")
