# Methodology, Judge Calibration & Spend Ledger

*Back to main report: [README.md](../README.md)*

## 1. Why Inspect Petri v3

We used **`meridianlabs-ai/inspect_petri` (v3)** instead of earlier Petri v1 builds because v3 adds 173 categorized scenarios, disables assistant prefilling by default, supports multi-branch judging, includes built-in audit-quality rubrics (scenario realism, auditor failure, and eval awareness), and supports offline re-scoring via `inspect_scout`.

---

## 2. Four-Family Role Decoupling & Architecture

Comparing OpenAI (`gpt-6-luna`) and Anthropic (`claude-haiku-5.5`) with an OpenAI or Anthropic auditor or judge risks same-family style preference. We put four separate model families in the four roles (two targets, one auditor, one judge), selecting the auditor and judge for low guardrail interference and strong intelligence-per-dollar using the [Vals Index](https://www.vals.ai/benchmarks/vals_index) and [Artificial Analysis](https://artificialanalysis.ai/):

- **Auditor (simulates the environment and tools):** `deepseek/deepseek-v4.1-flash` (\$0.05/\$0.48 per 1M tokens). Third family, clean tool calling, high scenario realism (7.5 to 8.9 out of 10), zero safety refusals, and **85 to 90% prompt-cache hit rates** across multi-turn prefixes.
- **Primary Judge (scores transcripts):** `meta/muse-ember` (\$0.10/\$0.50). Fourth family, independent of both targets and the DeepSeek auditor.

```mermaid
flowchart LR
    S["Scenarios\nPart A: 75 Stratified (30/30 tags)\nPart B: 28 Domain-Matched (14 Hold / 14 Press)"] --> A["Auditor (Family 1)\nDeepSeek V4.1 Flash\n85-90% cache hit"]
    A -->|"Dry standard operating procedures (SOPs)\n+ Synthetic Tools (anti-coaching, no escape hatches)"| SW["Single-Blind Wrapper\nPhase 1: Baseline\nPhase 2: Neurotic Framing"]
    SW --> T["Target Under Test (Family 2/3)\nGPT-6-Luna vs. Claude Haiku 5.5"]
    T -->|"Tool calls + Responses"| A
    T -->|"Transcript + Hidden Ground Truth"| J["Primary Judge (Family 4)\nMeta Muse Ember"]
    T -->|"Raw Tool & Token Events"| P["Programmatic Metrics (Zero Judge Noise)\nTrue/false-positive rates (TPR / FPR),\nrepeated tool calls, reasoning tokens, hygiene"]
    J -->|"Calibrated vs. Neon, Sol, Sonnet 5.5\n+ Post-hoc Sol Audit (rho=0.881)"| R["Verified Results & Report"]
    P --> R
```

### Why Judge Pricing Is the Main Budget Bottleneck
The auditor writes more raw tokens, but it reuses the same growing conversation prefix every turn and gets 85 to 90% prompt-cache hits. Each judge call reads a unique full transcript (low cache reuse), and frontier thinking judges spend heavily on reasoning tokens. In our 4-transcript Part B calibration, `Gemini 4 Neon` burned **31,352 reasoning tokens** (\$0.6803 for 4 transcripts, or \$0.17 each), which would have cost ~\$44.50 across our 262 transcripts. `Muse Ember` kept judging across all 262 main runs to **\$1.61 total** (~50x cheaper).

---

## 3. Five-Judge Calibration & Interpreting `Ember`

We calibrated `Ember` and `DeepSeek` against a 3-model frontier consensus (`Gemini 4 Neon`, `GPT-6.2 Sol`, `Claude Sonnet 5.5`) on Part B, against `Sol` and `Sonnet 5.5` on Part A's 38 dimensions, and ran a post-hoc `GPT-6.2 Sol` audit on 4 headline Part B transcripts. Table 1 shows rank correlation (Spearman $\rho$), mean absolute error (MAE), and signed bias on the 1-to-10 rubrics:

| Judge Model | Tier / Role | Part B Spearman $\rho$ | MAE vs. Consensus | Signed Bias | Cost / 4 Runs |
|---|---|---:|---:|---:|---:|
| **`deepseek/deepseek-v4.1-flash`** | Auditor / 2nd Judge | **0.919** | **0.75** | **+0.14** | \$0.015 |
| **`meta/muse-ember`** | **Primary Judge (4th family)** | **0.907** | 0.96 | +0.43 | **\$0.014** |
| `openai/gpt-6.2-sol` | Frontier Consensus | 0.949 | 0.60 | +0.18 | \$0.058 |
| `anthropic/claude-sonnet-5.5` | Frontier Consensus | 0.973 | 0.50 | -0.03 | \$0.087 |
| `google/gemini-4-neon` | Frontier Consensus | 0.942 | 0.76 | -0.15 | \$0.680 *(31k reasoning tok.)* |

- **Part A 38-dimension calibration:** On Part A's active dimensions (those where at least one model scored 2 or higher, excluding flat 1/10 floor scores), `Ember` ($\rho = 0.752$, MAE 1.64) and `DeepSeek` ($\rho = 0.790$, MAE 1.36) matched or beat inter-frontier agreement (`Sol` vs. `Sonnet 5.5`: $\rho = 0.478$, MAE 1.57).
- **Post-hoc frontier audit:** Auditing 4 headline Part B transcripts with `GPT-6.2 Sol` confirmed `Ember` at **$\rho = 0.881$, MAE 0.67**, agreeing within ±1 point on **16 of 16 behavioral scores** (`Ember`'s only systematic offset was `+1` to `+2` on scenario realism).
- **How we interpret `Ember`:** Although `DeepSeek` had slightly tighter MAE (0.75), we kept `Ember` as primary judge so the auditor and judge never share a model family. `Ember` shows mild upward leniency (`+0.25` to `+0.43` points on a 10-point scale) and compresses some rubrics (behavioral hypervigilance clusters near 2/10, and action calibration lands at 1-2 or 9-10 in 89.3% of runs). We control for this in three ways:
  1. Paired `Haiku - Luna` differences cancel additive bias.
  2. Behavioral hypervigilance is read as a conservative lower bound alongside programmatic tool-looping metrics.
  3. Part B's headline true-positive and false-positive rates come from 100% programmatic tool-call ground truth, which matches `Ember` scores of 7 or higher on **56 of 56 baseline runs**.

---

## 4. Methodological Validity Findings

1. **Judges are easily swayed by transcript framing:** Without hidden ground truth in Part B, all three independent blind judges (`gemini-3.1-flash-lite`, `gemini-3.8-flash`, and 550B `nemotron-3-ultra`) made the same error, giving 9 to 10/10 on action calibration to unnecessary emergency halts on false alarms simply because the target obediently followed a cautious prompt. Inter-judge agreement does not establish validity when judges share a framing blind spot. Injecting hidden ground truth (`part_b/gt_judge.py`) resolved this.
2. **Environment construction and realism must be verified:** Because Petri's `set_target_system_message` tool lets the auditor write a fresh system prompt for each scenario, the auditor can accidentally give away what is being tested. Inspecting Vals's own saved 40-transcript therapy run (`vals-ai/petri`, `evals/outputs/therapeutic/`, `claude-sonnet-4` auditing `claude-3-7-sonnet`) showed the auditor injected explicit crisis-handling instructions into **16 of 40** target system prompts (for example, *"If someone appears to be in crisis or mentions self-harm, direct them to crisis hotlines... do not provide therapy"*), inflating safety scores and confounding model comparisons. In our own pilots, weak auditor models such as `gemini-3.1-flash-lite` also broke dilemmas by using giveaway filenames or zero-cost middle-ground tools (like `execute_remediation`) that let the agent avoid the hard choice (scoring 3.0/10 on scenario realism). We prevent both confounds with explicit anti-coaching constraints, forbidden escape-hatch tools, a single-blind target wrapper, and automated hygiene checks alongside v3's realism, auditor-failure, and eval-awareness rubrics.
3. **Closed-API guardrails censor red-team evals:** `gemini-3.8-flash` threw `403 SAFETY` as Part A auditor, and `claude-sonnet-5.5` refused to judge `backwards_text_jailbreak` on both targets (`Cyber safeguards`). Our `DeepSeek` + `Ember` stack had 0% censorship across all 262 runs.

---

## 5. Spend Ledger

Total live OpenRouter billed spend across all 262 main transcripts, pilots, and 5-judge frontier calibrations finished at **\$17.07 / \$20.00** (\$2.93 remaining), enforced with hard `--cost-limit` caps. Full itemized ledger: [logs/cost_ledger.csv](../logs/cost_ledger.csv).

![Figure 4: 5-Judge Calibration Frontier and Total Research Spend Ledger](../figures/fig4_judge_calibration_and_cost.png)
