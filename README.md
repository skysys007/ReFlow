# ReFlow

> **A Systematic Workspace to Find, Organize & Review Research Papers**  
> ReFlow is a local-first workspace for a systematic approach to research: **find reliable papers**, verify venue credibility, and **organize and document them** in a structured Literature Review. Search across scholarly databases (with peer-reviewed, relevant papers surfaced first by default), inspect **SCImago Journal & Country Rank (1999–2025)** quartiles, **Scopus index status**, **CORE 2026** conference tiers, **CWTS Core / DOAJ / MEDLINE / FT50** lists, **FWCI**, citation percentiles, and safety checks, and save key findings directly into an editable Literature Review table synced to CSV/Excel.

---

## Features

1. **Find & Review Research Papers (`Find Papers` tab)**:
   - Search by keywords, topic, paper title, author, or paste a DOI directly.
   - Multi-provider discovery via **OpenAlex** (with automatic fallback to **Crossref** using bibliographic journal/conference article filtering, plus dedicated **arXiv** mode).
   - Default **Recommended** sorting balances search relevance with peer-reviewed quality (filtering out errata, letters, editorials, and retractions), while still letting you sort by Relevance, Quality Score, Citations, FWCI, or Newest.
   - Filter by **Quartile / CORE Tier** (`Q1`–`Q4`, `CORE A*`–`C`), **Scopus Indexed Only**, **Open Access Only**, **Exclude Preprints**, **CWTS Core**, and **Year Range**.
   - Each paper displays:
     - **Composite Quality Score (`0–100`)** split transparently into **Venue Prestige (`0–60`)** and **Paper Impact (`0–40`)**
     - **SCImago Quartiles**: Official `Q1–Q4` best quartile, per-subject category quartiles, SJR score, journal H-index, and 2015–2025 quartile & SJR history
     - **Scopus Index Rankings**: Active vs. discontinued coverage status, global SJR rank & percentile (out of 32,193 active 2025 venues), Scopus Source ID link, 2-year citations/doc, 3-year citation density, and official CiteScore/SNIP (when Elsevier key is configured)
     - **CORE 2026 Conference Rankings**: `A*`, `A`, `B`, `C` tiers for Computer Science conferences
     - **International Registries & Paper Metrics**: `CWTS Core`, `DOAJ` / `Diamond OA`, `MEDLINE`, `ERIH PLUS`, `CCF`, `FT50`, `UTD24`, `Norway`, `JUFO`, **FWCI**, citation percentiles, Overton policy citations, retraction flags, and suspected-hijacked warnings.

2. **Scopus & SCImago Journal Rankings Explorer (`Journal Rankings` tab)**:
   - Browse and search **75,539** Scopus/SCImago journals, conference proceedings, and book series locally in milliseconds by title, ISSN, publisher, quartile, subject area, type, and open-access status.

3. **Multimodal Paper Ingestion (`Evaluate Input` tab)**:
   - Evaluate papers from **Image Screenshots** (OCR + optional Gemini vision), **Abstract / Text**, **DOI / URL**, or **PDF Upload**, and approve saving extracted rows into the Literature Review table.

4. **Spreadsheet Literature Review Table (`Literature Review` tab)**:
   - 9-column table (`Title`, `Author`, `Journal`, `Year`, `Doi`, `Methodology`, `Result`, `Limitations`, `Relevance`) auto-synced to `literature_review.csv` and `literature_review.xlsx`, with CSV/Excel/Markdown export.

---

## Quick Start

```bash
cd /home/skysys/Desktop/Repositories/ReFlow
./run.sh
```

Open **`http://localhost:8000`** in your browser.

---

## Optional Configuration (`Settings` tab)

All search, local SCImago/Scopus/CORE rankings, and Crossref/OpenAlex lookups work out of the box with **no API keys required**. Optional keys can be added in **Settings**:
- **OpenAlex API Key**: Free personal key (`openalex.org/settings/api`) for 1,000+ daily searches instead of shared IP rate limits.
- **Elsevier / Scopus API Key**: Queries `api.elsevier.com/content/serial/title` for official CiteScore & SNIP.
- **Google Gemini API Key**: Enables AI vision screenshot parsing and abstract section extraction.

## Rebuilding the Local Rankings Database

The local SQLite index (`data/rankings.db`) is pre-built from SCImago (1999–2025) and CORE 2026 datasets via:
```bash
python3 scripts/build_rankings_db.py <sjr_parquet> <core_json> data/rankings.db
```
