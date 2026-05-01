"""Bridge merged inspection data + optional image mappings into DDR Markdown."""

from __future__ import annotations

import copy
import re
from datetime import date
from typing import Any

from app.report.structured_formatter import (
    _display_area_label,
    _inline,
    _safe_heading,
    _skip_area,
    _slug_anchor,
    _sorted_area_keys,
)

_NA = "Not Available"
_IMG_NA = "No photographs supplied for this location."
_TABLE_CELL_NA = "Information not provided in source documents."
_SHORT_CAPTION_MAX = 118
_MAX_IMAGES_PER_AREA = 3
_MAX_THERMAL_IMAGES_PER_AREA = 1

_CAPTION_PRIMARY_FALLBACK = "Condition"
_THERMAL_CAPTION = (
    "Thermal image indicating temperature variation consistent with moisture presence"
)

_CLIENT_PHRASE_FIXES: tuple[tuple[str, str], ...] = (
    ("Recorded from inspection documentation.", "Observed during inspection."),
    ("Recorded from inspection documentation", "Observed during inspection"),
    ("Corroborated by thermal imaging records.", "Supported by thermal imaging."),
    ("Corroborated by thermal imaging records", "Supported by thermal imaging"),
    ("From inspection documentation.", "Observed during inspection."),
    ("from inspection documentation", "Observed during inspection"),
)
_SUPPLEMENTARY_PHOTO_RE = re.compile(
    r"\s*Supplementary photograph(?:\s*\(\s*\d+\s*\))?\s*\.?",
    re.IGNORECASE,
)
_SOURCE_PDF_PAGE_RE = re.compile(r"Source PDF page:\s*\d+\s*", re.IGNORECASE)
_MULTI_DOT_RE = re.compile(r"\.{2,}")

_OBS_FIELD_UNSPECIFIED = "Not stated in supplied extract"

_PLACEHOLDER_BACKGROUND = (
    "No separate background narrative was provided with the source package. "
    "The sections that follow summarise conditions identified from the supplied "
    "inspection and thermal records."
)
_PLACEHOLDER_OBJECTIVE = (
    "This report organises field and desk-based findings so that stakeholders can "
    "prioritise further review and remediation. Specific commercial or contractual "
    "objectives should be confirmed with the instructing party if they are not "
    "already reflected in the source materials."
)
_PLACEHOLDER_SCOPE = (
    "The review is limited to the information contained in the documents supplied. "
    "It does not cover work or conditions that are not evidenced in those records."
)
_PLACEHOLDER_CLIENT_FIELD = "To be confirmed with the instructing party."
_PLACEHOLDER_SITE_ADDRESS = "Property location to be confirmed with the instructing party."
_PLACEHOLDER_SITE_INSPECTION = "Inspection dates for source records were not supplied."
_PLACEHOLDER_SITE_DESC = (
    "A written site description was not supplied; refer to address details once confirmed."
)

_COVER_MAIN_TITLE = "DETAILED DIAGNOSTIC REPORT"
_COVER_PROJECT_NAME = "Property Inspection Report"
_COVER_PREPARED_BY = "AI Inspection System"
_COVER_PREPARED_FOR_FALLBACK = "To be confirmed with client"


def _cover_page_blocks(report: dict[str, Any]) -> list[str]:
    """Centered title page; page break uses Pandoc raw LaTeX for PDF export."""
    prepared_for = _human_scalar(report.get("client_name"))
    if prepared_for == _NA:
        prepared_for = _COVER_PREPARED_FOR_FALLBACK
    else:
        prepared_for = _polish_client_text(prepared_for)
    report_date_s = date.today().strftime("%d %B %Y")

    return [
        '<div align="center">',
        "",
        "",
        f"# {_COVER_MAIN_TITLE}",
        "",
        "",
        "",
        f"**Project:** {_COVER_PROJECT_NAME}  ",
        "",
        f"**Prepared For:** {prepared_for}  ",
        "",
        f"**Prepared By:** {_COVER_PREPARED_BY}  ",
        "",
        f"**Date:** {report_date_s}  ",
        "",
        "",
        "</div>",
        "",
        "",
        "```{=latex}",
        r"\newpage",
        "```",
        "",
        "",
    ]


_META_KEYS = frozenset(
    {
        "property_summary",
        "summary",
        "additional_notes",
        "missing_info",
        "conflicts",
        "report_title",
        "client_name",
        "site_address",
        "site_description",
        "inspection_date",
        "report_date",
        "prepared_by",
        "reference_id",
        "background",
        "objective",
        "scope",
        "introduction",
    }
)


def _paths_in_bucket(images: Any) -> set[str]:
    seen: set[str] = set()
    if not isinstance(images, list):
        return seen
    for item in images:
        if isinstance(item, dict):
            p = item.get("path")
            if isinstance(p, str) and p.strip():
                seen.add(p.strip())
        elif isinstance(item, str) and item.strip():
            seen.add(item.strip())
    return seen


def _normalize_image_entry(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        path = raw.get("path")
        if not isinstance(path, str) or not path.strip():
            return None
        out: dict[str, Any] = {"path": path.strip()}
        page = raw.get("page")
        if isinstance(page, int):
            out["page"] = page
        return out
    if isinstance(raw, str) and raw.strip():
        return {"path": raw.strip()}
    return None


def _area_hint(raw: dict[str, Any]) -> str | None:
    for key in ("area", "zone", "location", "bucket"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def _append_images_unique(bucket: dict[str, Any], items: Any) -> None:
    if not isinstance(bucket, dict):
        return
    imgs = bucket.setdefault("images", [])
    if not isinstance(imgs, list):
        imgs = []
        bucket["images"] = imgs
    seen = _paths_in_bucket(imgs)
    seq = items if isinstance(items, list) else [items]
    for raw in seq:
        entry = _normalize_image_entry(raw)
        if entry is None:
            continue
        p = entry["path"]
        if p in seen:
            continue
        seen.add(p)
        imgs.append(entry)


def _merge_images_into_areas(areas: dict[str, Any], images: Any) -> None:
    """Attach ``images`` into area buckets (by area key or explicit mapping)."""
    if not isinstance(areas, dict) or not images:
        return

    if isinstance(images, dict):
        for area_key in sorted(
            images.keys(), key=lambda x: (str(x).lower(), str(x))
        ):
            lst = images[area_key]
            ak = str(area_key).strip()
            if not ak or ak not in areas:
                continue
            bucket = areas.get(ak)
            if isinstance(bucket, dict):
                _append_images_unique(bucket, lst)
        return

    if isinstance(images, list):
        for raw in images:
            if not isinstance(raw, dict):
                continue
            hinted = _area_hint(raw)
            if hinted and hinted in areas:
                _append_images_unique(areas[hinted], [raw])


def _split_report_vs_merged(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return ``(metadata, areas)`` whether ``data`` is report-shaped or area-keyed merged."""
    if isinstance(data.get("areas"), dict):
        meta = {k: v for k, v in data.items() if k != "areas"}
        areas = copy.deepcopy(data["areas"])
        return meta, areas

    areas_raw = copy.deepcopy(data)
    meta: dict[str, Any] = {}
    for key in list(areas_raw.keys()):
        if key in _META_KEYS:
            meta[key] = areas_raw.pop(key)
    return meta, areas_raw


def _human_scalar(val: Any) -> str:
    """Plain language text for report fields; never serialises dict/list as JSON."""
    if val is None:
        return _NA
    if isinstance(val, (dict, list)):
        return _NA
    s = str(val).strip()
    if not s:
        return _NA
    low = s.lower()
    if (s.startswith("{") and s.endswith("}")) or (s.startswith("[") and s.endswith("]")):
        return _NA
    if low in ("{}", "[]", "null", "none"):
        return _NA
    return _inline(s)


def _polish_client_text(text: str) -> str:
    """Presentation-layer wording only; strips artefact phrases from upstream copy."""
    if not isinstance(text, str):
        return ""
    s = text.strip()
    if not s or s == _NA:
        return s
    s = _SUPPLEMENTARY_PHOTO_RE.sub(" ", s)
    s = _SOURCE_PDF_PAGE_RE.sub(" ", s)
    for old, new in _CLIENT_PHRASE_FIXES:
        if old in s:
            s = s.replace(old, new)
    s = _MULTI_DOT_RE.sub(".", s)
    s = re.sub(
        r"\brecorded from inspection documentation\.?",
        "Observed during inspection",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\bcorroborated by thermal imaging records\.?",
        "Supported by thermal imaging",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r"\bheuristic fallback\s*:\s*",
        "Based on available evidence: ",
        s,
        flags=re.IGNORECASE,
    )
    return _inline(s).strip()


def _cap_sentence(text: str) -> str:
    s = _polish_client_text(text)
    if not s:
        return ""
    return s[0].upper() + s[1:] if len(s) > 1 else s.upper()


def _issue_heading_for_display(issue_raw: Any, details_raw: Any) -> str:
    """Prefer one concise issue label without duplicated Hollowness / tile wording."""
    issue = _human_scalar(issue_raw)
    details = _human_scalar(details_raw)
    iss_p = _polish_client_text(issue) if issue != _NA else ""
    det_p = _polish_client_text(details) if details != _NA else ""
    if not iss_p:
        return det_p if det_p else _OBS_FIELD_UNSPECIFIED
    if det_p:
        head = det_p.split(".")[0].strip()
        il = iss_p.lower()
        hl = head.lower()
        if il in hl and len(head) >= len(iss_p) - 2:
            out = _cap_sentence(head)
            return out if out else _OBS_FIELD_UNSPECIFIED
    out = _cap_sentence(iss_p)
    return out if out else _OBS_FIELD_UNSPECIFIED


def _intro_value(report: dict[str, Any], key: str) -> str:
    """Resolve introduction fields from ``introduction`` dict or top-level keys."""
    for source in (report.get("introduction"), report):
        if not isinstance(source, dict):
            continue
        raw = source.get(key)
        if raw is None or isinstance(raw, (dict, list)):
            continue
        s = str(raw).strip()
        if s:
            return _inline(s)
    return _NA


def _intro_paragraph(report: dict[str, Any], key: str, placeholder: str) -> str:
    """Client-facing introduction copy; placeholder when source text is absent."""
    body = _intro_value(report, key)
    if body == _NA:
        return placeholder
    return _polish_client_text(body) or placeholder


def _polish_validation_flag(flag: str) -> str:
    low = flag.strip().lower()
    if low == "image not available":
        return "Photographs were not available for this zone."
    if low == "source not available":
        return "Supporting source extracts were not available for this zone."
    return _polish_client_text(flag) if flag.strip() else flag


def _render_validation_missing(items: Any) -> list[str]:
    """Completeness notes without internal key names or JSON fragments."""
    if not isinstance(items, list) or not items:
        return ["- No outstanding completeness flags recorded."]
    lines: list[str] = []
    for entry in items:
        if isinstance(entry, dict):
            zone_raw = _human_scalar(_display_area_label(entry.get("area")))
            zone = zone_raw if zone_raw != _NA else "Affected zone"
            flag = _human_scalar(entry.get("flag"))
            if flag == _NA:
                lines.append(
                    f"- **{zone}:** Supporting imagery or data was not available; "
                    "further verification is advised."
                )
            else:
                lines.append(f"- **{zone}:** {_polish_validation_flag(flag)}")
        else:
            t = _human_scalar(entry)
            if t != _NA:
                lines.append(f"- {_polish_client_text(t)}")
    return lines if lines else ["- No outstanding completeness flags recorded."]


def _render_validation_conflicts(items: Any) -> list[str]:
    """Conflicting-record notes in professional narrative form."""
    if not isinstance(items, list) or not items:
        return ["- No conflicting observations recorded."]
    lines: list[str] = []
    for entry in items:
        if isinstance(entry, dict):
            zone_raw = _human_scalar(_display_area_label(entry.get("area")))
            zone = zone_raw if zone_raw != _NA else "Affected zone"
            concern = _human_scalar(entry.get("issue"))
            rationale = _human_scalar(entry.get("reason"))
            if concern != _NA:
                lines.append(f"- **{zone}:** {_polish_client_text(concern)}")
            else:
                lines.append(
                    f"- **{zone}:** Source records appear inconsistent; "
                    "clarification on site is recommended."
                )
            if rationale != _NA:
                lines.append(f"  - Context: {_polish_client_text(rationale)}")
        else:
            t = _human_scalar(entry)
            if t != _NA:
                lines.append(f"- {_polish_client_text(t)}")
    return lines if lines else ["- No conflicting observations recorded."]


def _supplementary_notes_text(val: Any) -> str:
    s = _human_scalar(val)
    if s == _NA:
        return "None supplied."
    return _polish_client_text(s)


def _observation_source_label(obs: dict[str, Any]) -> str:
    """Human-readable provenance line for observation blocks."""
    raw = obs.get("source")
    if not isinstance(raw, str) or not raw.strip():
        return _OBS_FIELD_UNSPECIFIED
    low = raw.strip().lower()
    if "thermal" in low:
        return "Thermal imaging"
    if "inspection" in low:
        return "Site inspection"
    return _polish_client_text(_inline(raw.strip()))


def _render_observations_compact(observations: Any, *, area_heading: str) -> list[str]:
    """
    Structured observation blocks for every area: Issue, Location, Description, Source.

    * Issue ← ``issue``
    * Location ← observation ``area`` (display label) when present, else the bucket heading
    * Description ← ``details``
    * Source ← ``source`` (mapped to inspection / thermal wording when recognised)
    """
    lines: list[str] = []
    if not isinstance(observations, list) or not observations:
        lines.append(
            "- No observations were extracted for this location from the supplied records."
        )
        return lines

    zone_fallback = _safe_heading(area_heading)
    for idx, obs in enumerate(observations, start=1):
        if idx > 1:
            lines.append("")
        if isinstance(obs, dict):
            issue_raw = obs.get("issue")
            details_raw = obs.get("details")
            heading = _issue_heading_for_display(issue_raw, details_raw)
            details = _human_scalar(details_raw)
            area_obs = _human_scalar(_display_area_label(obs.get("area")))
            location = area_obs if area_obs != _NA else zone_fallback
            description = (
                _polish_client_text(details)
                if details != _NA
                else _OBS_FIELD_UNSPECIFIED
            )
            source = _observation_source_label(obs)
            lines.append(f"**Issue:** {heading}  ")
            lines.append(f"**Location:** {location}  ")
            lines.append(f"**Description:** {description}  ")
            lines.append(f"**Source:** {source}  ")
        else:
            frag = _human_scalar(obs)
            lines.append(
                f"**Issue:** {_polish_client_text(frag) if frag != _NA else _OBS_FIELD_UNSPECIFIED}  "
            )
            lines.append(f"**Location:** {zone_fallback}  ")
            lines.append(f"**Description:** {_OBS_FIELD_UNSPECIFIED}  ")
            lines.append(f"**Source:** {_OBS_FIELD_UNSPECIFIED}  ")
    return lines


def _observation_dict_at(observations: Any, pick: int) -> dict[str, Any] | None:
    if not isinstance(observations, list) or not observations:
        return None
    n = len(observations)
    idx = pick % n
    for _ in range(n):
        cand = observations[idx]
        if isinstance(cand, dict):
            return cand
        idx = (idx + 1) % n
    return None


def _caption_context_phrase(
    det_polished: str, primary: str, pick: int
) -> str:
    """Clause after 'with'; uses sentence rotation for unique multi-image captions."""
    if not det_polished:
        return ""
    pl = primary.lower()
    parts = [p.strip() for p in re.split(r"[.;]\s+", det_polished) if p.strip()]
    if not parts:
        parts = [det_polished.strip()]
    frag = parts[pick % len(parts)]
    low = frag.lower()
    if len(frag) < 8:
        return ""
    if frag.lower() == pl or (pl in low and len(low) < len(pl) + 12):
        if len(parts) > 1:
            frag = parts[(pick + 1) % len(parts)]
            low = frag.lower()
        else:
            return ""
    if pl in low and len(low) <= len(pl) + 5:
        return ""
    if len(frag) > 72:
        frag = frag[:69].rsplit(" ", 1)[0] + "…"
    return frag[0].lower() + frag[1:] if len(frag) > 1 else frag


def _keyword_context_fragment(det_polished: str) -> str:
    det_l = det_polished.lower()
    if "skirting" in det_l:
        return "skirting-level manifestation"
    if "external" in det_l and "wall" in det_l:
        return "external wall condition"
    if any(w in det_l for w in ("floor", "flooring", "tile", "tiles", "tiling")):
        return "flooring and tiling"
    if "wall" in det_l:
        return "wall finishes"
    if "thermal" in det_l and "moisture" in det_l:
        return "moisture-thermal signature"
    return ""


def _truncate_caption(text: str, max_len: int = _SHORT_CAPTION_MAX) -> str:
    t = _inline(text).strip()
    if len(t) <= max_len:
        return t
    cut = max_len - 1
    while cut > 0 and t[cut - 1].isspace():
        cut -= 1
    return t[:cut].rstrip("-—;,: ") + "…"


def _area_caption_locative(area_display: str) -> str:
    s = _inline(area_display).strip()
    return s.lower() if s else "this location"


def _professional_image_caption(
    area_display: str,
    observations: Any,
    figure_slot: int,
    image_item: dict[str, Any] | None = None,
    *,
    total_figures_in_area: int = 1,
) -> str:
    """
    Format: ``[issue] observed in [area] with [context]``.

    ``figure_slot`` is zero-based index of the figure within the area (advances
    sentence/context rotation). When multiple photographs exist for one zone,
    a short qualifier keeps captions distinct without repeating the same line.
    """
    if isinstance(image_item, dict):
        img_type = str(image_item.get("image_type", "")).strip().lower()
        if img_type == "thermal":
            return _THERMAL_CAPTION

    loc = _area_caption_locative(area_display)
    obs = _observation_dict_at(observations, figure_slot)
    if obs is None:
        core = f"{_CAPTION_PRIMARY_FALLBACK} observed in {loc}"
        return _truncate_caption(core, _SHORT_CAPTION_MAX)

    primary = _issue_heading_for_display(obs.get("issue"), obs.get("details"))
    if primary == _OBS_FIELD_UNSPECIFIED:
        primary = _CAPTION_PRIMARY_FALLBACK

    details_raw = obs.get("details")
    det_human = _human_scalar(details_raw)
    det_polished = _polish_client_text(det_human) if det_human != _NA else ""

    kw = _keyword_context_fragment(det_polished)
    clause = _caption_context_phrase(det_polished, primary, figure_slot)
    ctx_parts: list[str] = []
    if kw:
        ctx_parts.append(kw)
    if clause and clause.lower() != kw.lower():
        ctx_parts.append(clause)
    ctx = "; ".join(ctx_parts).strip().rstrip(".; ") if ctx_parts else ""

    if total_figures_in_area > 1 and figure_slot > 0:
        qualifiers = ("extended surrounding extent", "adjacent plane detail")
        q = qualifiers[(figure_slot - 1) % len(qualifiers)]
        low_ctx = ctx.lower()
        if q.lower() not in low_ctx:
            ctx = f"{ctx}; {q}" if ctx else q
            ctx = ctx.rstrip(".; ")

    core = f"{primary} observed in {loc}"
    if ctx:
        core = f"{core} with {ctx}"
    return _truncate_caption(core, _SHORT_CAPTION_MAX)


def _prepare_area_images(images: Any) -> list[dict[str, str]]:
    """Dedupe paths, preserve order, cap count for readable reports."""
    if not isinstance(images, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    thermal_count = 0
    for img in images:
        if not isinstance(img, dict):
            continue
        path = img.get("path")
        if not isinstance(path, str) or not path.strip():
            continue
        p = path.strip()
        if p in seen:
            continue
        img_type = str(img.get("image_type", "")).strip().lower()
        if img_type == "thermal":
            if thermal_count >= _MAX_THERMAL_IMAGES_PER_AREA:
                continue
            thermal_count += 1
        seen.add(p)
        entry: dict[str, Any] = {"path": p}
        if img_type in {"thermal", "inspection"}:
            entry["image_type"] = img_type
        out.append(entry)
        if len(out) >= _MAX_IMAGES_PER_AREA:
            break
    return out


def _bucket_text_blob(bucket: dict[str, Any]) -> str:
    """Lowercase blob from observations + root cause text for lightweight tagging."""
    parts: list[str] = []
    obs = bucket.get("observations")
    if isinstance(obs, list):
        for o in obs:
            if isinstance(o, dict):
                parts.append(str(o.get("issue", "")))
                parts.append(str(o.get("details", "")))
            else:
                parts.append(str(o))
    rc = bucket.get("root_cause")
    if isinstance(rc, dict):
        parts.append(str(rc.get("root_cause", "")))
        parts.append(str(rc.get("reasoning", "")))
    return _inline(" ".join(parts)).lower()


def _severity_tier(bucket: dict[str, Any]) -> int:
    """Ordinal tier from severity bucket (higher → more urgent phrasing)."""
    sev = bucket.get("severity")
    if not isinstance(sev, dict):
        return 0
    r = _human_scalar(sev.get("severity")).lower()
    if "critical" in r:
        return 4
    if any(x in r for x in ("severe", "major", "high")):
        return 3
    if "moderate" in r or "medium" in r:
        return 2
    if "minor" in r or "low" in r:
        return 1
    return 0


def _parking_seepage_priority(area_keys: list[str], areas: dict[str, Any]) -> bool:
    for ak in area_keys:
        if "parking" not in ak.lower():
            continue
        blob = _bucket_text_blob(areas.get(ak, {}))
        if any(x in blob for x in ("seepage", "seep", "leak", "ingress", "water")):
            return True
    return False


def _master_bathroom_crack_zone(area_keys: list[str], areas: dict[str, Any]) -> str:
    for ak in area_keys:
        low = ak.lower()
        if "master" not in low or "bath" not in low:
            continue
        blob = _bucket_text_blob(areas.get(ak, {}))
        if "crack" in blob or "hairline" in blob:
            return _safe_heading(_display_area_label(ak))
    return ""


def _top_priority_zone_label(area_keys: list[str], areas: dict[str, Any]) -> tuple[str, int]:
    best_score = -1
    best_label = ""
    for ak in area_keys:
        b = areas.get(ak)
        if not isinstance(b, dict):
            continue
        blob = _bucket_text_blob(b)
        score = _severity_tier(b) * 22
        if any(x in blob for x in ("seepage", "seep", "leak", "water seepage")):
            score += 38
        ak_low = ak.lower()
        if "parking" in ak_low:
            score += 12
            if any(x in blob for x in ("seepage", "seep", "leak", "water seepage")):
                score += 22
        if "damp" in blob or "moisture" in blob:
            score += 16
        if "crack" in blob or "hairline" in blob:
            score += 14
        lab = _safe_heading(_display_area_label(ak))
        if score > best_score:
            best_score = score
            best_label = lab
    return best_label, best_score


def _executive_summary_lines(
    areas: dict[str, Any],
    area_keys: list[str],
) -> list[str]:
    """Five concise bullets aligned with consulting DDR conventions."""
    buckets_ok: list[tuple[str, dict[str, Any]]] = []
    mega = ""
    for ak in area_keys:
        b = areas.get(ak)
        if isinstance(b, dict):
            buckets_ok.append((str(ak), b))
            mega += _bucket_text_blob(b) + " "

    themes_fragments: list[str] = []
    if any(k in mega for k in ("damp", "moisture", "skirting", "humidity")):
        themes_fragments.append("dampness and moisture staining")
    if any(k in mega for k in ("seepage", "seep", "leak", "ingress")):
        themes_fragments.append("water seepage / ingress")
    if "crack" in mega or "hairline" in mega:
        themes_fragments.append("cracking")
    if any(k in mega for k in ("hollow", "hollowness", "debond")):
        themes_fragments.append("finish / tiling distress")

    if themes_fragments:
        b1 = "- **Key issues:** " + "; ".join(themes_fragments[:4]) + "."
    else:
        b1 = (
            "- **Key issues:** Refer to Section 3 for zone-specific findings drawn "
            "from supplied inspection extracts."
        )

    if _parking_seepage_priority(area_keys, areas):
        b2 = (
            "- **Critical area:** Parking-area seepage / water ingress warrants "
            "prompt tracing, isolation, and durable reinstatement."
        )
    else:
        label, score = _top_priority_zone_label(area_keys, areas)
        if label and score > 0:
            b2 = (
                f"- **Critical area:** Relative priority concentrates on **{label}** "
                "based on severity and ingress-related wording in extracts."
            )
        elif buckets_ok:
            b2 = (
                "- **Critical area:** Confirm priority ranks with the instructing party "
                "using Sections 3–4."
            )
        else:
            b2 = "- **Critical area:** Not stated — no area extracts were supplied."

    mb_crack = _master_bathroom_crack_zone(area_keys, areas)
    if mb_crack:
        b3 = (
            f"- **Structural concern:** Crack indicators are noted for **{mb_crack}**; "
            "confirm significance with a suitably qualified engineer."
        )
    elif "crack" in mega or "hairline" in mega:
        b3 = (
            "- **Structural concern:** Crack-related wording appears in extracts; "
            "seek engineer input where structural fabric may be affected."
        )
    else:
        b3 = (
            "- **Structural concern:** No discrete crack wording was extracted; "
            "still verify concealed construction where warranties depend on it."
        )

    thermal_hit = (
        "thermal confirmation" in mega
        or "thermal imaging" in mega
        or "thermal survey" in mega
        or "temperature variation" in mega
    )
    if thermal_hit:
        b4 = (
            "- **Thermal support:** Moisture-linked indications align with thermal imaging "
            "where cited in Section 3."
        )
    else:
        b4 = (
            "- **Thermal support:** Thermal corroboration was not cited in the supplied extracts."
        )

    b5 = (
        "- **Recommendation:** Commission follow-up inspection and prioritise remediation "
        "using Sections 3–4; note limitations in Section 5."
    )

    return [b1, b2, b3, b4, b5]


def _table_of_contents_lines(area_keys: list[str]) -> list[str]:
    """
    Numbered TOC aligned with document sections.

    Major items 1–5 track ``SECTION 1`` … ``SECTION 5``; subsection numbers mirror
    headings (including dynamic ``3.{n}`` observation blocks from ``area_keys``).
    """
    sub = "   - "
    lines: list[str] = ["## Table of Contents", ""]
    lines.append("- [Executive Summary](#sec-exec)")
    lines.append("")
    lines.append("1. [Introduction](#sec-1)")
    lines.append(f"{sub}[1.1 Background](#sec-1-1)")
    lines.append(f"{sub}[1.2 Objective](#sec-1-2)")
    lines.append(f"{sub}[1.3 Scope](#sec-1-3)")
    lines.append("2. [General Information](#sec-2)")
    lines.append(f"{sub}[2.1 Client Details](#sec-2-1)")
    lines.append(f"{sub}[2.2 Site Description](#sec-2-2)")
    lines.append("3. [Observations](#sec-3)")
    for i, ak in enumerate(area_keys, start=1):
        slug = _slug_anchor(str(ak))
        label = _safe_heading(_display_area_label(ak))
        lines.append(f"{sub}[3.{i} {label}](#sec-3-{slug})")
    if not area_keys:
        lines.append(f"{sub}*(No locations listed)*")
    lines.append("4. [Analysis & Suggestions](#sec-4)")
    lines.append(f"{sub}[4.1 Analysis summary table](#sec-4-1)")
    lines.append("5. [Limitations](#sec-5)")
    lines.append(f"{sub}[5.1 Reporting constraints](#sec-5-1)")
    lines.append(f"{sub}[5.2 Validation record](#sec-5-2)")
    lines.append("")
    return lines


_SECTION_5_STATIC_BULLETS: tuple[str, ...] = (
    "This report is based on visual inspection and available data",
    "Hidden defects may not be identified",
    "Further investigation may be required",
)


def _limitations_statement() -> str:
    """Narrows §5.1 without repeating §5 bullets or executive-summary wording."""
    return (
        "Confirm critical dimensions and latent defects on site where programmes "
        "or warranties depend on them."
    )


def _client_detail_lines(report: dict[str, Any]) -> list[str]:
    pairs = [
        ("Client / instructing party", _human_scalar(report.get("client_name"))),
        ("Prepared by", _human_scalar(report.get("prepared_by"))),
        ("Reference / job identifier", _human_scalar(report.get("reference_id"))),
        ("Report issue date", _human_scalar(report.get("report_date"))),
    ]
    lines: list[str] = []
    for label, value in pairs:
        if value == _NA:
            lines.append(f"- **{label}:** {_PLACEHOLDER_CLIENT_FIELD}")
        else:
            lines.append(f"- **{label}:** {_polish_client_text(value)}")
    return lines


def _markdown_table_cell(text: str, *, max_len: int = 320) -> str:
    """Normalise cell text for GitHub-flavour Markdown pipes."""
    raw = _inline(str(text)).strip()
    if not raw or raw == _NA:
        s = _TABLE_CELL_NA
    else:
        s = _polish_client_text(raw) or _TABLE_CELL_NA
    s = s.replace("|", " · ").replace("\n", " ")
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip(" ·.") + "…"
    return s


def _recommended_actions_cell(bucket: dict[str, Any]) -> str:
    rec = bucket.get("recommendations")
    actions: list[str] = []
    if isinstance(rec, dict):
        raw = rec.get("actions")
        if isinstance(raw, list):
            actions = [
                _polish_client_text(str(a).strip())
                for a in raw
                if isinstance(a, str) and str(a).strip()
            ]
    if not actions:
        return _markdown_table_cell(_NA)
    blob = "; ".join(f"{i + 1}. {a}" for i, a in enumerate(actions))
    return _markdown_table_cell(blob, max_len=420)


def _render_section4_analysis_table(
    areas: dict[str, Any], area_keys: list[str]
) -> list[str]:
    """Markdown table: Area | Root Cause | Severity | Recommended Action."""
    header = "| Area | Root Cause | Severity | Recommended Action |"
    sep = "| --- | --- | --- | --- |"
    lines = [header, sep]
    if not area_keys:
        empty = _markdown_table_cell(_NA)
        lines.append(f"| {empty} | {empty} | {empty} | {empty} |")
        return lines

    for area_key in area_keys:
        bucket = areas.get(area_key)
        if not isinstance(bucket, dict):
            continue
        area_cell = _markdown_table_cell(
            _safe_heading(_display_area_label(area_key))
        )

        rc = bucket.get("root_cause")
        if isinstance(rc, dict):
            root_cell = _markdown_table_cell(_human_scalar(rc.get("root_cause")))
        else:
            root_cell = _markdown_table_cell(_NA)

        sev = bucket.get("severity")
        if isinstance(sev, dict):
            sev_cell = _markdown_table_cell(_human_scalar(sev.get("severity")))
        else:
            sev_cell = _markdown_table_cell(_NA)

        act_cell = _recommended_actions_cell(bucket)
        lines.append(f"| {area_cell} | {root_cell} | {sev_cell} | {act_cell} |")

    return lines


def _site_description_block(report: dict[str, Any]) -> list[str]:
    addr = _human_scalar(report.get("site_address"))
    inspected = _human_scalar(report.get("inspection_date"))
    desc = report.get("site_description")
    desc_s = (
        _polish_client_text(_inline(str(desc).strip()))
        if isinstance(desc, str) and desc.strip()
        else _NA
    )
    addr_line = (
        _PLACEHOLDER_SITE_ADDRESS if addr == _NA else _polish_client_text(addr)
    )
    inspected_line = (
        _PLACEHOLDER_SITE_INSPECTION
        if inspected == _NA
        else _polish_client_text(inspected)
    )
    desc_line = (
        _PLACEHOLDER_SITE_DESC if desc_s == _NA else desc_s
    )
    return [
        f"- **Site address / location:** {addr_line}",
        f"- **Inspection date (source records):** {inspected_line}",
        f"- **Site description:** {desc_line}",
    ]


def _render_ddr_markdown(report: dict[str, Any]) -> str:
    """Assemble numbered DDR sections (professional formatter layout)."""
    areas_raw = report.get("areas")
    areas: dict[str, Any] = areas_raw if isinstance(areas_raw, dict) else {}
    area_keys = [k for k in _sorted_area_keys(areas) if not _skip_area(k)]

    toc_lines = _table_of_contents_lines(area_keys)
    exec_lines = _executive_summary_lines(areas, area_keys)

    blocks: list[str] = [
        *_cover_page_blocks(report),
        "## EXECUTIVE SUMMARY {#sec-exec}",
        "",
        *exec_lines,
        "",
        "---",
        "",
        *toc_lines,
        "---",
        "",
        "## SECTION 1: INTRODUCTION {#sec-1}",
        "",
        "### 1.1 Background {#sec-1-1}",
        "",
        _intro_paragraph(report, "background", _PLACEHOLDER_BACKGROUND),
        "",
        "### 1.2 Objective {#sec-1-2}",
        "",
        _intro_paragraph(report, "objective", _PLACEHOLDER_OBJECTIVE),
        "",
        "### 1.3 Scope {#sec-1-3}",
        "",
        _intro_paragraph(report, "scope", _PLACEHOLDER_SCOPE),
        "",
        "## SECTION 2: GENERAL INFORMATION {#sec-2}",
        "",
        "### 2.1 Client Details {#sec-2-1}",
        "",
        *_client_detail_lines(report),
        "",
        "### 2.2 Site Description {#sec-2-2}",
        "",
        *_site_description_block(report),
        "",
        "## SECTION 3: OBSERVATIONS {#sec-3}",
        "",
    ]

    image_counter = 1
    if not area_keys:
        blocks.append(
            "No discrete observation blocks were supplied for mapping into Section 3."
        )
        blocks.append("")
    else:
        for idx, area_key in enumerate(area_keys, start=1):
            bucket = areas.get(area_key)
            if not isinstance(bucket, dict):
                continue
            slug = _slug_anchor(str(area_key))
            heading_label = _safe_heading(_display_area_label(area_key))
            blocks.append(f"### 3.{idx} {heading_label} {{#sec-3-{slug}}}")
            blocks.append("")
            blocks.append("#### Observations:")
            blocks.append("")
            blocks.extend(
                _render_observations_compact(
                    bucket.get("observations"),
                    area_heading=heading_label,
                )
            )
            blocks.append("")
            blocks.append("#### Images:")
            blocks.append("")
            raw_images = bucket.get("images")
            prepared = _prepare_area_images(raw_images)
            observations = bucket.get("observations")
            captions_seen: set[str] = set()
            if not prepared:
                blocks.append(_IMG_NA)
            else:
                nfig = len(prepared)
                for emitted, img in enumerate(prepared):
                    caption_body = _professional_image_caption(
                        heading_label,
                        observations,
                        emitted,
                        img,
                        total_figures_in_area=nfig,
                    )
                    norm = caption_body.strip().lower()
                    if norm in captions_seen:
                        continue
                    captions_seen.add(norm)
                    path = img.get("path", "")
                    blocks.append(f"IMAGE {image_counter}: {caption_body}")
                    blocks.append("")
                    blocks.append(f"![]({path})")
                    blocks.append("")
                    image_counter += 1
            blocks.append("")

    blocks.extend(
        [
            "## SECTION 4: ANALYSIS & SUGGESTIONS {#sec-4}",
            "",
            "### 4.1 Analysis summary table {#sec-4-1}",
            "",
            *_render_section4_analysis_table(areas, area_keys),
            "",
        ]
    )

    blocks.extend(
        [
            "## SECTION 5: LIMITATIONS {#sec-5}",
            "",
            *[f"- {line}" for line in _SECTION_5_STATIC_BULLETS],
            "",
            "### 5.1 Reporting constraints {#sec-5-1}",
            "",
            _limitations_statement(),
            "",
            "### 5.2 Validation record {#sec-5-2}",
            "",
            "**Data completeness flags**",
            "",
            *_render_validation_missing(report.get("missing_info")),
            "",
            "**Conflicting observations**",
            "",
            *_render_validation_conflicts(report.get("conflicts")),
            "",
            "**Supplementary notes**",
            "",
            _supplementary_notes_text(report.get("additional_notes")),
            "",
        ]
    )

    return "\n".join(blocks).strip() + "\n"


def generate_professional_report(data: Any, images: Any) -> str:
    """
    Build a structured DDR Markdown document from merged/analysis payloads.

    Parameters
    ----------
    data :
        Either (a) merged map keyed by area name with buckets containing
        ``observations``, ``images``, ``root_cause``, ``severity``, ``recommendations``
        / ``actions``, optionally plus metadata keys such as ``property_summary``,
        ``missing_info``, ``conflicts``, ``additional_notes``; or (b) a report-shaped
        dict with an ``areas`` sub-dict of the same buckets.

        Introduction and general-information lines use supplied metadata when present;
        otherwise neutral placeholder wording is inserted (formatting layer only).
        Keys include ``background``, ``objective``, ``scope``, nested ``introduction``,
        and for Section 2 ``client_name``, ``prepared_by``, ``reference_id``,
        ``report_date``, ``site_address``, ``inspection_date``, ``site_description``.

    images :
        Supplemental imagery and routing, in any of these forms:

        - ``dict[str, list]`` — area key → list of ``{"path", "page"?}`` or path strings.
        - ``list[dict]`` — each item includes ``path`` and optionally ``page`` and one of
          ``area`` / ``zone`` / ``location`` / ``bucket`` naming the destination bucket.

        Items whose area cannot be resolved are skipped (no fabricated routing).
        Entries duplicate paths already present on a bucket are ignored.

    Returns
    -------
    str
        Full Markdown suitable for PDF export via common tooling.
    """
    if not isinstance(data, dict):
        meta: dict[str, Any] = {}
        areas: dict[str, Any] = {}
    else:
        meta, areas = _split_report_vs_merged(data)

    _merge_images_into_areas(areas, images)

    report: dict[str, Any] = {
        "property_summary": meta.get("property_summary") or meta.get("summary"),
        "areas": areas,
        "additional_notes": meta.get("additional_notes"),
        "missing_info": meta.get("missing_info", []),
        "conflicts": meta.get("conflicts", []),
    }
    if not isinstance(report["missing_info"], list):
        report["missing_info"] = []
    if not isinstance(report["conflicts"], list):
        report["conflicts"] = []

    for key in (
        "report_title",
        "client_name",
        "site_address",
        "site_description",
        "inspection_date",
        "report_date",
        "prepared_by",
        "reference_id",
        "background",
        "objective",
        "scope",
        "introduction",
    ):
        if key in meta:
            report[key] = meta[key]

    return _render_ddr_markdown(report)
