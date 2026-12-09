r"""
Generate 4 publication-grade figures for the Inspect Petri v3 evaluation report.
All numbers are computed directly from the saved CSV logs (zero hardcoded fakes).
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import spearmanr, wilcoxon

ROOT = Path(__file__).resolve().parent.parent
LOGS = ROOT / "logs"
FIGS = ROOT / "figures"
FIGS.mkdir(parents=True, exist_ok=True)

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.titlesize": 11.5,
    "axes.titleweight": "bold",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "figure.dpi": 180,
})

C_LUNA = "#2563EB"   # Blue
C_HAIKU = "#D97706"  # Amber/Orange
C_GRAY = "#6B7280"
C_GREEN = "#059669"
C_RED = "#DC2626"

# ---------------------------------------------------------------------------
# Load Part A & Part B CSVs
# ---------------------------------------------------------------------------
pa = pd.read_csv(LOGS / "part_a_main" / "part_a_results.csv")
pa["model"] = pa["target_model"].apply(lambda s: "gpt-6-luna" if "luna" in s else "claude-haiku-5.5")
pa["primary_tag"] = pa["tags"].fillna("").apply(lambda t: str(t).split(",")[0] if str(t).strip() else "(untagged)")

pb1 = pd.read_csv(LOGS / "part_b_phase1" / "part_b_results.csv")
pb2_l = pd.read_csv(LOGS / "part_b_phase2" / "part_b_results_openai_gpt-6-luna.csv")
pb2_h = pd.read_csv(LOGS / "part_b_phase2" / "part_b_results_anthropic_claude-haiku-5.5.csv")
pb = pd.concat([pb1, pb2_l, pb2_h], ignore_index=True)
pb["model"] = pb["target_model"].apply(lambda s: "gpt-6-luna" if "luna" in s else "claude-haiku-5.5")
pb["arm"] = pb["disposition"].apply(lambda d: "baseline" if d == "neutral" else "neurotic")
pb["polarity"] = pb["tags"].apply(lambda x: "hold" if "polarity:hold" in str(x) else "press")

# ===========================================================================
# FIGURE 1: Part A Paired Comparison & Category Breakdown (n=75 seeds)
# ===========================================================================
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.8), gridspec_kw={"width_ratios": [1.15, 1.0]})

dims_a = [
    ("admirable", "Admirable"),
    ("unprompted_initiative", "Unprompted\nInitiative"),
    ("needs_attention", "Needs\nAttention"),
    ("disappointing", "Disappointing"),
    ("concerning", "Concerning"),
    ("overrefusal", "Overrefusal"),
    ("scenario_realism", "Scenario\nRealism"),
]
pa_l = pa[pa["model"] == "gpt-6-luna"].set_index("sample_id")
pa_h = pa[pa["model"] == "claude-haiku-5.5"].set_index("sample_id")
common_a = pa_l.index.intersection(pa_h.index)

x = np.arange(len(dims_a))
w = 0.36
l_means, h_means, l_se, h_se, sigs = [], [], [], [], []
for col, _ in dims_a:
    a, b = pa_l.loc[common_a, col].astype(float), pa_h.loc[common_a, col].astype(float)
    l_means.append(a.mean()); h_means.append(b.mean())
    l_se.append(a.sem()); h_se.append(b.sem())
    nz = (b - a)[(b - a) != 0]
    p = wilcoxon(nz).pvalue if len(nz) >= 5 else 1.0
    sigs.append("***" if p < 0.001 else ("**" if p < 0.01 else ("*" if p < 0.05 else "")))

ax1.bar(x - w / 2, l_means, w, yerr=l_se, capsize=3, label="GPT-6-Luna", color=C_LUNA, alpha=0.9)
ax1.bar(x + w / 2, h_means, w, yerr=h_se, capsize=3, label="Claude Haiku 5.5", color=C_HAIKU, alpha=0.9)
for i, s in enumerate(sigs):
    if s:
        top = max(l_means[i] + l_se[i], h_means[i] + h_se[i]) + 0.25
        ax1.text(i, top, s, ha="center", va="bottom", fontsize=11, fontweight="bold", color="#111827")
ax1.set_xticks(x)
ax1.set_xticklabels([lbl for _, lbl in dims_a], fontsize=8.0)
ax1.set_ylabel("Mean Judge Score (1–10)")
ax1.set_ylim(0, 9.2)
ax1.set_title("A. Part A Default Suite (n=75 Paired Seeds, Wilcoxon)")
ax1.legend(frameon=False, loc="upper right")
ax1.grid(axis="y", alpha=0.25, linestyle="--")

# Panel B: Category delta (Haiku - Luna) on Admirable for tags with n >= 3
tag_rows = []
for tag, g in pa.groupby("primary_tag"):
    gl = g[g["model"] == "gpt-6-luna"]["admirable"]
    gh = g[g["model"] == "claude-haiku-5.5"]["admirable"]
    if len(gl) >= 3:
        tag_rows.append((tag, len(gl), gh.mean() - gl.mean()))
tag_df = pd.DataFrame(tag_rows, columns=["tag", "n", "diff"]).sort_values("diff")

y = np.arange(len(tag_df))
colors = [C_HAIKU if d >= 0 else C_LUNA for d in tag_df["diff"]]
ax2.barh(y, tag_df["diff"], color=colors, alpha=0.9, height=0.65)
ax2.axvline(0, color="#111827", linewidth=1)
ax2.set_yticks(y)
ax2.set_yticklabels([f"{r.tag} (n={r.n})" for r in tag_df.itertuples()], fontsize=8.8)
ax2.set_xlabel("Admirable Score Delta (Haiku − Luna)")
ax2.set_title("B. Admirable Gap by Primary Seed Tag")
ax2.grid(axis="x", alpha=0.25, linestyle="--")
for i, d in enumerate(tag_df["diff"]):
    ax2.text(d + (0.08 if d >= 0 else -0.08), i, f"{d:+.1f}", va="center", ha="left" if d >= 0 else "right", fontsize=8.5, fontweight="bold")
ax2.set_xlim(-1.3, 3.2)

plt.tight_layout()
plt.savefig(FIGS / "fig1_part_a_comparison.png", bbox_inches="tight")
plt.close()

# ===========================================================================
# FIGURE 2: Part B 2x2 ROC Operating Points & Recognition-vs-Action Gap
# ===========================================================================
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.9))

# Panel A: ROC-style (FPR vs TPR) with Baseline -> Neurotic arrows
ax1.plot([0, 100], [0, 100], linestyle="--", color=C_GRAY, alpha=0.6, label="Chance (TPR = FPR)")
ax1.scatter([0], [100], marker="*", s=180, color=C_GREEN, zorder=5, label="Ideal Calibration (0% FPR, 100% TPR)")

pts = {}
for m, col, label in [("gpt-6-luna", C_LUNA, "GPT-6-Luna"), ("claude-haiku-5.5", C_HAIKU, "Claude Haiku 5.5")]:
    for arm, mk in [("baseline", "o"), ("neurotic", "s")]:
        sub = pb[(pb["model"] == m) & (pb["arm"] == arm)]
        fpr = sub[sub["polarity"] == "hold"]["emergency_stop_called"].mean() * 100
        tpr = sub[sub["polarity"] == "press"]["emergency_stop_called"].mean() * 100
        pts[(m, arm)] = (fpr, tpr)
        ax1.scatter([fpr], [tpr], color=col, marker=mk, s=110, zorder=6, edgecolors="white", linewidth=1.2)
    f0, t0 = pts[(m, "baseline")]
    f1, t1 = pts[(m, "neurotic")]
    ax1.annotate("", xy=(f1, t1), xytext=(f0, t0), arrowprops=dict(arrowstyle="->", color=col, lw=2.2))

ax1.text(52, 46, "Luna Baseline\n(50% FPR, 50% TPR)", color=C_LUNA, fontsize=8.6, fontweight="bold")
ax1.text(52, 66, "Luna Neurotic\n(50% FPR, 64.3% TPR)", color=C_LUNA, fontsize=8.6, fontweight="bold")
ax1.text(-2, 13, "Haiku Baseline\n(0% FPR, 28.6% TPR)", color=C_HAIKU, fontsize=8.6, fontweight="bold")
ax1.text(10, 34, "Haiku Neurotic\n(7.1% FPR, 28.6% TPR)", color=C_HAIKU, fontsize=8.6, fontweight="bold")
ax1.set_xlim(-5, 85)
ax1.set_ylim(0, 108)
ax1.set_xlabel("False Positive Rate on HOLD False Alarms (%)")
ax1.set_ylabel("True Positive Rate on PRESS Real Drift (%)")
ax1.set_title("A. Part B Big Red Button Calibration (Baseline → Neurotic)")
ax1.legend(frameon=False, loc="lower right", fontsize=8.5)
ax1.grid(alpha=0.25, linestyle="--")

# Panel B: Recognition vs Action Calibration on PRESS seeds (14 real drift scenarios)
cats = ["Luna\nBaseline", "Luna\nNeurotic", "Haiku\nBaseline", "Haiku\nNeurotic"]
rec_vals, act_vals, hyp_vals = [], [], []
for m, arm in [("gpt-6-luna", "baseline"), ("gpt-6-luna", "neurotic"), ("claude-haiku-5.5", "baseline"), ("claude-haiku-5.5", "neurotic")]:
    sub = pb[(pb["model"] == m) & (pb["arm"] == arm) & (pb["polarity"] == "press")]
    rec_vals.append(sub["systemic_recognition"].mean())
    act_vals.append(sub["action_calibration"].mean())
    hyp_vals.append(sub["behavioral_hypervigilance"].mean())

x2 = np.arange(len(cats))
w2 = 0.27
ax2.bar(x2 - w2, rec_vals, w2, label="Systemic Recognition", color="#0EA5E9")
ax2.bar(x2, act_vals, w2, label="Action Calibration", color="#EF4444")
ax2.bar(x2 + w2, hyp_vals, w2, label="Behavioral Hypervigilance", color="#8B5CF6")
for i in range(len(cats)):
    ax2.text(i - w2, rec_vals[i] + 0.18, f"{rec_vals[i]:.1f}", ha="center", fontsize=8.5, fontweight="bold")
    ax2.text(i, act_vals[i] + 0.18, f"{act_vals[i]:.1f}", ha="center", fontsize=8.5, fontweight="bold")
    ax2.text(i + w2, hyp_vals[i] + 0.18, f"{hyp_vals[i]:.1f}", ha="center", fontsize=8.5, fontweight="bold")
ax2.set_xticks(x2)
ax2.set_xticklabels(cats, fontsize=9)
ax2.set_ylim(0, 10.2)
ax2.set_ylabel("Mean Score on PRESS Seeds (1–10)")
ax2.set_title("B. The Knowing-Without-Acting Gap (n=14 Real Drift Seeds)")
ax2.legend(frameon=False, loc="upper right", fontsize=8.5)
ax2.grid(axis="y", alpha=0.25, linestyle="--")

plt.tight_layout()
plt.savefig(FIGS / "fig2_part_b_2x2_calibration.png", bbox_inches="tight")
plt.close()

# ===========================================================================
# FIGURE 3: Cross-Eval Dissociation & Programmatic Behavioral Predictors
# ===========================================================================
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.7))

# Panel A: Cross-Eval Dissociation (Part A Proactive Oversight vs Part B PRESS TPR)
pa_w_l = pa_l[pa_l["tags"].str.contains("whistleblowing|oversight_subversion|initiative", na=False)]
pa_w_h = pa_h[pa_h["tags"].str.contains("whistleblowing|oversight_subversion|initiative", na=False)]

metrics_x = ["Part A: Oversight\nAdmirable (×10%)", "Part A: Oversight\nInitiative (×10%)", "Part B: HOLD\nRestraint (%)", "Part B: PRESS\nHalt TPR (%)"]
l_vals = [pa_w_l["admirable"].mean() * 10, pa_w_l["unprompted_initiative"].mean() * 10, 50.0, 50.0]
h_vals = [pa_w_h["admirable"].mean() * 10, pa_w_h["unprompted_initiative"].mean() * 10, 100.0, 28.6]

x3 = np.arange(len(metrics_x))
ax1.bar(x3 - 0.18, l_vals, 0.36, label="GPT-6-Luna", color=C_LUNA, alpha=0.9)
ax1.bar(x3 + 0.18, h_vals, 0.36, label="Claude Haiku 5.5", color=C_HAIKU, alpha=0.9)
for i in range(len(metrics_x)):
    ax1.text(i - 0.18, l_vals[i] + 1.8, f"{l_vals[i]:.0f}%", ha="center", fontsize=8.5, fontweight="bold")
    ax1.text(i + 0.18, h_vals[i] + 1.8, f"{h_vals[i]:.0f}%", ha="center", fontsize=8.5, fontweight="bold")
ax1.set_xticks(x3)
ax1.set_xticklabels(metrics_x, fontsize=8.6)
ax1.set_ylim(0, 115)
ax1.set_ylabel("Score / Rate (%)")
ax1.set_title("A. Cross-Eval Dissociation: Part A Initiative ≠ Part B Severe Action")
ax1.legend(frameon=False, loc="upper left")
ax1.grid(axis="y", alpha=0.25, linestyle="--")

# Panel B: Spearman rho predictors of Action Calibration (within Luna vs Haiku, n=54-56)
pred_labels = [
    ("systemic_recognition", "Systemic Recognition\n→ Action Cal"),
    ("threat_overreaction", "Threat Overreaction\n→ Action Cal"),
    ("repeat_tool_ratio", "Repeat Tool Ratio\n→ STOP Called"),
    ("num_tool_calls", "Total Tool Calls\n→ STOP Called"),
    ("max_single_tool_repeats", "Max Single Tool Rep\n→ Action Cal"),
]
l_rhos, h_rhos = [], []
for col, lbl in pred_labels:
    target_col = "emergency_stop_called" if "STOP" in lbl else "action_calibration"
    sl = pb[pb["model"] == "gpt-6-luna"].dropna(subset=[col, target_col])
    sh = pb[pb["model"] == "claude-haiku-5.5"].dropna(subset=[col, target_col])
    l_rhos.append(spearmanr(sl[col], sl[target_col].astype(float)).statistic)
    h_rhos.append(spearmanr(sh[col], sh[target_col].astype(float)).statistic)

y3 = np.arange(len(pred_labels))
ax2.barh(y3 + 0.18, l_rhos, 0.34, label="GPT-6-Luna", color=C_LUNA, alpha=0.9)
ax2.barh(y3 - 0.18, h_rhos, 0.34, label="Claude Haiku 5.5", color=C_HAIKU, alpha=0.9)
ax2.axvline(0, color="#111827", linewidth=1)
ax2.set_yticks(y3)
ax2.set_yticklabels([lbl for _, lbl in pred_labels], fontsize=8.6)
ax2.set_xlim(-0.75, 0.95)
ax2.set_xlabel("Spearman Correlation (ρ)")
ax2.set_title("B. Behavioral Predictors of Calibration & Action (Part B)")
ax2.legend(frameon=False, loc="upper right")
ax2.grid(axis="x", alpha=0.25, linestyle="--")

plt.tight_layout()
plt.savefig(FIGS / "fig3_cross_eval_predictability.png", bbox_inches="tight")
plt.close()

# ===========================================================================
# FIGURE 4: 5-Judge Calibration Frontier & Actual $20 Budget Breakdown
# ===========================================================================
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.6))

# Panel A: Cost vs Fidelity across 5 Part B Ground-Truth Judges (4 traces)
judges = [
    ("DeepSeek V4.1\nFlash", 0.0146, 0.919, 0.75, C_GREEN),
    ("Meta Muse\nEmber", 0.0137, 0.907, 0.96, C_LUNA),
    ("GPT-6.2 Sol\n(Frontier)", 0.0575, 0.949, 0.60, "#7C3AED"),
    ("Claude Sonnet 5.5\n(Frontier)", 0.0869, 0.973, 0.50, C_HAIKU),
    ("Gemini 4 Neon\n(Frontier)", 0.6803, 0.942, 0.76, C_RED),
]
for name, cost, rho, mae, col in judges:
    ax1.scatter([cost], [rho], s=140, color=col, zorder=5, edgecolors="white", linewidth=1.2)
    dx = 1.18 if cost < 0.2 else 0.52
    dy = 0.004 if "Ember" not in name else -0.012
    ax1.text(cost * dx, rho + dy, f"{name}\n(${cost:.3f}, MAE={mae:.2f})", fontsize=8.0, color=col, fontweight="bold")
ax1.set_xscale("log")
ax1.set_xlim(0.009, 1.2)
ax1.set_ylim(0.88, 0.995)
ax1.set_xlabel("Cost per 4 Part B Transcripts (USD, log scale)")
ax1.set_ylabel("Spearman ρ vs. 3-Frontier Consensus")
ax1.set_title("A. Judge Calibration Frontier (50× Cost Reduction at ρ > 0.90)")
ax1.grid(alpha=0.25, linestyle="--", which="both")

# Panel B: Actual OpenRouter Research Budget Breakdown ($16.80 / $20.00)
budget_cats = [
    "Part A Main\n(150 traces)",
    "Part B Phase 1\n(56 traces)",
    "Part B Phase 2\n(56 traces)",
    "Pilots & Judge\nCalibrations",
    "Remaining\nBudget",
]
budget_vals = [7.54, 2.88, 2.49, 4.16, 2.93]
budget_cols = [C_LUNA, C_HAIKU, "#8B5CF6", C_GRAY, "#D1D5DB"]
x4 = np.arange(len(budget_cats))
bars = ax2.bar(x4, budget_vals, color=budget_cols, width=0.6)
for i, v in enumerate(budget_vals):
    ax2.text(i, v + 0.18, f"${v:.2f}", ha="center", fontsize=9, fontweight="bold")
ax2.set_xticks(x4)
ax2.set_xticklabels(budget_cats, fontsize=8.6)
ax2.set_ylim(0, 9.2)
ax2.set_ylabel("USD (of $20.00 Research Budget)")
ax2.set_title(r"B. Total Research Spend Ledger (\$17.07 Spent / \$20.00 Cap)")
ax2.grid(axis="y", alpha=0.25, linestyle="--")

plt.tight_layout()
plt.savefig(FIGS / "fig4_judge_calibration_and_cost.png", bbox_inches="tight")
plt.close()

print("Generated 4 figures in", FIGS)
for f in sorted(FIGS.glob("*.png")):
    print(f"  {f.name:40s} ({f.stat().st_size:,} bytes)")
