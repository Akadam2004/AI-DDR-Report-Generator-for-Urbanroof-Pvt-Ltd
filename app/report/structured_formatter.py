"""Professional DDR-style Markdown layout (formatting only; no extraction/reasoning).

Transforms the payload from ``generate_ddr_report`` into a sectioned document with
auto-generated table of contents, numbered headings, area-wise observations,
numbered figure captions, and explicit handling of missing fields via Not Available.

Optional metadata keys on ``report_data`` (all omitted → Not Available in Section 2):

- ``report_title``: document title (default: Detailed Diagnostic Report)
- ``client_name``, ``site_address``, ``inspection_date``, ``report_date``
- ``prepared_by``, ``reference_id``
"""

from __future__ import annotations

import re
from typing import Any

_NA = "Not Available"

_SKIP_AREA_LABELS = frozenset(
    {"not available", "general thermal", "thermal imaging summary"}
)
_THERMAL_AREA_LEGACY = "thermal imaging summary"
_THERMAL_AREA_DISPLAY = "thermal analysis"


def _inline(text: str) -> str:
    return " ".join(str(text).split())


def _display_area_label(text: Any) -> str:
    s = str(text).strip()
    if s.lower() == _THERMAL_AREA_LEGACY:
        return _THERMAL_AREA_DISPLAY
    return s


def _skip_area(area_key: Any) -> bool:
    return str(area_key).strip().lower() in _SKIP_AREA_LABELS


def _safe_heading(text: str) -> str:
    s = _inline(text).strip().replace("#", "")
    return s if s else _NA


def _text_or_na(val: Any) -> str:
    if val is None:
        return _NA
    s = str(val).strip()
    return s if s else _NA


def _scalar_display(val: Any) -> str:
    """Render observation/analysis scalars; empty → Not Available."""
    if val is None:
        return _NA
    if isinstance(val, (dict, list)):
        if not val:
            return _NA
        return _inline(str(val))
    s = str(val).strip()
    return s if s else _NA


def _slug_anchor(label: str) -> str:
    s = str(label).lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-+", "-", s).strip("-")
    return s or "section"


def _sorted_area_keys(areas: dict[str, Any]) -> list[str]:
    """Lexicographic order with deterministic ties (case-insensitive primary sort)."""
    return sorted(areas.keys(), key=lambda x: (str(x).lower(), str(x)))


def _meta(report_data: dict[str, Any], key: str) -> str:
    return _text_or_na(report_data.get(key))


def _caption_for_image(area_label: str, observations: Any) -> str:
    """Derive a short caption from the first substantive observation (no fabrication)."""
    label = _safe_heading(area_label)
    if isinstance(observations, list):
        for obs in observations:
            if not isinstance(obs, dict):
                continue
            issue = _scalar_display(obs.get("issue"))
            details = _scalar_display(obs.get("details"))
            if issue == _NA and details == _NA:
                continue
            parts = []
            if issue != _NA:
                parts.append(issue)
            if details != _NA:
                parts.append(details)
            cap = " — ".join(parts)
            low = cap.lower()
            if label and label.lower() not in low:
                cap = f"{cap} ({label})"
            return cap
    if label:
        return f"Photographic documentation ({label})"
    return _NA


def _render_observations(observations: Any) -> list[str]:
    lines: list[str] = []
    if not isinstance(observations, list) or not observations:
        lines.append(f"*{_NA}*")
        return lines

    for idx, obs in enumerate(observations, start=1):
        if isinstance(obs, dict):
            lines.append(f"- **Observation {idx}**")
            for key in sorted(obs.keys()):
                val = obs.get(key)
                if str(key).strip().lower() == "area":
                    val = _display_area_label(val)
                lines.append(
                    f"  - **{_safe_heading(str(key))}**: "
                    f"{_scalar_display(val)}"
                )
        else:
            lines.append(f"- {_scalar_display(obs)}")
    return lines


def _render_missing_flags(items: Any) -> list[str]:
    lines: list[str] = []
    if not isinstance(items, list) or not items:
        lines.append(f"*{_NA}*")
        return lines
    for entry in items:
        if isinstance(entry, dict):
            area = _text_or_na(_display_area_label(entry.get("area")))
            flag = _text_or_na(entry.get("flag"))
            lines.append(f"- **{area}**: {flag}")
        else:
            lines.append(f"- {_inline(str(entry))}")
    return lines


def _render_conflicts(items: Any) -> list[str]:
    lines: list[str] = []
    if not isinstance(items, list) or not items:
        lines.append(f"*{_NA}*")
        return lines
    for entry in items:
        if isinstance(entry, dict):
            area = _text_or_na(_display_area_label(entry.get("area")))
            issue = entry.get("issue")
            reason = entry.get("reason")
            chunk = f"- **{area}**"
            if issue:
                chunk += f" — *{_inline(str(issue))}*"
            lines.append(chunk)
            if reason:
                lines.append(f"  - {_inline(str(reason))}")
        else:
            lines.append(f"- {_inline(str(entry))}")
    return lines


def _overview_from_summary(summary: str) -> list[str]:
    """Turn property_summary string into markdown lines (preserve bullets)."""
    text = _text_or_na(summary)
    if text == _NA:
        return [f"*{_NA}*"]
    lines: list[str] = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("- ", "* ", "• ")):
            lines.append(s.replace("* ", "- ", 1).replace("• ", "- ", 1))
        else:
            lines.append(f"- {s}")
    return lines if lines else [f"*{_NA}*"]


def _general_information_lines(report_data: dict[str, Any]) -> list[str]:
    pairs = [
        ("Client / instructing party", _meta(report_data, "client_name")),
        ("Site / property", _meta(report_data, "site_address")),
        ("Inspection date (source documents)", _meta(report_data, "inspection_date")),
        ("Report issue date", _meta(report_data, "report_date")),
        ("Prepared by", _meta(report_data, "prepared_by")),
        ("Reference / job ID", _meta(report_data, "reference_id")),
    ]
    return [f"- **{label}:** {value}" for label, value in pairs]


def _limitations_intro() -> str:
    return (
        "This assessment is limited to information recoverable from the supplied "
        "electronic documents (including extracted text and embedded imagery). "
        "No substitute for statutory inspections, intrusive investigation, or "
        "specialist testing unless such inputs were explicitly provided in source "
        "materials."
    )


def render_professional_markdown(report_data: dict[str, Any]) -> str:
    if not isinstance(report_data, dict):
        report_data = {}

    doc_title = _text_or_na(report_data.get("report_title"))
    if doc_title == _NA:
        doc_title = "Detailed Diagnostic Report"

    areas_raw = report_data.get("areas")
    areas: dict[str, Any] = areas_raw if isinstance(areas_raw, dict) else {}
    area_keys = [k for k in _sorted_area_keys(areas) if not _skip_area(k)]

    toc_lines: list[str] = ["## Table of Contents", ""]
    toc_lines.append("- [SECTION 1: INTRODUCTION](#sec-1)")
    toc_lines.append("  - [1.1 Purpose and Scope](#sec-1-1)")
    toc_lines.append("  - [1.2 Report Overview](#sec-1-2)")
    toc_lines.append("- [SECTION 2: GENERAL INFORMATION](#sec-2)")
    toc_lines.append("  - [2.1 Identification & References](#sec-2-1)")
    toc_lines.append("- [SECTION 3: OBSERVATIONS](#sec-3)")
    area_idx_obs = 1
    for ak in area_keys:
        slug = _slug_anchor(str(ak))
        label = _safe_heading(_display_area_label(ak))
        toc_lines.append(f"  - [3.{area_idx_obs} {label}](#sec-3-{slug})")
        area_idx_obs += 1
    if not area_keys:
        toc_lines.append("  - *(No area buckets available)*")

    toc_lines.append("- [SECTION 4: ANALYSIS & SUGGESTIONS](#sec-4)")
    area_idx_an = 1
    for ak in area_keys:
        slug = _slug_anchor(str(ak))
        label = _safe_heading(_display_area_label(ak))
        toc_lines.append(f"  - [4.{area_idx_an} {label}](#sec-4-{slug})")
        area_idx_an += 1
    if not area_keys:
        toc_lines.append("  - *(No area buckets available)*")

    toc_lines.append("- [SECTION 5: LIMITATIONS](#sec-5)")
    toc_lines.append("  - [5.1 Scope & Method Limitations](#sec-5-1)")
    toc_lines.append("  - [5.2 Data Completeness Flags](#sec-5-2)")
    toc_lines.append("  - [5.3 Conflicting Observations](#sec-5-3)")
    toc_lines.append("  - [5.4 Supplementary Notes](#sec-5-4)")
    toc_lines.append("")

    blocks: list[str] = []
    blocks.append(f"# {doc_title}")
    blocks.append("")
    blocks.extend(toc_lines)
    blocks.append("---")
    blocks.append("")

    # SECTION 1
    blocks.append('<a id="sec-1"></a>')
    blocks.append("")
    blocks.append("## SECTION 1: INTRODUCTION")
    blocks.append("")
    blocks.append('<a id="sec-1-1"></a>')
    blocks.append("")
    blocks.append("### 1.1 Purpose and Scope")
    blocks.append("")
    blocks.append(
        _limitations_intro()
        + " Findings are structured for engineering review and remedial planning."
    )
    blocks.append("")
    blocks.append('<a id="sec-1-2"></a>')
    blocks.append("")
    blocks.append("### 1.2 Report Overview")
    blocks.append("")
    blocks.extend(_overview_from_summary(report_data.get("property_summary")))
    blocks.append("")

    # SECTION 2
    blocks.append('<a id="sec-2"></a>')
    blocks.append("")
    blocks.append("## SECTION 2: GENERAL INFORMATION")
    blocks.append("")
    blocks.append('<a id="sec-2-1"></a>')
    blocks.append("")
    blocks.append("### 2.1 Identification & References")
    blocks.append("")
    blocks.extend(_general_information_lines(report_data))
    blocks.append("")

    # SECTION 3 — observations + images (global IMAGE numbering)
    blocks.append('<a id="sec-3"></a>')
    blocks.append("")
    blocks.append("## SECTION 3: OBSERVATIONS")
    blocks.append("")
    image_counter = 1

    if not area_keys:
        blocks.append(f"*{_NA}*")
        blocks.append("")
    else:
        obs_sec_idx = 1
        for area_key in area_keys:
            bucket = areas.get(area_key)
            if not isinstance(bucket, dict):
                continue
            slug = _slug_anchor(str(area_key))
            heading_label = _safe_heading(_display_area_label(area_key))
            blocks.append(f'<a id="sec-3-{slug}"></a>')
            blocks.append("")
            blocks.append(f"### 3.{obs_sec_idx} {heading_label}")
            blocks.append("")
            blocks.append("#### Field observations")
            blocks.append("")
            blocks.extend(_render_observations(bucket.get("observations")))
            blocks.append("")
            blocks.append("#### Photographic records")
            blocks.append("")
            images = bucket.get("images")
            if not isinstance(images, list) or not images:
                blocks.append(f"*{_NA}*")
            else:
                obs_for_cap = bucket.get("observations")
                for img in images:
                    cap = _caption_for_image(heading_label, obs_for_cap)
                    if isinstance(img, dict):
                        path = img.get("path")
                        page = img.get("page")
                        if isinstance(path, str) and path.strip():
                            blocks.append(f"**IMAGE {image_counter}:** {cap}")
                            blocks.append("")
                            alt = _safe_heading(path)
                            blocks.append(f"![{alt}]({path.strip()})")
                            blocks.append("")
                            if isinstance(page, int):
                                blocks.append(f"*Source PDF page: {page}*")
                                blocks.append("")
                            image_counter += 1
                        else:
                            blocks.append(
                                f"**IMAGE {image_counter}:** {_NA} *(no file path)*"
                            )
                            blocks.append("")
                            image_counter += 1
                    else:
                        blocks.append(f"**IMAGE {image_counter}:** {_NA}")
                        blocks.append("")
                        image_counter += 1
            blocks.append("")
            obs_sec_idx += 1

    # SECTION 4 — analysis
    blocks.append('<a id="sec-4"></a>')
    blocks.append("")
    blocks.append("## SECTION 4: ANALYSIS & SUGGESTIONS")
    blocks.append("")

    if not area_keys:
        blocks.append(f"*{_NA}*")
        blocks.append("")
    else:
        an_idx = 1
        for area_key in area_keys:
            bucket = areas.get(area_key)
            if not isinstance(bucket, dict):
                continue
            slug = _slug_anchor(str(area_key))
            heading_label = _safe_heading(_display_area_label(area_key))
            blocks.append(f'<a id="sec-4-{slug}"></a>')
            blocks.append("")
            blocks.append(f"### 4.{an_idx} {heading_label}")
            blocks.append("")
            blocks.append("#### Root cause analysis")
            blocks.append("")
            rc = bucket.get("root_cause")
            if isinstance(rc, dict):
                blocks.append(
                    f"- **Assessment:** {_text_or_na(rc.get('root_cause'))}"
                )
                blocks.append(
                    f"- **Basis / reasoning:** {_text_or_na(rc.get('reasoning'))}"
                )
                blocks.append(
                    f"- **Confidence:** {_text_or_na(rc.get('confidence'))}"
                )
            else:
                blocks.append(f"*{_NA}*")
            blocks.append("")
            blocks.append("#### Severity assessment")
            blocks.append("")
            sev = bucket.get("severity")
            if isinstance(sev, dict):
                blocks.append(
                    f"- **Rating:** {_text_or_na(sev.get('severity'))}"
                )
                blocks.append(
                    f"- **Basis / reasoning:** {_text_or_na(sev.get('reasoning'))}"
                )
            else:
                blocks.append(f"*{_NA}*")
            blocks.append("")
            blocks.append("#### Recommended actions")
            blocks.append("")
            rec = bucket.get("recommendations")
            actions: list[str] = []
            if isinstance(rec, dict):
                raw_actions = rec.get("actions")
                if isinstance(raw_actions, list):
                    actions = [
                        str(a).strip()
                        for a in raw_actions
                        if isinstance(a, str) and str(a).strip()
                    ]
            step_n = 1
            if not actions:
                blocks.append(f"*{_NA}*")
            else:
                for step in actions:
                    blocks.append(f"{step_n}. {_inline(step)}")
                    step_n += 1
            blocks.append("")
            an_idx += 1

    # SECTION 5 — limitations
    blocks.append('<a id="sec-5"></a>')
    blocks.append("")
    blocks.append("## SECTION 5: LIMITATIONS")
    blocks.append("")
    blocks.append('<a id="sec-5-1"></a>')
    blocks.append("")
    blocks.append("### 5.1 Scope & Method Limitations")
    blocks.append("")
    blocks.append(_limitations_intro())
    blocks.append("")
    blocks.append('<a id="sec-5-2"></a>')
    blocks.append("")
    blocks.append("### 5.2 Data Completeness Flags")
    blocks.append("")
    blocks.extend(_render_missing_flags(report_data.get("missing_info")))
    blocks.append("")
    blocks.append('<a id="sec-5-3"></a>')
    blocks.append("")
    blocks.append("### 5.3 Conflicting Observations")
    blocks.append("")
    blocks.extend(_render_conflicts(report_data.get("conflicts")))
    blocks.append("")
    blocks.append('<a id="sec-5-4"></a>')
    blocks.append("")
    blocks.append("### 5.4 Supplementary Notes")
    blocks.append("")
    blocks.append(_text_or_na(report_data.get("additional_notes")))
    blocks.append("")

    return "\n".join(blocks).strip() + "\n"
