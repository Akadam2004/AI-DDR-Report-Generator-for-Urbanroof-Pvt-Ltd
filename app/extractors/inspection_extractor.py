"""Inspection narrative → structured observations via LLM."""

from __future__ import annotations

from typing import Any

from utils.json_utils import clean_json_response
from app.processors.merger import _sanitize_placeholder_issue
from app.utils.llm import call_llm, truncate_llm_payload

_NA = "Not Available"

_INSPECTION_PROMPT_OVERHEAD = 722

_STRICT_JSON_RULES = """
STRICT RULES:
- Return ONLY JSON
- No explanation
- No markdown
- No extra text
- If unsure, return "Not Available"
"""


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
        "details": pick("details"),
        "source": "inspection",
    }


def _truncate(txt: str, max_len: int) -> str:
    t = txt.strip()
    if len(t) <= max_len:
        return t
    return t[: max_len - 3] + "..."


def _fallback_rows(stripped: str) -> list[dict[str, str]]:
    """When the LLM is unavailable or returns nothing, preserve narrative text."""
    details = _truncate(stripped, 1800)
    first_sentence = stripped.split(".")[0].strip()
    issue_src = first_sentence if len(first_sentence) >= 12 else stripped
    issue = _truncate(issue_src, 220)
    if not issue:
        issue = "Inspection text present; structured LLM extraction unavailable."
    return [
        _normalize_row(
            {
                "area": "general inspection narrative",
                "issue": issue,
                "details": details or _NA,
                "source": "inspection",
            }
        )
    ]


def extract_inspection_data(text: str) -> list:
    """
    Extract structured inspection observations from free-form ``text``.

    Returns a list of dicts ``area``, ``issue``, ``details``, ``source``.
    """
    stripped = (text or "").strip()
    if not stripped:
        return []

    stripped = truncate_llm_payload(stripped, _INSPECTION_PROMPT_OVERHEAD)

    prompt = f'''You extract structured observations from building inspection narrative text.

Rules:
- Use ONLY information explicitly stated in the inspection text below. Do NOT infer, guess, or invent observations.
- If a field cannot be answered from the text, use "{_NA}" for that field.
- Each observation must map to the schema below.
- The field source must always be the string "inspection".

Required JSON schema (array of objects):
[
  {{
    "area": "",
    "issue": "",
    "details": "",
    "source": "inspection"
  }}
]

Inspection text:
---
{stripped}
---

Return ONLY valid JSON. Do not include explanations.{_STRICT_JSON_RULES}'''

    response = call_llm(prompt)
    parsed = clean_json_response(response)

    rows: list[Any]
    if isinstance(parsed, dict):
        rows = [parsed]
    elif isinstance(parsed, list):
        rows = parsed
    else:
        rows = []

    out: list[dict[str, str]] = []
    for item in rows:
        if isinstance(item, dict):
            row = _normalize_row(item)
            _sanitize_placeholder_issue(row)
            out.append(row)

    if not out and stripped:
        return _fallback_rows(stripped)

    return out
