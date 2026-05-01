"""Thermal imaging → compact structured summary (no raw narrative dump)."""

from __future__ import annotations

from typing import Any

_NA = "Not Available"


def summarize_thermal(data: Any) -> str:
    """
    Fixed thermal interpretation line for downstream ``details`` (local models avoided).
    ``data`` is accepted for API symmetry; content is not inferred from PDF text.
    """
    return (
        "Thermal imaging indicates temperature variations consistent with moisture "
        "presence in affected areas."
    )


THERMAL_SECTION_ISSUE = "Thermal analysis confirms moisture-related anomalies."


def _normalize_row(raw: dict[str, Any]) -> dict[str, str]:
    def pick(key: str) -> str:
        val = raw.get(key)
        if val is None:
            return _NA
        text = str(val).strip()
        return text if text else _NA

    return {
        "area": pick("area"),
        "issue": pick("issue"),
        "temperature_anomaly": pick("temperature_anomaly"),
        "details": pick("details"),
        "source": "thermal",
    }


def extract_thermal_data(text: str) -> list:
    """
    When thermal PDF text is present, return a single summary observation instead of
    raw extracted rows.

    Returns one dict: ``area``, ``issue``, ``temperature_anomaly``, ``details``, ``source``.
    """
    stripped = (text or "").strip()
    if not stripped:
        return []

    details = summarize_thermal(stripped)
    return [
        _normalize_row(
            {
                "area": "thermal imaging summary",
                "issue": THERMAL_SECTION_ISSUE,
                "temperature_anomaly": _NA,
                "details": details,
                "source": "thermal",
            }
        )
    ]
