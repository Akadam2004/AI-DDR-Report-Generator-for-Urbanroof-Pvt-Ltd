"""Helpers for parsing JSON returned by LLMs."""

from __future__ import annotations

import json
import re
from typing import Any


def clean_json_response(response: str) -> Any:
    """
    Strip common wrappers (markdown fences, surrounding prose) and parse JSON.

    Local models often emit broken or fenced JSON; this tries several recoveries.

    Returns the decoded Python value on success; otherwise ``[]``.
    """
    if response is None or not isinstance(response, str):
        return []

    raw = response.strip()
    if not raw:
        return []

    # Prefer a fenced block's inner content when present (before stripping markers globally).
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", raw, flags=re.IGNORECASE)
    if fenced and fenced.group(1).strip():
        inner = fenced.group(1).strip()
        parsed = _try_parse_candidates(inner)
        if parsed is not None:
            return parsed

    # Strip stray fence markers local models sometimes leave behind.
    stripped = re.sub(r"```(?:json)?|```", "", raw, flags=re.IGNORECASE).strip()

    parsed = _try_parse_candidates(stripped)
    if parsed is not None:
        return parsed

    # Last resort: greedy span (fragile; catches some malformed wrappers).
    for pattern in (r"\[.*\]", r"\{.*\}"):
        match = re.search(pattern, stripped, flags=re.DOTALL)
        if not match:
            continue
        try:
            return json.loads(match.group())
        except json.JSONDecodeError:
            continue

    return []


def _try_parse_candidates(s: str) -> Any | None:
    candidates: list[str] = []
    for cand in (
        s,
        _extract_balanced_segment(s, "[", "]"),
        _extract_balanced_segment(s, "{", "}"),
    ):
        if cand and cand.strip() and cand not in candidates:
            candidates.append(cand)

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def _extract_balanced_segment(text: str, open_ch: str, close_ch: str) -> str | None:
    start = text.find(open_ch)
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        ch = text[i]
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None
