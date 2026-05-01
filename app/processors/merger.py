"""Merge inspection and thermal observations by normalized area."""

from __future__ import annotations

from typing import Any

from app.processors.normalizer import normalize_area

_NA_LOWER = "not available"

_WEAK_ISSUE_LABELS = frozenset(
    {"issue", "issues", "defect", "finding", "observation", "observations", "flag"}
)


def _sanitize_placeholder_issue(obs: dict[str, Any]) -> None:
    """Replace useless placeholder ``issue`` text with detail-derived wording."""
    issue = str(obs.get("issue", "")).strip()
    details = str(obs.get("details", "")).strip()
    bad = issue.lower() in _WEAK_ISSUE_LABELS or len(issue) < 4
    if not bad:
        return
    if details and details.lower() != _NA_LOWER:
        snippet = details.split(".")[0].strip()
        if len(snippet) > 180:
            snippet = snippet[:177] + "..."
        obs["issue"] = (
            snippet if len(snippet) >= 12 else "Inspection finding (see details narrative)"
        )
    else:
        obs["issue"] = "Inspection finding (see details narrative)"


def _norm_field(val: Any) -> str:
    return " ".join(str(val or "").lower().split())


def _blank(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        s = val.strip()
        return s == "" or s.lower() == _NA_LOWER
    return False


def _merge_obs_dict(primary: dict[str, Any], secondary: dict[str, Any]) -> dict[str, Any]:
    """Fill missing / NA fields from ``secondary``; keep established values."""
    out = dict(primary)
    for key, val in secondary.items():
        if key == "area":
            continue
        cur = out.get(key)
        if key not in out or _blank(cur):
            out[key] = val
    return out


def _na_row_key(obs: dict[str, Any]) -> tuple[str, str, str]:
    return (
        _norm_field(obs.get("issue")),
        _norm_field(obs.get("details")),
        _norm_field(obs.get("temperature_anomaly")),
    )


def merge_observations(inspection_data: list | None, thermal_data: list | None) -> dict[str, Any]:
    """
    Normalize areas, group observations, combine inspection + thermal sources,
    merge duplicate issues (same normalized ``issue``, except rows whose issue
    is ``Not Available``), and attach empty ``images`` lists.

    Each area maps to ``observations``, ``sources`` (sorted, deduped), and
    ``images`` (currently always ``[]``).
    """
    inspection_rows = inspection_data if isinstance(inspection_data, list) else []
    thermal_rows = thermal_data if isinstance(thermal_data, list) else []

    rows_in = [*inspection_rows, *thermal_rows]

    buckets: dict[str, dict[str, Any]] = {}

    for row in rows_in:
        if not isinstance(row, dict):
            continue
        raw_area = row.get("area", "")
        area_key = normalize_area(str(raw_area) if raw_area is not None else "")

        bucket = buckets.setdefault(
            area_key,
            {"observations": [], "_sources": set()},
        )

        merged_obs = dict(row)
        merged_obs["area"] = area_key
        _sanitize_placeholder_issue(merged_obs)
        bucket["observations"].append(merged_obs)

        src = row.get("source")
        if isinstance(src, str):
            src_clean = src.strip()
            if src_clean:
                bucket["_sources"].add(src_clean)

    out: dict[str, Any] = {}
    for area_key, bucket in buckets.items():
        deduped = _dedupe_observations(bucket["observations"])
        out[area_key] = {
            "observations": deduped,
            "sources": sorted(bucket["_sources"]),
            "images": [],
        }

    return out


def _dedupe_observations(observations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_issue: dict[str, dict[str, Any]] = {}
    issue_order: list[str] = []

    na_seen: set[tuple[str, str, str]] = set()
    na_rows: list[dict[str, Any]] = []

    for obs in observations:
        issue_key = _norm_field(obs.get("issue"))
        if issue_key == _NA_LOWER:
            nk = _na_row_key(obs)
            if nk in na_seen:
                continue
            na_seen.add(nk)
            na_rows.append(dict(obs))
            continue

        if issue_key not in by_issue:
            by_issue[issue_key] = dict(obs)
            issue_order.append(issue_key)
        else:
            by_issue[issue_key] = _merge_obs_dict(by_issue[issue_key], obs)

    return [by_issue[k] for k in issue_order] + na_rows
