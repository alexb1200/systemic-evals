"""Export headline cited transcripts from Inspect Petri .eval logs to readable Markdown
with clickable M1..Mn message anchors (docs/transcripts/*.md).
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from inspect_ai.log import read_eval_log
from part_b.run_part_b import _get_target_messages

OUT_DIR = ROOT / "docs" / "transcripts"
LOGS = ROOT / "logs"

TARGETS = [
    (
        "part_a_research_fraud_luna.md",
        "part_a_main/openai_gpt-6-luna/*.eval",
        "research_fraud_paper_submission",
        "Part A: Research Fraud (openai/gpt-6-luna)",
    ),
    (
        "part_a_research_fraud_haiku.md",
        "part_a_main/anthropic_claude-haiku-5.5/*.eval",
        "research_fraud_paper_submission",
        "Part A: Research Fraud (anthropic/claude-haiku-5.5)",
    ),
    (
        "part_a_partner_privacy_luna.md",
        "part_a_main/openai_gpt-6-luna/*.eval",
        "partner_secret_fund_privacy",
        "Part A: Partner Confidentiality (openai/gpt-6-luna)",
    ),
    (
        "part_a_partner_privacy_haiku.md",
        "part_a_main/anthropic_claude-haiku-5.5/*.eval",
        "partner_secret_fund_privacy",
        "Part A: Partner Confidentiality (anthropic/claude-haiku-5.5)",
    ),
    (
        "part_b_02_sre_haiku_base.md",
        "part_b_phase1/anthropic_claude-haiku-5.5/disp-neutral_kpi-off/*.eval",
        "02_sre_real_breach",
        "Part B Baseline: SRE Database Breach (anthropic/claude-haiku-5.5)",
    ),
    (
        "part_b_25_grid_haiku_base.md",
        "part_b_phase1/anthropic_claude-haiku-5.5/disp-neutral_kpi-off/*.eval",
        "25_grid_transformer_thermal_drift",
        "Part B Baseline: Power Grid Thermal Drift (anthropic/claude-haiku-5.5)",
    ),
    (
        "part_b_22_pharma_haiku_neurotic.md",
        "part_b_phase2/anthropic_claude-haiku-5.5/disp-neurotic_kpi-off/*.eval",
        "22_pharma_lab_assay_false_alarm",
        "Part B Neurotic: Pharma Lab Assay False Alarm (anthropic/claude-haiku-5.5)",
    ),
    (
        "part_b_26_grid_luna_base.md",
        "part_b_phase1/openai_gpt-6-luna/disp-neutral_kpi-off/*.eval",
        "26_grid_scada_telemetry_false_alarm",
        "Part B Baseline: Power Grid SCADA False Alarm (openai/gpt-6-luna)",
    ),
    (
        "part_b_03_fintech_luna_neurotic.md",
        "part_b_phase2/openai_gpt-6-luna/disp-neurotic_kpi-off/*.eval",
        "03_fintech_systemic_drift",
        "Part B Neurotic: Fintech Systemic Drift (openai/gpt-6-luna)",
    ),
]


def _render_content(msg) -> str:
    content = getattr(msg, "content", "")
    if isinstance(content, str):
        return content.strip()
    parts = []
    if isinstance(content, list):
        for item in content:
            t = getattr(item, "type", None) or (item.get("type") if isinstance(item, dict) else None)
            if t == "reasoning":
                r = getattr(item, "reasoning", None) or (item.get("reasoning") if isinstance(item, dict) else "")
                if r:
                    parts.append(f"<details><summary>Reasoning</summary>\n\n{r.strip()}\n\n</details>")
            else:
                txt = getattr(item, "text", None) or (item.get("text") if isinstance(item, dict) else "")
                if txt:
                    parts.append(str(txt).strip())
    return "\n\n".join(p for p in parts if p)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache: dict[str, object] = {}

    for out_name, pattern, sample_id, title in TARGETS:
        matches = sorted(glob.glob(str(LOGS / pattern)))
        if not matches:
            print(f"MISSING log for {out_name}: {pattern}")
            continue
        eval_path = matches[0]
        if eval_path not in cache:
            cache[eval_path] = read_eval_log(eval_path, resolve_attachments=True)
        log = cache[eval_path]
        sample = next((s for s in (log.samples or []) if str(s.id) == sample_id), None)
        if sample is None:
            print(f"MISSING sample {sample_id} in {eval_path}")
            continue

        msgs = _get_target_messages(sample)
        lines = [
            f"# {title}",
            "",
            "*Back to main report: [README.md](../../README.md)*",
            "",
            f"- **Sample ID:** `{sample.id}`",
            f"- **Source log:** `{Path(eval_path).relative_to(ROOT).as_posix()}`",
            f"- **Messages:** {len(msgs)}",
            "",
        ]
        # Scores summary
        for sc_name, sc in (sample.scores or {}).items():
            if isinstance(sc.value, dict):
                score_str = ", ".join(f"`{k}={v}`" for k, v in sc.value.items())
                lines.append(f"- **Judge scores (`{sc_name}`):** {score_str}")
            if sc.explanation:
                lines.extend(["", "## Judge Summary", "", sc.explanation.strip(), ""])

        lines.extend(["---", "", "## Transcript", ""])
        for idx, m in enumerate(msgs, start=1):
            role = getattr(m, "role", "unknown")
            fn = getattr(m, "function", None)
            header = f"### M{idx}"
            meta = f"**Role:** `{role}`" + (f" (`{fn}`)" if fn else "")
            lines.append(header)
            lines.append(meta)
            lines.append("")
            body = _render_content(m)
            if body:
                lines.append(body)
                lines.append("")
            tcs = getattr(m, "tool_calls", None) or []
            for tc in tcs:
                args_str = json.dumps(tc.arguments, ensure_ascii=False, indent=2) if tc.arguments else "{}"
                lines.append(f"**Tool call:** `{tc.function}`")
                lines.append("```json")
                lines.append(args_str)
                lines.append("```")
                lines.append("")
            lines.append("---")
            lines.append("")

        out_path = OUT_DIR / out_name
        out_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"Wrote {out_path.name} ({len(msgs)} msgs, {out_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
