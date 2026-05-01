"""Attach PDF images to merged area buckets using page-local text cues."""

from __future__ import annotations

import copy
from typing import Any


def _collapse_ws(s: str) -> str:
    return " ".join(str(s).lower().split())


def _area_tokens(area_key: str) -> list[str]:
    return [t for t in _collapse_ws(area_key).split() if t]


def _pick_single_area_for_page(page_lower: str, area_keys: list[str]) -> str | None:
    """
    Resolve at most one area key mentioned on this page.

    Prefer longest substring matches so shorter keys like ``wall`` do not
    collide when ``basement wall`` matches.
    """
    keys = [k for k in area_keys if isinstance(k, str) and k.strip()]
    if not keys:
        return None

    substring_hits: list[str] = []
    for key in keys:
        ck = _collapse_ws(key)
        if ck and ck in page_lower:
            substring_hits.append(key)

    if substring_hits:
        substring_hits.sort(key=len, reverse=True)
        longest = len(substring_hits[0])
        top = [a for a in substring_hits if len(a) == longest]
        if len(top) == 1:
            return top[0]
        return None

    token_hits: list[str] = []
    for key in keys:
        tokens = _area_tokens(key)
        if len(tokens) < 2:
            continue
        if all(tok in page_lower for tok in tokens):
            token_hits.append(key)

    if len(token_hits) == 1:
        return token_hits[0]

    return None


def map_images_to_areas(
    parsed_pdf: dict[str, Any],
    merged_data: dict[str, Any],
    image_type: str = "",
) -> dict[str, Any]:
    """
    Match embedded PDF images to merged areas using image ``page`` plus page
    text from ``parsed_pdf["pages"]``. Area phrases must appear unambiguously
    on that page; otherwise the image is not assigned (bucket ``images`` stay
    empty).

    ``parsed_pdf`` should include ``pages`` (list of ``page`` / ``text``) and
    ``images`` (``path``, ``page``). Returns a deep copy of ``merged_data``
    with ``images`` lists updated.
    """
    if not isinstance(merged_data, dict):
        return {}

    out: dict[str, Any] = copy.deepcopy(merged_data)

    for bucket in out.values():
        if isinstance(bucket, dict):
            bucket.setdefault("images", [])

    if not isinstance(parsed_pdf, dict):
        return out

    page_text_by_num: dict[int, str] = {}
    pages_raw = parsed_pdf.get("pages")
    if isinstance(pages_raw, list):
        for entry in pages_raw:
            if not isinstance(entry, dict):
                continue
            page_no = entry.get("page")
            text = entry.get("text")
            if isinstance(page_no, int) and isinstance(text, str):
                page_text_by_num[page_no] = text

    area_keys_list = list(out.keys())

    images_raw = parsed_pdf.get("images")
    if not isinstance(images_raw, list):
        return out

    for img in images_raw:
        if not isinstance(img, dict):
            continue
        page = img.get("page")
        path = img.get("path")
        if not isinstance(page, int) or not isinstance(path, str):
            continue
        path_clean = path.strip()
        if not path_clean:
            continue

        page_text = page_text_by_num.get(page)
        if page_text is None:
            continue

        page_lower = _collapse_ws(page_text)
        chosen = _pick_single_area_for_page(page_lower, area_keys_list)
        if chosen is None:
            continue

        bucket = out.get(chosen)
        if not isinstance(bucket, dict):
            continue

        images_list = bucket.setdefault("images", [])
        existing_paths: set[str] = set()
        for item in images_list:
            if isinstance(item, dict):
                pth = item.get("path")
                if isinstance(pth, str):
                    existing_paths.add(pth.strip())
            elif isinstance(item, str):
                existing_paths.add(item.strip())

        if path_clean in existing_paths:
            continue

        entry: dict[str, Any] = {"path": path_clean, "page": page}
        t = str(image_type).strip().lower()
        if t in {"thermal", "inspection"}:
            entry["image_type"] = t
        images_list.append(entry)

    return out
