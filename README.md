# UrbanRoof DDR pipeline

Python pipeline that reads **building inspection** and **thermal survey** PDFs, merges structured observations, runs optional **LLM-assisted** reasoning (via **Ollama**), and writes a Markdown **DDR-style report**.

## Prerequisites

- **Python** 3.9+ (3.9 used in development)
- **Ollama** running locally with the **`llama3`** model (`http://localhost:11434`), matching `app/utils/llm.py`
- PDF inputs placed under **`data/`** (see below)

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Input layout

Place PDFs at:

- `data/inspection.pdf`
- `data/thermal.pdf`

These paths are gitignored in this repository so proprietary survey files are not committed. Copy your own PDFs into `data/` after cloning.

If these files are missing, the pipeline may exit or produce empty extracts depending on your PDF parser behavior.

## Run

From the repository root:

```bash
python3 app/main.py
```

**Output:**

- `output/final_report.md` — generated report
- `output/cache.json` — LLM response cache (ignored by Git; delete to force fresh model calls)

## How it works (short)

1. **Parse** PDFs (`app/parsers/pdf_parser.py`).
2. **Extract** inspection rows with the LLM (`app/extractors/inspection_extractor.py`); thermal summary is template-based (`app/extractors/thermal_extractor.py`).
3. **Merge** by area, map images, link thermal confirmation to damp zones (`app/processors/`).
4. **Batch LLM** (or heuristics on failure): root cause label, severity, recommendations (`app/reasoning/`).
5. **Deterministic rules** refine severity, root-cause wording, reasoning lines, and summary copy.
6. **Format** Markdown (`app/report/formatter.py`).

## Project layout

```
app/
  main.py              # Entry point
  extractors/          # Inspection (LLM) + thermal (no LLM)
  parsers/             # PDF parsing
  processors/          # Merge, images, thermal link, validation
  reasoning/           # Root cause, severity, recommendations
  report/              # Report payload + Markdown
  utils/               # LLM client, cache
utils/                 # Shared JSON helpers
data/                  # Input PDFs (not committed if large)
output/                # Report + cache (cache gitignored)
```

## License / academic use

Add your license or course attribution here if required.
