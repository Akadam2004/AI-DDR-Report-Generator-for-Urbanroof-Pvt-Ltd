"""Link thermal survey confirmation onto buckets that report damp issues."""

from __future__ import annotations

import copy
from typing import Any

from app.extractors.thermal_extractor import THERMAL_SECTION_ISSUE, summarize_thermal
from app.processors.normalizer import normalize_area

_NA = "Not Available"
_THERMAL_BUCKET_AREA_RAW = "thermal imaging summary"
# Normalized merged-data key for the thermal PDF bucket (omit from DDR area listings).
THERMAL_BUCKET_KEY = normalize_area(_THERMAL_BUCKET_AREA_RAW)
_THERMAL_CONFIRM_ISSUE = "Thermal confirmation"


def _bucket_obs_text_lower(bucket: dict[str, Any]) -> str:
    obs = bucket.get("observations")
    if not isinstance(obs, list):
        return ""
    parts: list[str] = []
    for o in obs:
        if isinstance(o, dict):
            for key in ("issue", "details"):
                val = o.get(key)
                if val and str(val).strip() and str(val).strip().lower() != _NA.lower():
                    parts.append(str(val).strip())
    return " ".join(parts).lower()


def bucket_has_damp(bucket: dict[str, Any]) -> bool:
    return "damp" in _bucket_obs_text_lower(bucket)


def thermal_survey_present(merged_data: dict[str, Any]) -> bool:
    b = merged_data.get(THERMAL_BUCKET_KEY)
    if not isinstance(b, dict):
        return False
    obs = b.get("observations")
    return isinstance(obs, list) and len(obs) > 0


def _already_has_thermal_confirmation(observations: list[Any]) -> bool:
    marker = _THERMAL_CONFIRM_ISSUE.lower()
    for o in observations:
        if not isinstance(o, dict):
            continue
        issue = str(o.get("issue", "")).lower()
        if marker in issue:
            return True
    return False


def _thermal_images_snapshot(thermal_bucket: dict[str, Any]) -> list[Any]:
    imgs = thermal_bucket.get("images")
    if not isinstance(imgs, list):
        return []
    return [copy.deepcopy(item) for item in imgs]


def link_thermal_to_damp_areas(merged_data: dict[str, Any]) -> None:
    """
    For each area that mentions damp in observations, attach a thermal confirmation
    row (and optionally copy thermal PDF images into that bucket) when a thermal
    survey bucket exists.
    """
    if not isinstance(merged_data, dict):
        return
    if not thermal_survey_present(merged_data):
        return

    thermal_key = THERMAL_BUCKET_KEY
    thermal_bucket = merged_data.get(thermal_key)
    thermal_images = (
        _thermal_images_snapshot(thermal_bucket)
        if isinstance(thermal_bucket, dict)
        else []
    )

    detail_line = f"{THERMAL_SECTION_ISSUE} {summarize_thermal(None)}".strip()

    for area_key, bucket in merged_data.items():
        if area_key == thermal_key:
            continue
        if not isinstance(bucket, dict):
            continue
        if not bucket_has_damp(bucket):
            continue

        observations = bucket.setdefault("observations", [])
        if not isinstance(observations, list):
            continue
        if _already_has_thermal_confirmation(observations):
            continue

        observations.append(
            {
                "area": area_key,
                "issue": _THERMAL_CONFIRM_ISSUE,
                "details": detail_line,
                "temperature_anomaly": _NA,
                "source": "thermal",
            }
        )

        sources = bucket.get("sources")
        if isinstance(sources, list):
            if "thermal" not in sources:
                sources.append("thermal")
                sources.sort()

        if thermal_images:
            dest = bucket.setdefault("images", [])
            if isinstance(dest, list):
                existing: set[str] = set()
                for item in dest:
                    if isinstance(item, dict):
                        p = item.get("path")
                        if isinstance(p, str):
                            existing.add(p.strip())
                for img in thermal_images:
                    if isinstance(img, dict):
                        pth = img.get("path")
                        if isinstance(pth, str) and pth.strip() not in existing:
                            dest.append(copy.deepcopy(img))
                            existing.add(pth.strip())
