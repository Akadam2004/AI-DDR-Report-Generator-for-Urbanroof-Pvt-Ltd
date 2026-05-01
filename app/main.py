"""End-to-end DDR pipeline entrypoint."""

from __future__ import annotations

import sys
import warnings

# macOS system Python often uses LibreSSL; urllib3 v2 emits a noisy (harmless) warning.
warnings.filterwarnings(
    "ignore",
    message=r"urllib3 v2 only supports OpenSSL.*",
)

from pathlib import Path
from typing import Any

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.extractors.inspection_extractor import extract_inspection_data
from app.extractors.thermal_extractor import extract_thermal_data
from app.parsers.pdf_parser import parse_pdf
from app.processors.image_mapper import map_images_to_areas
from app.processors.merger import merge_observations
from app.processors.thermal_link import link_thermal_to_damp_areas
from app.processors.validator import detect_missing_info
from app.reasoning.recommendations import (
    apply_batch_recommendations,
    batch_recommendations,
)
from app.reasoning.root_cause import apply_batch_root_causes, batch_root_cause
from app.reasoning.severity import apply_batch_severity, batch_severity
from app.formatter.professional_formatter import generate_professional_report
from app.report.generator import generate_ddr_report
from app.utils.pdf_export import export_to_pdf


def run_pipeline() -> None:
    """
    Parse inspection + thermal PDFs, merge findings, attach imagery routing,
    enrich each area with reasoning outputs, validate, render professional DDR
    Markdown via ``generate_professional_report``, write ``output/final_report.md``,
    then export PDF via Pandoc when ``export_to_pdf`` runs.
    """
    root = _PROJECT_ROOT

    inspection = parse_pdf(str(root / "data" / "inspection.pdf"))
    thermal = parse_pdf(str(root / "data" / "thermal.pdf"))

    inspection_text = inspection.get("text") if isinstance(inspection, dict) else ""
    thermal_text = thermal.get("text") if isinstance(thermal, dict) else ""
    inspection_data = extract_inspection_data(str(inspection_text or ""))
    thermal_data = extract_thermal_data(str(thermal_text or ""))

    merged = merge_observations(inspection_data, thermal_data)
    merged = map_images_to_areas(inspection, merged, image_type="inspection")
    merged = map_images_to_areas(thermal, merged, image_type="thermal")
    link_thermal_to_damp_areas(merged)

    root_causes = batch_root_cause(merged)
    severities = batch_severity(merged)
    recommendations = batch_recommendations(merged)

    apply_batch_root_causes(merged, root_causes)
    apply_batch_severity(merged, severities)
    apply_batch_recommendations(merged, recommendations)

    validation = detect_missing_info(merged)

    final_data = generate_ddr_report(merged, validation)

    images: list[dict[str, Any]] = []
    for parsed in (inspection, thermal):
        if not isinstance(parsed, dict):
            continue
        raw = parsed.get("images")
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict):
                    images.append(item)

    report = generate_professional_report(final_data, images)

    out_dir = root / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "final_report.md"
    out_path.write_text(report, encoding="utf-8")

    pdf_rc = export_to_pdf()
    if pdf_rc != 0:
        sys.exit(pdf_rc)


if __name__ == "__main__":
    run_pipeline()
