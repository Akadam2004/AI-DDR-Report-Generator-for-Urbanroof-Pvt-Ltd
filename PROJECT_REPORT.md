# UrbanRoof AI DDR Pipeline - Full Project Report

## 1) Project Overview

This project is an end-to-end Python pipeline that converts two source documents:

- `data/inspection.pdf`
- `data/thermal.pdf`

into a structured, professional diagnostic report:

- `output/final_report.md`
- `output/final_report.pdf` (via Pandoc, if available)

The system blends deterministic processing with optional local LLM reasoning (Ollama `llama3`) to produce area-wise diagnostics that include:

- Observations
- Probable root causes
- Severity assessment
- Action recommendations
- Validation notes (missing evidence/conflicts)

The entry point is `app/main.py`.

---

## 2) High-Level Architecture

The codebase is organized into clear stages:

1. **Ingestion and parsing**
   - `app/parsers/pdf_parser.py`
2. **Extraction**
   - `app/extractors/inspection_extractor.py`
   - `app/extractors/thermal_extractor.py`
3. **Normalization and merge**
   - `app/processors/normalizer.py`
   - `app/processors/merger.py`
4. **Image-to-area routing and thermal linking**
   - `app/processors/image_mapper.py`
   - `app/processors/thermal_link.py`
5. **Reasoning enrichment**
   - `app/reasoning/root_cause.py`
   - `app/reasoning/severity.py`
   - `app/reasoning/recommendations.py`
6. **Validation**
   - `app/processors/validator.py`
7. **Report object assembly**
   - `app/report/generator.py`
8. **Professional Markdown rendering**
   - `app/formatter/professional_formatter.py`
   - helper: `app/report/structured_formatter.py`
9. **PDF rendering**
   - `app/utils/pdf_export.py`
   - template: `app/utils/pdf_header_footer.tex`

---

## 3) Runtime Flow (What Happens on `python3 app/main.py`)

`app/main.py` executes this sequence:

1. Parse both PDFs with `parse_pdf()`.
2. Extract structured inspection observations from narrative text using LLM (`extract_inspection_data()`).
3. Build one thermal summary observation (`extract_thermal_data()`).
4. Merge rows by normalized area (`merge_observations()`).
5. Map extracted images to area buckets using page text matching (`map_images_to_areas()`).
6. Add thermal confirmation observations to damp areas (`link_thermal_to_damp_areas()`).
7. Compute batched reasoning:
   - `batch_root_cause()`
   - `batch_severity()`
   - `batch_recommendations()`
8. Apply reasoning results into merged buckets.
9. Validate missing assets/provenance and conflicts (`detect_missing_info()`).
10. Generate structured DDR payload (`generate_ddr_report()`).
11. Render professional Markdown (`generate_professional_report()`).
12. Write `output/final_report.md`.
13. Convert Markdown to PDF (`export_to_pdf()`).

---

## 4) Core Data Contracts

### 4.1 Parsed PDF output

`parse_pdf()` returns:

- `text`: full concatenated text
- `pages`: list of `{ "page": int, "text": str }`
- `images`: list of `{ "path": "output/images/img_n.ext", "page": int }`

If parsing fails, it safely returns empty values (`text=""`, `images=[]`, `pages=[]`).

### 4.2 Observation row shape

Typical row fields:

- `area`
- `issue`
- `details`
- `temperature_anomaly` (thermal contexts)
- `source` (`inspection` or `thermal`)

### 4.3 Merged structure by area

`merge_observations()` produces:

- key: normalized area name
- value:
  - `observations`: list of merged/deduplicated rows
  - `sources`: sorted unique provenance list
  - `images`: list, initially empty then populated

### 4.4 Reasoning fields added later

Each area bucket gets:

- `root_cause`: `{ root_cause, reasoning, confidence }`
- `severity`: `{ severity, reasoning }`
- `recommendations`: `{ actions: [...] }`

---

## 5) Module-by-Module Explanation

## 5.1 `app/parsers/pdf_parser.py`

Responsibilities:

- Extract page text using PyMuPDF (`fitz`)
- Extract embedded images and save into `output/images/`
- Reuse image files for repeated xrefs while preserving page references
- Return resilient defaults on dependency/file/IO/runtime errors

Notable behavior:

- Sanitizes image extension
- Tracks image/page mapping for later area routing

## 5.2 `app/extractors/inspection_extractor.py`

Responsibilities:

- Convert free-form inspection narrative into strict JSON rows via LLM
- Enforce strict output schema and fallback safety

Strengths:

- Prompt asks for no inference beyond source text
- Normalizes missing values to `Not Available`
- Falls back to a single narrative-preserving row if LLM fails/returns empty

## 5.3 `app/extractors/thermal_extractor.py`

Responsibilities:

- Create one deterministic thermal summary row when thermal text exists
- Avoid heavy LLM dependency for thermal extraction

Output is intentionally compact:

- area: `thermal imaging summary`
- issue: fixed phrase confirming anomalies
- details: fixed interpretation line

## 5.4 `app/processors/normalizer.py`

Responsibilities:

- Canonical area naming for stable keying during merge and reporting

## 5.5 `app/processors/merger.py`

Responsibilities:

- Combine inspection + thermal rows under normalized area keys
- Track source provenance
- Dedupe observations by normalized issue
- Merge complementary fields when duplicate issue rows exist
- Sanitize weak placeholder issues with details-derived phrasing

## 5.6 `app/processors/image_mapper.py`

Responsibilities:

- Assign extracted images to area buckets using page-level text cues

Method:

- For each image page, choose an area only when match is unambiguous
- Uses longest substring preference to avoid collisions (`wall` vs `basement wall`)
- Adds images without duplicate paths

## 5.7 `app/processors/thermal_link.py`

Responsibilities:

- If thermal bucket exists, append a `Thermal confirmation` observation to damp areas
- Optionally copy thermal images into those damp area buckets
- Add `thermal` to `sources` when linked

Important:

- Thermal summary bucket key is normalized and typically excluded from final area listing

## 5.8 `app/reasoning/root_cause.py`

Responsibilities:

- Batch infer root causes per area (LLM + deterministic guardrails)
- Add standardized reasoning and confidence
- Prevent bad structural misclassification for moisture-heavy evidence
- Diversify generic moisture labels by area context

Fallback logic:

- If LLM output is missing/invalid, infer cause heuristically from issue/details keywords

## 5.9 `app/reasoning/severity.py`

Responsibilities:

- Batch assign `Critical` / `Moderate` / `Minor`
- Apply deterministic override rules

Key guardrails:

- Active seepage/leak -> force `Critical`
- Damp issue wording (without active leak) -> enforce `Moderate`
- Ensure non-empty professional reasoning text

## 5.10 `app/reasoning/recommendations.py`

Responsibilities:

- Generate practical action steps from area evidence
- Ensure at least two concrete actions where possible
- Use fallback templates by issue keywords if LLM fails

Also uses severity context to align urgency in recommendation style.

## 5.11 `app/processors/validator.py`

Responsibilities:

- Detect missing image/source evidence per area
- Detect intra-area conflicts for same issue with divergent details/anomalies

Outputs:

- `missing`: list of flags
- `conflicts`: list of conflict explanations

## 5.12 `app/report/generator.py`

Responsibilities:

- Build final structured report payload from enriched area buckets
- Fill missing reasoning fields if absent
- Exclude thermal summary bucket from area sections
- Build smart summary lines and additional notes from validation

## 5.13 `app/formatter/professional_formatter.py`

Responsibilities:

- Render polished DDR Markdown with consulting-style structure:
  - Cover page
  - Executive summary
  - Table of contents
  - Sections 1-5
  - Area-wise observations and images
  - Analysis summary table
  - Limitations and validation record

Formatting features:

- Professional caption generation
- Image numbering
- Placeholder-safe intro/general-info sections
- Validation notes rendering for non-technical readers

## 5.14 `app/report/structured_formatter.py`

Responsibilities:

- Shared formatting helpers (labels, anchors, sorting, display rules)
- Thermal area display and skip rules

## 5.15 `app/utils/llm.py`

Responsibilities:

- Connect to Ollama at `http://localhost:11434/api/generate`
- Use model `llama3`
- Prompt length control (`LLM_MAX_PROMPT_CHARS = 3000`)
- Caching integration (`app/utils/cache.py`)
- Retry loop and timeout handling

## 5.16 `app/utils/cache.py` and `utils/json_utils.py`

`app/utils/cache.py`:

- Simple JSON cache at `output/cache.json`
- Keyed by full prompt string

`utils/json_utils.py`:

- Cleans model output into parseable JSON
- Handles fenced code blocks and malformed wrappers
- Returns parsed object/list or empty list on failure

## 5.17 `app/utils/pdf_export.py`

Responsibilities:

- Call `pandoc` to convert Markdown to PDF
- Inject LaTeX header template for styling
- Print detailed stderr diagnostics when conversion fails

---

## 6) LLM Strategy and Reliability Design

The project is intentionally hybrid:

- **LLM where interpretation helps**: inspection structuring, root-cause/severity/recommendation inference
- **Deterministic where reliability matters**: thermal summary, safety overrides, fallbacks, output normalization, validation

Reliability patterns used:

- Strict JSON-only prompt constraints
- Prompt truncation budgets
- Response cleanup/parsing recovery
- Heuristic fallback pipelines
- Conservative defaults (`Not Available`, `Moderate`, fallback actions)

This design keeps report generation stable even with weak local model responses.

---

## 7) Inputs, Outputs, and Filesystem Behavior

## 7.1 Inputs

- `data/inspection.pdf`
- `data/thermal.pdf`

## 7.2 Generated artifacts

- `output/images/img_*` (parsed embedded images)
- `output/final_report.md` (primary report output)
- `output/final_report.pdf` (if Pandoc available)
- `output/cache.json` (LLM cache)

## 7.3 Git policy

Repository is prepared to avoid committing private/generated artifacts:

- `data/*.pdf` ignored
- report outputs and image dumps ignored
- `.gitkeep` placeholders retained for directory structure

---

## 8) Dependencies and Environment

From `requirements.txt`:

- `google-genai>=1.0`
- `pymupdf>=1.24`
- `python-dotenv>=1.0`
- `requests>=2.31`

Operational dependencies:

- Python 3.9+
- Ollama local server with `llama3`
- Pandoc + LaTeX toolchain (for PDF export)

---

## 9) Error Handling and Fallback Behavior

The pipeline favors successful completion over hard failure:

- Missing/invalid PDF parsing -> empty parse result instead of crash
- LLM timeout/network/JSON failures -> fallback heuristics
- Missing model output -> defaults and deterministic reasoning
- Missing Pandoc -> Markdown still produced, process exits with non-zero PDF code

This makes the system robust for local/offline and partially configured environments.

---

## 10) Strengths, Limitations, and Improvement Opportunities

### Strengths

- Clear staged architecture and strong module separation
- Good practical fallbacks for local model instability
- Professional output formatting suitable for stakeholder delivery
- Validation layer surfaces evidence gaps/conflicts explicitly

### Limitations

- Prompt cache keyed by raw prompt string can grow quickly
- Fixed thermal summary may underutilize rich thermal text
- Rule-based severity/root-cause guardrails may need calibration across domains
- Duplicate `utils` vs `app/utils` namespace can confuse maintainability

### Suggested next improvements

1. Add unit tests for all deterministic guards and validators.
2. Add schema validation (Pydantic/dataclasses) for every stage contract.
3. Add configurable model/provider settings via environment variables.
4. Add structured logging and run metadata (`run_id`, timings).
5. Add CI checks for lint/test/report generation smoke test.

---

## 11) How to Run (Operational Summary)

1. Place source PDFs in `data/`.
2. Ensure Ollama + model are available.
3. Install dependencies in virtual environment.
4. Run:

```bash
python3 app/main.py
```

5. Review:
   - `output/final_report.md`
   - `output/final_report.pdf` (if Pandoc configured)

---

## 12) Executive Conclusion

This project is a production-oriented local AI reporting pipeline for building diagnostics. It is designed to produce professional, readable DDR reports from imperfect source documents while maintaining output stability through strict formatting, deterministic safety rules, and fallback-first reasoning. The current implementation is strong for practical field reporting and is well-positioned for further hardening via tests, schemas, and configuration-driven deployment.
