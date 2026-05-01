"""Render structured DDR report payloads as Markdown."""

from __future__ import annotations

from typing import Any

from app.report.structured_formatter import render_professional_markdown


def format_markdown_report(report_data: dict[str, Any]) -> str:
    """
    Render ``report_data`` (from ``generate_ddr_report``) into client-style DDR
    Markdown: numbered sections, auto table of contents, area-wise observations,
    integrated analysis fields, and numbered image captions.
    """
    return render_professional_markdown(report_data)
