"""Infer probable root cause from merged area observations."""

from __future__ import annotations

import json
from typing import Any

from utils.json_utils import clean_json_response
from app.processors.normalizer import normalize_area
from app.utils.llm import call_llm, truncate_llm_payload

_NA = "Not Available"

_BATCH_REASONING_PROMPT_OVERHEAD = 700
_SINGLE_AREA_ROOT_CAUSE_PROMPT_OVERHEAD = 780

_STRICT_JSON_RULES = """
STRICT RULES:
- Return ONLY JSON
- No explanation
- No markdown
- No extra text
- If unsure, return "Not Available"
"""


def bucket_has_thermal_confirmation(bucket: dict[str, Any]) -> bool:
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return False
    for o in obs:
        if not isinstance(o, dict):
            continue
        if "thermal confirmation" in str(o.get("issue", "")).lower():
            return True
    return False


def generate_reasoning(
    issue: str,
    details: str = "",
    thermal_linked: bool = False,
) -> str:
    """Deterministic reasoning lines from observation wording (local / fallback paths)."""
    text = f"{issue or ''} {details or ''}".strip().lower()

    plumbing_related = any(
        k in text for k in ("plumbing", "plumb", "leak", "seepage", "pipe", "drain")
    )

    if "damp" in text:
        base = (
            "Dampness observed at skirting level indicates moisture movement from "
            "floor or adjacent walls."
        )
    elif "crack" in text:
        base = (
            "Cracks suggest structural stress or material expansion due to "
            "environmental exposure."
        )
    elif "seepage" in text or "leak" in text:
        base = (
            "Presence of seepage indicates active water penetration likely from "
            "plumbing or external sources."
        )
    elif "tile" in text or "hollowness" in text:
        base = (
            "Tile hollowness indicates poor bonding or moisture-related degradation "
            "beneath tiles."
        )
    else:
        base = (
            "Requires further verification; presentation is consistent with material "
            "degradation or environmental exposure."
        )

    if "damp" in text and plumbing_related:
        base = base.rstrip() + " Dampness may be aggravated by plumbing leakage."

    if thermal_linked and ("damp" in text or "moisture" in text):
        base = base.rstrip() + " Thermal imaging supports this observation."

    return base


_GENERIC_MOISTURE_ROOTS = frozenset(
    {
        "water ingress",
        "moisture ingress",
        "moisture ingress or water seepage",
    }
)

# Slight wording variation for generic moisture causes (area section already names the zone).
_MOISTURE_ROOT_CAUSE_BY_AREA: dict[str, str] = {
    "bedroom": "localized moisture ingress",
    "master bedroom": "localized moisture ingress",
    "hall": "moisture migration from adjacent walls",
    "kitchen": "water exposure-related moisture ingress",
}


def _area_key_for_diversify(bucket: dict[str, Any]) -> str:
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return ""
    for o in obs:
        if not isinstance(o, dict):
            continue
        raw = o.get("area")
        if raw is None:
            continue
        s = str(raw).strip()
        if s and s.lower() != _NA.lower():
            return normalize_area(s)
    return ""


def diversify_generic_moisture_root_cause(
    rc: dict[str, str], area_key: str
) -> dict[str, str]:
    if not isinstance(rc, dict):
        return rc
    phrase = str(rc.get("root_cause", "")).strip()
    if not phrase or phrase == _NA:
        return rc
    if phrase.lower() not in _GENERIC_MOISTURE_ROOTS:
        return rc
    repl = _MOISTURE_ROOT_CAUSE_BY_AREA.get(str(area_key).strip().lower())
    if not repl:
        return rc
    out = dict(rc)
    out["root_cause"] = repl
    return out


def fallback_root_cause(issue: str, details: str = "", area_hint: str = "") -> str:
    _ = area_hint
    blob = f"{issue} {details}".lower()

    if "damp" in blob:
        return "Moisture ingress or water seepage"
    if any(k in blob for k in ("seepage", "leak", "plumbing", "pipe", "drain")):
        return "Plumbing or envelope water ingress"
    if "crack" in blob:
        return "External wall stress or structural expansion"
    if "tile" in blob:
        return "Tile joint degradation due to moisture"

    return "Moisture or finish degradation (confirm ingress paths on site)"


def append_localized_llm_root_cause(rc: dict[str, str], area_hint: str) -> dict[str, str]:
    _ = area_hint
    return dict(rc) if isinstance(rc, dict) else rc


STRUCTURAL_CAUSE_PHRASES = (
    "external wall stress",
    "structural expansion",
    "wall stress",
)


def _evidence_blob_lower(bucket: dict[str, Any]) -> str:
    issue_txt, details_txt = _issue_details_from_bucket(bucket)
    return f"{issue_txt} {details_txt}".strip().lower()


def derive_confidence_from_bucket(bucket: dict[str, Any]) -> str:
    """Deterministic confidence from observation wording (no arbitrary High/Low)."""
    blob = _evidence_blob_lower(bucket)
    if not blob or blob.strip() == _NA.lower():
        return "Low"
    high_kw = (
        "collapse",
        "fire",
        "gas leak",
        "electrical hazard",
        "unsafe",
        "imminent",
    )
    if any(k in blob for k in high_kw):
        return "High"
    medium_kw = (
        "seepage",
        "leak",
        "damp",
        "moisture",
        "water",
        "crack",
        "structural",
        "plumbing",
        "tile",
    )
    if any(k in blob for k in medium_kw):
        return "Medium"
    return "Low"


def coerce_root_cause_for_water_vs_structure(
    bucket: dict[str, Any],
    rc: dict[str, str],
    area_hint: str = "",
) -> dict[str, str]:
    """
    Prevent structural root-cause labels when evidence points to moisture /
    plumbing without structural cues (e.g. seepage misclassified as wall stress).
    """
    if not isinstance(rc, dict):
        return rc
    blob = _evidence_blob_lower(bucket)
    has_structure_evidence = "crack" in blob or "structural stress" in blob
    has_water_evidence = any(
        k in blob
        for k in (
            "seepage",
            "leak",
            "damp",
            "moisture",
            "water stain",
            "wet ",
            "plumbing",
            "pipe",
            "drain",
        )
    )
    rc_lower = str(rc.get("root_cause", "")).lower()
    looks_structural_label = any(p in rc_lower for p in STRUCTURAL_CAUSE_PHRASES)

    out = dict(rc)
    if has_water_evidence and not has_structure_evidence and looks_structural_label:
        itxt, dtxt = _issue_details_from_bucket(bucket)
        out["root_cause"] = fallback_root_cause(itxt, dtxt, area_hint)
    return out


def _issues_text_from_bucket(bucket: dict[str, Any]) -> str:
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return ""
    parts: list[str] = []
    for o in obs:
        if isinstance(o, dict):
            issue = o.get("issue", "")
            if issue and str(issue).strip() and issue != _NA:
                parts.append(str(issue).strip())
    return " ".join(parts)


def _issue_details_from_bucket(bucket: dict[str, Any]) -> tuple[str, str]:
    """Aggregate ``issue`` and ``details`` (plus thermal anomaly text) for reasoning."""
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return "", ""
    issues: list[str] = []
    details_parts: list[str] = []
    for o in obs:
        if not isinstance(o, dict):
            continue
        issue = o.get("issue", "")
        if issue and str(issue).strip() and str(issue).strip() != _NA:
            issues.append(str(issue).strip())
        det = o.get("details", "")
        if det and str(det).strip() and str(det).strip() != _NA:
            details_parts.append(str(det).strip())
        therm = o.get("temperature_anomaly", "")
        if therm and str(therm).strip() and str(therm).strip() != _NA:
            details_parts.append(str(therm).strip())
    return " ".join(issues), " ".join(details_parts)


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


def batch_root_cause(merged_data: dict[str, Any]) -> Any:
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

For EACH area, determine probable root cause.

Rules:
- Use observations only
- If moisture/damp → water ingress
- If cracks → structural issue
- If unclear → suggest most likely cause

Return ONLY JSON:

{{
  "area_name": {{
    "root_cause": "",
    "reasoning": "",
    "confidence": "High/Medium/Low"
  }}
}}

Use the exact area keys from DATA as JSON property names (not the literal text area_name).

DATA:
{data_blob}
{_STRICT_JSON_RULES}
"""

    response = call_llm(prompt)
    return clean_json_response(response)


def apply_batch_root_causes(
    merged_data: dict[str, Any],
    batch_result: Any | None = None,
) -> None:
    """Populate each bucket's ``root_cause`` from ``batch_root_cause``."""
    if not isinstance(merged_data, dict) or not merged_data:
        return

    parsed = batch_root_cause(merged_data) if batch_result is None else batch_result

    batch_dict = parsed if isinstance(parsed, dict) else {}

    result = merged_data
    for area, bucket in result.items():
        if not isinstance(bucket, dict):
            continue
        chunk = _pick_area_entry(batch_dict, str(area))

        normalized = None
        llm_output = ""
        used_llm = False
        if isinstance(chunk, dict):
            normalized = _normalize_output(chunk)
            llm_output = normalized["root_cause"]
            used_llm = bool(llm_output and llm_output != _NA)

        if not llm_output or llm_output == _NA:
            issue = _issues_text_from_bucket(bucket)
            _it, _dt = _issue_details_from_bucket(bucket)
            if not issue.strip():
                bucket["root_cause"] = _empty_result()
            else:
                bucket["root_cause"] = {
                    "root_cause": fallback_root_cause(_it, _dt, str(area)),
                    "reasoning": _NA,
                    "confidence": "Low",
                }
        else:
            bucket["root_cause"] = normalized

        rc = bucket.get("root_cause")
        if isinstance(rc, dict):
            rc = coerce_root_cause_for_water_vs_structure(bucket, rc, str(area))
            if used_llm:
                rc = append_localized_llm_root_cause(rc, str(area))
            rc = diversify_generic_moisture_root_cause(rc, str(area))
            issue_txt, details_txt = _issue_details_from_bucket(bucket)
            rc["reasoning"] = generate_reasoning(
                issue_txt,
                details_txt,
                bucket_has_thermal_confirmation(bucket),
            )
            rc["confidence"] = derive_confidence_from_bucket(bucket)
            bucket["root_cause"] = rc


def _normalize_confidence(val: Any) -> str:
    if val is None:
        return "Low"
    s = str(val).strip().lower()
    if s == "high":
        return "High"
    if s == "medium":
        return "Medium"
    if s == "low":
        return "Low"
    return "Low"


def _normalize_output(raw: dict[str, Any]) -> dict[str, str]:
    def pick(key: str) -> str:
        v = raw.get(key)
        if v is None:
            return _NA
        t = str(v).strip()
        return t if t else _NA

    return {
        "root_cause": pick("root_cause"),
        "reasoning": pick("reasoning"),
        "confidence": _normalize_confidence(raw.get("confidence")),
    }


def _empty_result() -> dict[str, str]:
    return {
        "root_cause": _NA,
        "reasoning": _NA,
        "confidence": "Low",
    }


def analyze_root_cause(area_data: dict[str, Any]) -> dict[str, str]:
    """
    Produce ``root_cause``, ``reasoning``, and ``confidence`` from area bucket
    observations using the LLM and ``clean_json_response``.

    Empty or missing observations short-circuit to ``Not Available`` fields and
    ``confidence`` ``Low``.
    """
    if not isinstance(area_data, dict):
        return _empty_result()

    issue_txt, details_txt = _issue_details_from_bucket(area_data)

    observations = area_data.get("observations")
    if not isinstance(observations, list) or len(observations) == 0:
        out = _empty_result()
        out["reasoning"] = generate_reasoning(
            issue_txt,
            details_txt,
            bucket_has_thermal_confirmation(area_data),
        )
        out["confidence"] = derive_confidence_from_bucket(area_data)
        return out

    try:
        obs_json = json.dumps(observations, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        out = _empty_result()
        out["reasoning"] = generate_reasoning(
            issue_txt,
            details_txt,
            bucket_has_thermal_confirmation(area_data),
        )
        out["confidence"] = derive_confidence_from_bucket(area_data)
        return out

    obs_json = truncate_llm_payload(obs_json, _SINGLE_AREA_ROOT_CAUSE_PROMPT_OVERHEAD)

    prompt = f'''You infer the most plausible physical root cause for issues described in ONE building area.

Rules:
- Use ONLY the observations JSON below as evidence. Do NOT infer facts not supported by those observations.
- If evidence is insufficient to justify root cause or step-by-step reasoning, use "{_NA}" for that field.
- confidence must be exactly one of: High, Medium, Low (match spelling and capitalization).

Required JSON object schema (confidence must be exactly High, Medium, or Low):
{{
  "root_cause": "",
  "reasoning": "",
  "confidence": "Medium"
}}

Observations JSON:
---
{obs_json}
---

Return ONLY valid JSON. Do not include explanations.{_STRICT_JSON_RULES}'''

    raw_response = call_llm(prompt)
    stripped = (raw_response or "").strip()
    parsed = clean_json_response(raw_response) if stripped else None

    normalized = None
    llm_output = ""
    if isinstance(parsed, dict):
        normalized = _normalize_output(parsed)
        llm_output = normalized["root_cause"]

    if not llm_output or llm_output == _NA:
        issue = _issues_text_from_bucket(area_data)
        if not issue.strip():
            out = _empty_result()
            out["reasoning"] = generate_reasoning(
                issue_txt,
                details_txt,
                bucket_has_thermal_confirmation(area_data),
            )
            out["confidence"] = derive_confidence_from_bucket(area_data)
            return out
        out = {
            "root_cause": fallback_root_cause(issue_txt, details_txt, ""),
            "reasoning": generate_reasoning(
                issue_txt,
                details_txt,
                bucket_has_thermal_confirmation(area_data),
            ),
            "confidence": derive_confidence_from_bucket(area_data),
        }
        out = coerce_root_cause_for_water_vs_structure(area_data, out, "")
        out = diversify_generic_moisture_root_cause(
            out, _area_key_for_diversify(area_data)
        )
        out["reasoning"] = generate_reasoning(
            issue_txt,
            details_txt,
            bucket_has_thermal_confirmation(area_data),
        )
        out["confidence"] = derive_confidence_from_bucket(area_data)
        return out

    normalized = coerce_root_cause_for_water_vs_structure(area_data, normalized, "")
    normalized = diversify_generic_moisture_root_cause(
        normalized, _area_key_for_diversify(area_data)
    )
    normalized["reasoning"] = generate_reasoning(
        issue_txt,
        details_txt,
        bucket_has_thermal_confirmation(area_data),
    )
    normalized["confidence"] = derive_confidence_from_bucket(area_data)
    return normalized
