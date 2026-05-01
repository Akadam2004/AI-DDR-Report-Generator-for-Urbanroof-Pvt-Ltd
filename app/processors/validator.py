"""Validate merged area payloads for gaps and contradictory observations."""

from __future__ import annotations

from typing import Any

from app.processors.thermal_link import THERMAL_BUCKET_KEY

_NA_LOWER = "not available"


def _collapse(val: Any) -> str:
    return " ".join(str(val or "").lower().split())


def _is_na_like(val: Any) -> bool:
    s = _collapse(val)
    return s == "" or s == _NA_LOWER


def _detect_area_conflicts(area_key: str, observations: list[Any]) -> list[dict[str, Any]]:
    """Same normalized issue appearing with materially different evidence."""
    out: list[dict[str, Any]] = []

    if not isinstance(observations, list) or len(observations) < 2:
        return out

    by_issue: dict[str, list[dict[str, Any]]] = {}
    for obs in observations:
        if not isinstance(obs, dict):
            continue
        issue_key = _collapse(obs.get("issue"))
        if not issue_key or issue_key == _NA_LOWER:
            continue
        by_issue.setdefault(issue_key, []).append(obs)

    for issue_key, rows in by_issue.items():
        if len(rows) < 2:
            continue

        detail_vals = {_collapse(o.get("details")) for o in rows}
        detail_vals.discard("")
        detail_vals.discard(_NA_LOWER)

        anomaly_vals = {_collapse(o.get("temperature_anomaly")) for o in rows}
        anomaly_vals.discard("")
        anomaly_vals.discard(_NA_LOWER)

        detail_conflict = len(detail_vals) > 1
        anomaly_conflict = len(anomaly_vals) > 1

        if detail_conflict or anomaly_conflict:
            reasons: list[str] = []
            if detail_conflict:
                reasons.append("same issue with differing detail descriptions")
            if anomaly_conflict:
                reasons.append("same issue with differing thermal readings")

            out.append(
                {
                    "area": area_key,
                    "issue": issue_key,
                    "reason": "Conflicting observations: " + "; ".join(reasons),
                }
            )

    return out


def detect_missing_info(merged_data: dict[str, Any]) -> dict[str, list[Any]]:
    """
    Scan merged buckets for absent assets / provenance and observation clashes.

    ``missing`` entries include ``flag`` values ``Image Not Available`` or
    ``Source Not Available``. ``conflicts`` capture duplicate-issue clusters with
    incompatible ``details`` or ``temperature_anomaly`` fields.
    """
    missing: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    if not isinstance(merged_data, dict):
        return {"missing": missing, "conflicts": conflicts}

    for area_key, bucket in merged_data.items():
        if not isinstance(bucket, dict):
            continue

        area_label = area_key if isinstance(area_key, str) else str(area_key)
        skip_missing = str(area_key).strip().lower() == THERMAL_BUCKET_KEY

        images = bucket.get("images")
        if (
            not skip_missing
            and (not isinstance(images, list) or len(images) == 0)
        ):
            missing.append(
                {"area": area_label, "flag": "Image Not Available"}
            )

        sources = bucket.get("sources")
        if (
            not skip_missing
            and (not isinstance(sources, list) or len(sources) == 0)
        ):
            missing.append({"area": area_label, "flag": "Source Not Available"})

        observations = bucket.get("observations")
        obs_list = observations if isinstance(observations, list) else []
        conflicts.extend(_detect_area_conflicts(area_label, obs_list))

    return {"missing": missing, "conflicts": conflicts}
