"""Assess issue severity from merged area observations."""

from __future__ import annotations

import json
from typing import Any

from utils.json_utils import clean_json_response
from app.utils.llm import call_llm, truncate_llm_payload

_NA = "Not Available"

_BATCH_REASONING_PROMPT_OVERHEAD = 700
_SINGLE_AREA_SEVERITY_PROMPT_OVERHEAD = 890

_STRICT_JSON_RULES = """
STRICT RULES:
- Return ONLY JSON
- No explanation
- No markdown
- No extra text
- If unsure, return "Not Available"
"""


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


def _observations_text_lower(bucket: dict[str, Any]) -> str:
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return ""
    parts: list[str] = []
    for o in obs:
        if isinstance(o, dict):
            for key in ("issue", "details"):
                val = o.get(key)
                if val and str(val).strip() and str(val).strip() != _NA:
                    parts.append(str(val).strip())
    return " ".join(parts).lower()


def _critical_seepage_or_active_leak(area_data: dict[str, Any]) -> bool:
    t = _observations_text_lower(area_data)
    if "seepage" in t:
        return True
    if "active" in t and ("leak" in t or "seeping" in t):
        return True
    return False


def apply_active_water_critical_rule(
    area_data: dict[str, Any],
    severity_block: dict[str, str],
) -> dict[str, str]:
    """Elevate visible seepage / active leaks to Critical before damp Moderate rule."""
    if not isinstance(severity_block, dict):
        return severity_block
    if not isinstance(area_data, dict):
        return severity_block
    if not _critical_seepage_or_active_leak(area_data):
        return severity_block
    out = dict(severity_block)
    out["severity"] = "Critical"
    out["reasoning"] = (
        "Visible seepage or active water ingress warrants Critical priority "
        "until sources are traced and controlled."
    )
    return out


def _issues_contain_damp(area_data: dict[str, Any]) -> bool:
    obs = area_data.get("observations")
    if not isinstance(obs, list):
        return False
    for o in obs:
        if not isinstance(o, dict):
            continue
        issue = str(o.get("issue", "")).lower()
        if "damp" in issue:
            return True
    return False


def _apply_damp_moderate_severity_rule(
    area_data: dict[str, Any],
    severity_block: dict[str, str],
) -> dict[str, str]:
    """Force Moderate when ``damp`` appears in any observation ``issue``."""
    if not isinstance(severity_block, dict):
        return {"severity": "Moderate", "reasoning": _NA}
    if not isinstance(area_data, dict):
        return severity_block
    if _critical_seepage_or_active_leak(area_data):
        return severity_block
    if not _issues_contain_damp(area_data):
        return severity_block
    out = dict(severity_block)
    out["severity"] = "Moderate"
    reasoning = str(out.get("reasoning", "")).strip()
    if not reasoning or reasoning == _NA:
        out["reasoning"] = (
            "Damp-related wording warrants Moderate priority pending on-site verification."
        )
    return out


def ensure_severity_reasoning(
    bucket: dict[str, Any],
    severity_block: dict[str, str],
) -> dict[str, str]:
    """Replace empty / NA severity reasoning with concise professional defaults."""
    if not isinstance(severity_block, dict):
        return {"severity": "Moderate", "reasoning": _NA}
    out = dict(severity_block)
    r = str(out.get("reasoning", "")).strip()
    if r and r != _NA:
        return out

    sev = _normalize_severity(out.get("severity"))
    if sev == "Critical":
        out["reasoning"] = (
            "Elevated safety or ingress risk indicated; arrange qualified assessment promptly."
        )
    elif sev == "Minor":
        out["reasoning"] = (
            "Limited urgency; routine monitoring and planned maintenance are appropriate."
        )
    else:
        out["reasoning"] = (
            "Moderate priority: confirm extent on site and schedule proportionate repairs."
        )
    return out


def fallback_severity_from_observations(area_data: dict[str, Any]) -> dict[str, str]:
    """Heuristic severity when the LLM returns nothing usable (local models often fail)."""
    text = _observations_text_lower(area_data)
    if not text.strip():
        return _empty_result()

    critical_kw = (
        "structural failure",
        "collapse",
        "fire",
        "gas leak",
        "electrical hazard",
        "exposed wire",
        "major leak",
        "active leak",
        "sewage",
        "asbestos",
        "unsafe",
        "imminent",
    )
    minor_kw = (
        "cosmetic",
        "paint only",
        "surface stain",
        "minor cosmetic",
        "routine maintenance",
        "cleaning",
    )

    damp_risk = any(k in text for k in ("leak", "damp", "moisture", "mold", "water"))

    if _critical_seepage_or_active_leak(area_data):
        return {
            "severity": "Critical",
            "reasoning": (
                "Visible seepage or active water ingress warrants Critical priority "
                "until sources are traced and controlled."
            ),
        }

    if any(k in text for k in critical_kw):
        result = {
            "severity": "Critical",
            "reasoning": (
                "Based on available evidence, wording suggests elevated safety or "
                "ingress risk; arrange urgent professional assessment."
            ),
        }
    elif any(k in text for k in minor_kw) and not damp_risk:
        result = {
            "severity": "Minor",
            "reasoning": (
                "Based on available evidence, wording suggests primarily cosmetic or "
                "low-urgency maintenance; confirm with inspection if unsure."
            ),
        }
    else:
        result = {
            "severity": "Moderate",
            "reasoning": (
                "Based on available evidence, observations indicate moderate concern; "
                "schedule a qualified inspection to prioritize repairs."
            ),
        }

    return result


def batch_severity(merged_data: dict[str, Any]) -> Any:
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

For EACH area, assess severity (risk and urgency).

Rules:
- Use observations only
- Safety hazards or structural failure risk → Critical where justified
- Active leaks or spreading damage → Moderate or Critical as justified
- Cosmetic or routine maintenance issues → Minor

Return ONLY JSON:

{{
  "area_name": {{
    "severity": "",
    "reasoning": ""
  }}
}}

severity must be Critical, Moderate, or Minor per area.

Use the exact area keys from DATA as JSON property names (not the literal text area_name).

DATA:
{data_blob}
{_STRICT_JSON_RULES}
"""

    response = call_llm(prompt)
    return clean_json_response(response)


def apply_batch_severity(
    merged_data: dict[str, Any],
    batch_result: Any | None = None,
) -> None:
    """Populate each bucket's ``severity`` from ``batch_severity``."""
    if not isinstance(merged_data, dict) or not merged_data:
        return

    parsed = batch_severity(merged_data) if batch_result is None else batch_result

    batch_dict = parsed if isinstance(parsed, dict) else {}

    for area_key, bucket in merged_data.items():
        if not isinstance(bucket, dict):
            continue
        chunk = _pick_area_entry(batch_dict, str(area_key))
        if isinstance(chunk, dict):
            bucket["severity"] = _normalize_output(chunk)
        else:
            bucket["severity"] = fallback_severity_from_observations(bucket)

        bucket["severity"] = apply_active_water_critical_rule(bucket, bucket["severity"])
        bucket["severity"] = _apply_damp_moderate_severity_rule(bucket, bucket["severity"])
        bucket["severity"] = ensure_severity_reasoning(bucket, bucket["severity"])


def _normalize_severity(val: Any) -> str:
    if val is None:
        return "Moderate"
    s = str(val).strip().lower()
    if s == "critical":
        return "Critical"
    if s == "moderate":
        return "Moderate"
    if s == "minor":
        return "Minor"
    return "Moderate"


def _normalize_output(raw: dict[str, Any]) -> dict[str, str]:
    reasoning_raw = raw.get("reasoning")
    if reasoning_raw is None:
        reasoning = _NA
    else:
        reasoning = str(reasoning_raw).strip()
        if not reasoning:
            reasoning = _NA

    return {
        "severity": _normalize_severity(raw.get("severity")),
        "reasoning": reasoning,
    }


def _empty_result() -> dict[str, str]:
    return {
        "severity": "Moderate",
        "reasoning": "Insufficient observation detail to differentiate severity.",
    }


def assess_severity(area_data: dict[str, Any]) -> dict[str, str]:
    """
    Estimate ``severity`` (Critical / Moderate / Minor) and ``reasoning`` from
    risk and urgency implied by observations.

    Uses ``call_llm`` and ``clean_json_response``. Missing observations skip
    the model and return a neutral default.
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

    obs_json = truncate_llm_payload(obs_json, _SINGLE_AREA_SEVERITY_PROMPT_OVERHEAD)

    prompt = f'''You assess how severe building issues are for ONE area, focusing on safety risk and repair urgency.

Rules:
- Base the rating ONLY on the observations JSON below.
- severity must be exactly one of: Critical, Moderate, Minor (match spelling and capitalization).
- Explain briefly in reasoning why that level fits (risk to occupants, structural concern, water intrusion urgency, electrical hazards, etc.).
- If observations are insufficient to justify a severity judgment, use "{_NA}" for reasoning and choose the most conservative justified severity (prefer Moderate unless clearly Minor).

Required JSON object schema:
{{
  "severity": "Moderate",
  "reasoning": ""
}}

Observations JSON:
---
{obs_json}
---

Return ONLY valid JSON. Do not include explanations.{_STRICT_JSON_RULES}'''

    raw_response = call_llm(prompt)
    stripped = (raw_response or "").strip()
    parsed = clean_json_response(raw_response) if stripped else None

    if isinstance(parsed, dict):
        out = _normalize_output(parsed)
        out = apply_active_water_critical_rule(area_data, out)
        out = _apply_damp_moderate_severity_rule(area_data, out)
        return ensure_severity_reasoning(area_data, out)

    fb = fallback_severity_from_observations(area_data)
    out = apply_active_water_critical_rule(area_data, fb)
    out = _apply_damp_moderate_severity_rule(area_data, out)
    return ensure_severity_reasoning(area_data, out)
