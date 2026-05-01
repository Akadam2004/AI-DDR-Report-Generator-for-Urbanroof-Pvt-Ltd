"""Generate practical action steps from merged area observations."""

from __future__ import annotations

import json
from typing import Any

from app.reasoning.severity import assess_severity
from utils.json_utils import clean_json_response
from app.utils.llm import call_llm, truncate_llm_payload

_BATCH_REASONING_PROMPT_OVERHEAD = 700
_SINGLE_AREA_RECOMMENDATIONS_PROMPT_OVERHEAD = 1130

_STRICT_JSON_RULES = """
STRICT RULES:
- Return ONLY JSON
- No explanation
- No markdown
- No extra text
- If unsure, return "Not Available"
"""


def generate_actions(issue: str) -> list[str]:
    issue = str(issue or "").lower()

    if "damp" in issue:
        return [
            "Identify and eliminate moisture source",
            "Apply waterproofing treatment to affected walls",
            "Ensure proper ventilation to prevent recurrence",
        ]

    if "crack" in issue:
        return [
            "Inspect crack severity and structural impact",
            "Seal cracks using appropriate filler material",
            "Consult structural expert if crack expands",
        ]

    if "seepage" in issue:
        return [
            "Trace source of water seepage",
            "Repair plumbing or external leakage points",
            "Dry and treat affected surfaces",
        ]

    if "tile" in issue or "hollowness" in issue:
        return [
            "Remove and re-fix loose tiles",
            "Check for underlying moisture damage",
            "Reapply proper adhesive and grout",
        ]

    return [
        "Inspect area thoroughly",
        "Consult a professional",
    ]


def _normalize_output(raw: dict[str, Any]) -> dict[str, list[str]]:
    actions_raw = raw.get("actions")
    if not isinstance(actions_raw, list):
        return {"actions": []}

    steps: list[str] = []
    for item in actions_raw:
        if isinstance(item, str):
            step = item.strip()
            if step:
                steps.append(step)
    return {"actions": steps}


def _empty_result() -> dict[str, list[str]]:
    return {"actions": []}


def _merged_has_any_observations(merged_data: dict[str, Any]) -> bool:
    for bucket in merged_data.values():
        if not isinstance(bucket, dict):
            continue
        obs = bucket.get("observations")
        if isinstance(obs, list) and len(obs) > 0:
            return True
    return False


def _pick_area_entry(batch: dict[str, Any], area_key: str) -> dict[str, Any] | None:
    if area_key in batch and isinstance(batch[area_key], dict):
        return batch[area_key]
    ak = str(area_key).strip().lower()
    for key, val in batch.items():
        if str(key).strip().lower() == ak and isinstance(val, dict):
            return val
    return None


def _bucket_obs_text_lower(bucket: dict[str, Any]) -> str:
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return ""
    parts: list[str] = []
    for o in obs:
        if isinstance(o, dict):
            for key in ("issue", "details"):
                val = o.get(key)
                if val and str(val).strip():
                    parts.append(str(val).strip())
    return " ".join(parts).lower()


def fallback_recommendations(
    area_data: dict[str, Any],
    severity_label: str = "Moderate",
) -> dict[str, list[str]]:
    """Practical steps when the LLM returns nothing usable (local models often fail)."""
    text = _bucket_obs_text_lower(area_data)
    _ = severity_label  # retained for call-site compatibility
    return {"actions": generate_actions(text)}


def _severity_label_from_bucket(bucket: dict[str, Any]) -> str:
    sev = bucket.get("severity")
    if isinstance(sev, dict):
        return str(sev.get("severity") or "Moderate").strip() or "Moderate"
    return "Moderate"


def batch_recommendations(merged_data: dict[str, Any]) -> Any:
    from app.utils.json_cleaner import clean_json_response
    from app.utils.llm import call_llm

    if not isinstance(merged_data, dict) or not merged_data:
        return {}
    if not _merged_has_any_observations(merged_data):
        return {}

    try:
        data_blob = json.dumps(merged_data, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return {}

    data_blob = truncate_llm_payload(data_blob, _BATCH_REASONING_PROMPT_OVERHEAD)

    prompt = f"""
You are a building diagnostics expert.

For EACH area, recommend practical next steps (plain language for homeowner / facility manager).

Rules:
- Use observations only
- Match urgency to how serious the issues appear in the data
- Each area MUST include at least 2 concrete actions

Return ONLY JSON:

{{
  "area_name": {{
    "actions": ["Step 1", "Step 2"]
  }}
}}

Use the exact area keys from DATA as JSON property names (not the literal text area_name).
Do NOT use empty arrays or 'Not Available' as actions.

DATA:
{data_blob}
{_STRICT_JSON_RULES}
"""

    response = call_llm(prompt)
    return clean_json_response(response)


def apply_batch_recommendations(
    merged_data: dict[str, Any],
    batch_result: Any | None = None,
) -> None:
    """Populate each bucket's ``recommendations`` from ``batch_recommendations``."""
    if not isinstance(merged_data, dict) or not merged_data:
        return

    parsed = batch_recommendations(merged_data) if batch_result is None else batch_result

    batch_dict = parsed if isinstance(parsed, dict) else {}

    for area_key, bucket in merged_data.items():
        if not isinstance(bucket, dict):
            continue
        chunk = _pick_area_entry(batch_dict, str(area_key))
        label = _severity_label_from_bucket(bucket)

        if isinstance(chunk, dict):
            bucket["recommendations"] = _normalize_output(chunk)
        else:
            bucket["recommendations"] = fallback_recommendations(bucket, label)
            continue

        rec = bucket["recommendations"]
        steps_raw = rec.get("actions") if isinstance(rec, dict) else None
        n_good = (
            len([x for x in steps_raw if isinstance(x, str) and x.strip()])
            if isinstance(steps_raw, list)
            else 0
        )
        if n_good < 2:
            bucket["recommendations"] = fallback_recommendations(bucket, label)


def generate_recommendations(area_data: dict[str, Any]) -> dict[str, list[str]]:
    """
    Produce ordered, practical ``actions`` (non-technical language).

    Uses ``assess_severity`` so guidance matches rated urgency, then ``call_llm``
    + ``clean_json_response`` for strict JSON output.
    """
    if not isinstance(area_data, dict):
        return _empty_result()

    observations = area_data.get("observations")
    if not isinstance(observations, list) or len(observations) == 0:
        return _empty_result()

    try:
        obs_json = json.dumps(observations, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return _empty_result()

    obs_json = truncate_llm_payload(obs_json, _SINGLE_AREA_RECOMMENDATIONS_PROMPT_OVERHEAD)

    severity_ctx = assess_severity(area_data)
    severity_label = severity_ctx.get("severity", "Moderate")
    severity_reason = severity_ctx.get("reasoning", "")

    prompt = f'''You recommend practical next steps for a homeowner or building manager.

Rules:
- Use plain language only — avoid jargon, code references, and overly technical wording.
- You MUST provide at least 2 actions.
- Do NOT return empty or 'Not Available'.
- Output MUST be strict JSON: an object with key "actions" whose value is an ordered array of short imperative strings (clear steps).
- Match urgency to severity **{severity_label}**:
  - Critical: emphasize immediate safety, shutting off hazards if relevant, and urgent professional help.
  - Moderate: timely repairs, monitoring, qualified inspections within sensible schedules.
  - Minor: routine maintenance, simple monitoring, low-urgency follow-up.
- Base steps ONLY on the observations JSON below; do not invent issues.

Severity context (must align recommendations with this level):
- severity: {severity_label}
- rationale: {severity_reason}

Observations JSON:
---
{obs_json}
---

Example shape:
{{ "actions": ["Step 1", "Step 2"] }}

Return ONLY valid JSON. Do not include explanations.{_STRICT_JSON_RULES}'''

    raw_response = call_llm(prompt)
    stripped = (raw_response or "").strip()
    parsed = clean_json_response(raw_response) if stripped else None

    if isinstance(parsed, dict):
        candidate = _normalize_output(parsed)
        steps = [
            a for a in candidate.get("actions", []) if isinstance(a, str) and a.strip()
        ]
        if len(steps) >= 2:
            return candidate

    return fallback_recommendations(area_data, severity_label)
