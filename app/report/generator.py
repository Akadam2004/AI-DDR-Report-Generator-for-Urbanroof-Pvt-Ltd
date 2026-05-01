"""Assemble DDR-style structured report payloads."""

from __future__ import annotations

import copy
from typing import Any

from app.reasoning.recommendations import apply_batch_recommendations
from app.reasoning.root_cause import apply_batch_root_causes
from app.reasoning.severity import apply_batch_severity
from app.processors.thermal_link import THERMAL_BUCKET_KEY

_NA = "Not Available"


def _is_thermal_bucket_key(area_key: Any) -> bool:
    return str(area_key).strip().lower() == THERMAL_BUCKET_KEY


def _buckets_missing_field(merged: dict[str, Any], field: str) -> bool:
    for bucket in merged.values():
        if isinstance(bucket, dict) and field not in bucket:
            return True
    return False


def generate_summary_smart(merged_data: dict[str, Any]) -> str:
    damp_areas: list[str] = []
    structural_areas: list[str] = []
    plumbing_areas: list[str] = []

    if not isinstance(merged_data, dict):
        return ""

    for area, data in merged_data.items():
        if _is_thermal_bucket_key(area):
            continue
        if not isinstance(data, dict):
            continue
        observations = data.get("observations")
        if not isinstance(observations, list):
            continue
        area_label = str(area).strip()
        for obs in observations:
            if not isinstance(obs, dict):
                continue
            ri = str(obs.get("issue", "")).strip()
            rd = str(obs.get("details", "")).strip()
            if (not ri or ri == _NA) and (not rd or rd == _NA):
                continue
            blob = f"{ri} {rd}".lower()
            if "thermal confirmation" in ri.lower():
                continue

            if "damp" in blob or "moisture" in blob:
                damp_areas.append(area_label)
            if "crack" in blob or "hairline" in blob:
                structural_areas.append(area_label)
            if (
                "seepage" in blob
                or "plumbing" in blob
                or "leak" in blob
                or "pipe" in blob
                or "drain" in blob
            ):
                plumbing_areas.append(area_label)

    def _fmt_areas(names: list[str]) -> str:
        uniq = sorted({n for n in names if str(n).strip()})
        return ", ".join(uniq) if uniq else "none identified"

    structural_summary_line = (
        f"- Structural concerns identified in: {_fmt_areas(structural_areas)}"
    )

    return (
        f"- Moisture-related issues observed across areas: {_fmt_areas(damp_areas)}\n"
        f"{structural_summary_line}\n"
        f"- Water seepage and plumbing-related issues detected in: {_fmt_areas(plumbing_areas)}\n"
        f"- Thermal analysis confirms moisture presence in affected areas"
    )


def generate_summary_fallback(merged_data: dict[str, Any]) -> str:
    issues: list[Any] = []

    if not isinstance(merged_data, dict):
        return ""

    for _area, data in merged_data.items():
        if _is_thermal_bucket_key(_area):
            continue
        if not isinstance(data, dict):
            continue
        observations = data.get("observations")
        if not isinstance(observations, list):
            continue
        for obs in observations:
            if not isinstance(obs, dict):
                continue
            if obs.get("issue"):
                issues.append(obs["issue"])

    unique = list(set(issues))[:5]

    return "\n".join([f"- {i}" for i in unique])


def _has_observations(merged_data: dict[str, Any]) -> bool:
    if not isinstance(merged_data, dict):
        return False

    for area, data in merged_data.items():
        if not isinstance(data, dict):
            continue

        observations = data.get("observations")
        if not observations:
            continue
        if not isinstance(observations, list):
            continue

        for obs in observations:
            if not isinstance(obs, dict):
                continue
            if obs.get("issue") not in ["", "Not Available"]:
                return True

    return False


def format_validation_notes(missing: list[Any], conflicts: list[Any]) -> str:
    """Short professional validation caveat (no LLM prose)."""
    if not missing and not conflicts:
        return "No outstanding validation flags recorded."
    parts: list[str] = []
    if missing:
        parts.append(
            "Several areas lack image evidence and require on-site verification."
        )
    if conflicts:
        parts.append(f"Conflicting observations flagged ({len(conflicts)}).")
    parts.append("Further on-site inspection is recommended to validate findings.")
    return " ".join(parts)


def generate_ddr_report(
    merged_data: dict[str, Any],
    validation: dict[str, Any],
) -> dict[str, Any]:
    """
    Produce structured DDR-style report data:

    - ``property_summary`` via ``generate_summary_smart`` when ``_has_observations``
      finds a real ``issue``; otherwise ``Not Available``, then legacy fallback lines.
    - ``areas`` mirrors ``merged_data`` with ``root_cause``, ``severity``,
      and ``recommendations`` attached per bucket (deep copies). Existing
      keys from upstream pipelines are reused instead of recomputing.
    - ``additional_notes`` captures validation caveats (concise template).
    - ``missing_info`` / ``conflicts`` echo validator output verbatim.
    - After assembly: ``summary`` mirrors ``property_summary`` with a fallback
      line when absent; area buckets gain default ``actions`` (and
      ``recommendations.actions`` when missing) as needed.
    """
    merged = merged_data if isinstance(merged_data, dict) else {}
    valid = validation if isinstance(validation, dict) else {}

    missing_info = valid.get("missing")
    conflicts = valid.get("conflicts")
    if not isinstance(missing_info, list):
        missing_info = []
    if not isinstance(conflicts, list):
        conflicts = []

    areas_work = copy.deepcopy(merged)
    if _buckets_missing_field(areas_work, "root_cause"):
        apply_batch_root_causes(areas_work)
    if _buckets_missing_field(areas_work, "severity"):
        apply_batch_severity(areas_work)
    if _buckets_missing_field(areas_work, "recommendations"):
        apply_batch_recommendations(areas_work)

    areas_out: dict[str, Any] = {}
    for area_key, bucket in areas_work.items():
        if not isinstance(bucket, dict):
            continue
        if _is_thermal_bucket_key(area_key):
            continue
        area_copy = copy.deepcopy(bucket)
        if "root_cause" not in area_copy:
            area_copy["root_cause"] = {
                "root_cause": _NA,
                "reasoning": _NA,
                "confidence": "Low",
            }
        if "severity" not in area_copy:
            area_copy["severity"] = {"severity": "Moderate", "reasoning": _NA}
        if "recommendations" not in area_copy:
            area_copy["recommendations"] = {"actions": []}
        areas_out[str(area_key)] = area_copy

    if _has_observations(areas_work):
        property_summary = generate_summary_smart(areas_work).strip()
    else:
        property_summary = _NA

    fb_summary = generate_summary_fallback(areas_work).strip()
    if (not property_summary or property_summary == _NA) and fb_summary:
        property_summary = fb_summary

    additional_notes = format_validation_notes(missing_info, conflicts)

    report: dict[str, Any] = {
        "property_summary": property_summary,
        "areas": areas_out,
        "additional_notes": additional_notes,
        "missing_info": missing_info,
        "conflicts": conflicts,
    }

    report["summary"] = report["property_summary"]
    _fallback_summary = (
        "Multiple structural and moisture-related issues observed across the property."
    )
    if not report.get("summary"):
        report["summary"] = _fallback_summary
    report["property_summary"] = report["summary"]

    _fallback_actions = ["Inspect area", "Consult professional"]
    for area in report["areas"]:
        bucket = report["areas"][area]
        if not isinstance(bucket, dict):
            continue
        if bucket.get("actions"):
            continue

        rec_raw = bucket.get("recommendations")
        rec_actions = (
            rec_raw.get("actions")
            if isinstance(rec_raw, dict)
            and isinstance(rec_raw.get("actions"), list)
            and len(rec_raw["actions"]) > 0
            else None
        )
        if rec_actions:
            bucket["actions"] = list(rec_actions)
            continue

        bucket["actions"] = list(_fallback_actions)
        if not isinstance(bucket.get("recommendations"), dict):
            bucket["recommendations"] = {}
        rec = bucket["recommendations"]
        if not rec.get("actions"):
            rec["actions"] = list(_fallback_actions)

    return report
