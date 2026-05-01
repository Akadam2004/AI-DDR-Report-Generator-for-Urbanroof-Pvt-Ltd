"""PDF text and image extraction using PyMuPDF."""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover — pip install pymupdf
    fitz = None

_OUTPUT_DIR = Path("output/images")


def _safe_join_text(parts: list[str]) -> str:
    return "\n".join(parts).strip()


def parse_pdf(file_path: str) -> dict[str, Any]:
    """
    Extract plain text (page order) and embedded images from a PDF.

    Images are written under ``output/images/`` as ``img_<n>.<ext>`` with
    unique counters. Re-used image xrefs share one file; each in-document
    reference adds a separate ``images`` entry with its ``page``.

    On failure (missing dependency, missing file, corrupt PDF, IO errors),
    returns ``{\"text\": \"\", \"images\": [], \"pages\": []}``. ``pages`` lists
    ``{\"page\": int, \"text\": str}`` for page-level keyword alignment (e.g.
    image routing).
    """
    empty: dict[str, Any] = {"text": "", "images": [], "pages": []}

    if fitz is None:
        return empty

    src = Path(file_path).expanduser()
    try:
        src = src.resolve()
    except OSError:
        return empty

    if not src.is_file():
        return empty

    try:
        _OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        doc = fitz.open(src)
    except (OSError, ValueError, RuntimeError):
        return empty

    text_parts: list[str] = []
    images_out: list[dict[str, Any]] = []
    xref_to_rel: dict[int, str] = {}
    img_counter = 0

    try:
        for page_index in range(len(doc)):
            page = doc[page_index]
            page_no = page_index + 1

            try:
                text_parts.append(page.get_text())
            except (RuntimeError, ValueError):
                text_parts.append("")

            try:
                img_infos = page.get_images(full=True)
            except (RuntimeError, ValueError):
                continue

            for img_info in img_infos:
                xref = img_info[0]
                if xref in xref_to_rel:
                    images_out.append(
                        {"path": xref_to_rel[xref], "page": page_no}
                    )
                    continue

                try:
                    info = doc.extract_image(xref)
                    raw = info.get("image")
                    if not raw:
                        continue
                    ext = (info.get("ext") or "png").strip().lower()
                    if not ext or "/" in ext or "\\" in ext or ext.startswith("."):
                        ext = "png"

                    img_counter += 1
                    filename = f"img_{img_counter}.{ext}"
                    dest = _OUTPUT_DIR / filename
                    rel_posix = Path("output/images") / filename
                    rel = rel_posix.as_posix()

                    dest.write_bytes(raw)
                    xref_to_rel[xref] = rel
                    images_out.append({"path": rel, "page": page_no})
                except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                    continue

        pages_out = [
            {"page": i + 1, "text": (text_parts[i] or "").strip()}
            for i in range(len(text_parts))
        ]
        return {
            "text": _safe_join_text(text_parts),
            "images": images_out,
            "pages": pages_out,
        }
    finally:
        try:
            doc.close()
        except (RuntimeError, ValueError):
            pass

