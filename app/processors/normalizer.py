"""Area label normalization."""

from __future__ import annotations

_MAPPING = {
    "lower ground wall": "basement wall",
    "main panel": "electrical panel",
}


def normalize_area(area: str) -> str:
    """
    Lowercase, trim/collapse whitespace, and apply synonym mapping.

    Unknown labels are returned unchanged after whitespace normalization.
    """
    if area is None:
        return ""

    collapsed = " ".join(str(area).lower().split())
    return _MAPPING.get(collapsed, collapsed)
