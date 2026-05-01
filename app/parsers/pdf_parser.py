"""PDF text and image extraction using PyMuPDF."""

from __future__ import annotations

from pathlib import Path
from typing import Any

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover — pip install pymupdf
    fitz = None

_OUTPUT_DIR = Path("output/images")
_MIN_WIDTH = 320
_MIN_HEIGHT = 240
_MIN_PIXELS = 120_000
_MIN_ASPECT = 0.4
_MAX_ASPECT = 2.8
_MIN_LUMA_STD = 18.0
_MIN_COLOR_STD = 8.0
_MIN_QUANTIZED_COLORS = 24
_MAX_DARK_MEAN = 10.0
_MAX_SOLID_STD = 6.0


def _safe_join_text(parts: list[str]) -> str:
    return "\n".join(parts).strip()


def _quantized_color_count(pix: "fitz.Pixmap", max_points: int = 12_000) -> int:
    """Approximate palette richness from sampled RGB pixels."""
    data = pix.samples
    nchan = int(getattr(pix, "n", 0))
    alpha = 1 if getattr(pix, "alpha", 0) else 0
    color_channels = max(1, nchan - alpha)
    pixels = int(getattr(pix, "width", 0)) * int(getattr(pix, "height", 0))
    if pixels <= 0:
        return 0
    step = max(1, pixels // max_points)
    out: set[tuple[int, int, int]] = set()
    stride = nchan

    for i in range(0, pixels, step):
        base = i * stride
        if base + (color_channels - 1) >= len(data):
            break
        if color_channels >= 3:
            r = data[base] >> 3
            g = data[base + 1] >> 3
            b = data[base + 2] >> 3
        else:
            v = data[base] >> 3
            r = v
            g = v
            b = v
        out.add((r, g, b))
        if len(out) >= 256:
            break
    return len(out)


def _image_variance_stats(
    pix: "fitz.Pixmap", max_points: int = 15_000
) -> tuple[float, float]:
    """Return luminance and per-channel std-dev from sampled pixels."""
    data = pix.samples
    nchan = int(getattr(pix, "n", 0))
    alpha = 1 if getattr(pix, "alpha", 0) else 0
    color_channels = max(1, nchan - alpha)
    pixels = int(getattr(pix, "width", 0)) * int(getattr(pix, "height", 0))
    if pixels <= 0:
        return 0.0, 0.0

    step = max(1, pixels // max_points)
    stride = nchan

    count = 0
    sum_l = 0.0
    sum_l2 = 0.0
    sum_c = 0.0
    sum_c2 = 0.0

    for i in range(0, pixels, step):
        base = i * stride
        if base + (color_channels - 1) >= len(data):
            break
        if color_channels >= 3:
            r = float(data[base])
            g = float(data[base + 1])
            b = float(data[base + 2])
        else:
            v = float(data[base])
            r = v
            g = v
            b = v

        luma = (0.299 * r) + (0.587 * g) + (0.114 * b)
        chan_mean = (r + g + b) / 3.0
        color_spread = (
            ((r - chan_mean) * (r - chan_mean))
            + ((g - chan_mean) * (g - chan_mean))
            + ((b - chan_mean) * (b - chan_mean))
        ) / 3.0

        sum_l += luma
        sum_l2 += luma * luma
        sum_c += color_spread
        sum_c2 += color_spread * color_spread
        count += 1

    if count <= 0:
        return 0.0, 0.0

    mean_l = sum_l / count
    var_l = max(0.0, (sum_l2 / count) - (mean_l * mean_l))
    mean_c = sum_c / count
    var_c = max(0.0, (sum_c2 / count) - (mean_c * mean_c))
    return var_l**0.5, var_c**0.5


def _looks_like_relevant_photo(
    pix: "fitz.Pixmap", info: dict[str, Any] | None = None
) -> bool:
    """Reject icons/symbols/solid blocks, keep rich photo/thermal content."""
    _ = info
    w = int(getattr(pix, "width", 0))
    h = int(getattr(pix, "height", 0))
    if w <= 0 or h <= 0:
        return False
    if w < _MIN_WIDTH or h < _MIN_HEIGHT:
        return False
    if (w * h) < _MIN_PIXELS:
        return False

    aspect = w / h
    if aspect < _MIN_ASPECT or aspect > _MAX_ASPECT:
        return False

    luma_std, color_std = _image_variance_stats(pix)
    if luma_std < _MAX_SOLID_STD:
        return False
    if luma_std < _MIN_LUMA_STD and color_std < _MIN_COLOR_STD:
        return False

    n_colors = _quantized_color_count(pix)
    if n_colors < _MIN_QUANTIZED_COLORS:
        return False

    # Near-black low-information frames are usually non-content artifacts.
    if luma_std < _MIN_LUMA_STD and color_std < _MIN_COLOR_STD:
        return False
    if color_std < _MIN_COLOR_STD and luma_std < (_MIN_LUMA_STD * 0.8):
        return False

    # Use mean luminance gate to drop almost-black placeholders.
    data = pix.samples
    nchan = int(getattr(pix, "n", 0))
    alpha = 1 if getattr(pix, "alpha", 0) else 0
    color_channels = max(1, nchan - alpha)
    sample_px = min(5000, w * h)
    step = max(1, (w * h) // sample_px)
    total_l = 0.0
    n = 0
    for i in range(0, w * h, step):
        base = i * nchan
        if base + (color_channels - 1) >= len(data):
            break
        if color_channels >= 3:
            r = float(data[base])
            g = float(data[base + 1])
            b = float(data[base + 2])
            luma = (0.299 * r) + (0.587 * g) + (0.114 * b)
        else:
            luma = float(data[base])
        total_l += luma
        n += 1
    mean_luma = (total_l / n) if n else 0.0
    if mean_luma <= _MAX_DARK_MEAN and luma_std <= _MAX_SOLID_STD:
        return False

    return True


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
                    pix = fitz.Pixmap(doc, xref)
                    try:
                        if not _looks_like_relevant_photo(pix):
                            continue
                    finally:
                        try:
                            pix = None
                        except (RuntimeError, ValueError):
                            pass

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

