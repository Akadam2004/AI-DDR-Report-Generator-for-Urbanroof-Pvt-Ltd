import subprocess
import sys
from pathlib import Path

_UTILS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _UTILS_DIR.parent.parent
_HEADER_TEX = _UTILS_DIR / "pdf_header_footer.tex"
_MD_OUT = _PROJECT_ROOT / "output" / "final_report.md"
_PDF_OUT = _PROJECT_ROOT / "output" / "final_report.pdf"


def export_to_pdf() -> int:
    """
    Render ``output/final_report.md`` to ``output/final_report.pdf`` via Pandoc.

    Loads ``pdf_header_footer.tex`` (margins, section spacing, lists, figures,
    tables) plus Pandoc variables for base font size and line spacing.

    Run from the project root (same as ``python app/main.py``).
    """
    header = _HEADER_TEX.resolve()
    cmd = [
        "pandoc",
        str(_MD_OUT),
        "-o",
        str(_PDF_OUT),
        "-V",
        "fontsize=11pt",
        "-V",
        "linestretch=1.13",
        "-H",
        str(header),
    ]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(_PROJECT_ROOT),
            check=False,
            capture_output=True,
            text=True,
        )
        code = int(proc.returncode)
        if code != 0:
            print(
                "\nPDF export failed (Markdown was still written). "
                f"Exit code {code}. Pandoc/LaTeX output:\n",
                file=sys.stderr,
            )
            if proc.stdout and proc.stdout.strip():
                print(proc.stdout, file=sys.stderr)
            if proc.stderr and proc.stderr.strip():
                print(proc.stderr, file=sys.stderr)
            print(
                f"\nTo debug: pandoc {_MD_OUT.name} -o {_PDF_OUT.name} -H {_HEADER_TEX.name} "
                "(from project root).\n",
                file=sys.stderr,
            )
        return code
    except FileNotFoundError:
        print(
            "\nPDF export skipped: `pandoc` not found on PATH. "
            f"See updated Markdown at {_MD_OUT}.\n",
            file=sys.stderr,
        )
        return 127
