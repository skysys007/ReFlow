"""Evidence-grounded research synthesis tools: gap identification, dataset analysis, and citation export."""

from __future__ import annotations

import hashlib
import re
from typing import Optional

from .database import get_cached_extraction, set_cached_extraction


_EMPTY_LIMITATIONS_MARKERS = (
    "not explicitly reported in the available source",
    "no explicit limitations found",
    "none reported",
)


def _has_real_limitation(text: Optional[str]) -> bool:
    clean = (text or "").strip().lower()
    if not clean:
        return False
    return not any(marker in clean for marker in _EMPTY_LIMITATIONS_MARKERS)


def _paper_label(p: dict) -> str:
    title = (p.get("title") or "Untitled").strip()
    if len(title) > 72:
        title = title[:69] + "..."
    yr = (p.get("year") or "").strip()
    doi = (p.get("doi") or "").strip()
    suffix = f" ({yr})" if yr else ""
    doi_part = f" [{doi}]" if doi else ""
    return f"{title}{suffix}{doi_part}"


def identify_research_gaps(papers: list[dict], topic_name: str = "") -> dict:
    """
    Identifies grounded research gaps across a set of saved papers strictly from their
    recorded limitations, methodologies, dataset/sample metadata, and scope coverage.
    Clearly separates author-reported limitations from inferred cross-study observations.
    """
    if not papers:
        return {
            "topic": topic_name or "Selected papers",
            "paper_count": 0,
            "author_reported_gaps": [],
            "inferred_cross_study_observations": [],
            "dataset_and_sample_overview": [],
            "summary": "No saved papers found for gap analysis.",
        }

    reported_gaps = []
    dataset_overview = []
    abstract_only_count = 0
    missing_limitations_count = 0
    missing_sample_count = 0
    journals_seen = set()
    years_seen = []

    for p in papers:
        label = _paper_label(p)
        eval_rep = p.get("evaluation_report") if isinstance(p.get("evaluation_report"), dict) else {}
        ext_det = eval_rep.get("extraction_details") if isinstance(eval_rep, dict) else {}
        if not isinstance(ext_det, dict):
            ext_det = {}
        meth_det = ext_det.get("methodology_details") if isinstance(ext_det.get("methodology_details"), dict) else {}
        lim_analysis = ext_det.get("limitations_analysis") if isinstance(ext_det.get("limitations_analysis"), dict) else {}

        scope = (ext_det.get("source_scope") or "").strip().lower()
        if scope in ("abstract", "metadata_only", ""):
            abstract_only_count += 1

        lim_text = (p.get("limitations") or "").strip()
        if _has_real_limitation(lim_text):
            author_lims = lim_analysis.get("author_reported_limitations") or []
            supporting = []
            for item in author_lims:
                if isinstance(item, dict) and item.get("statement"):
                    supporting.append({
                        "statement": item["statement"],
                        "section": item.get("section") or "Recorded limitations",
                        "page": item.get("page"),
                        "quote": item.get("source_passage") or "",
                    })
            reported_gaps.append({
                "paper_id": p.get("id"),
                "citation": label,
                "limitation": lim_text,
                "evidence_type": "author_reported",
                "supporting_passages": supporting,
            })
        else:
            missing_limitations_count += 1

        dataset = meth_det.get("dataset_and_source")
        sample = meth_det.get("sample_size")
        design = meth_det.get("study_design")
        algos = meth_det.get("algorithms_or_methods")
        if not sample:
            missing_sample_count += 1
        dataset_overview.append({
            "paper_id": p.get("id"),
            "citation": label,
            "source_scope": ext_det.get("source_scope") or "recorded_matrix",
            "study_design": design or "Not separated into structured slot",
            "dataset_and_source": dataset or "Not explicitly isolated",
            "sample_size": sample or "Not explicitly isolated",
            "algorithms_or_methods": algos or (p.get("methodology") or "")[:180],
        })

        if p.get("journal"):
            journals_seen.add(p["journal"])
        yr_m = re.search(r"(19|20)\d{2}", str(p.get("year") or ""))
        if yr_m:
            years_seen.append(int(yr_m.group(0)))

    # Cross-study observations (explicitly labeled as inferred synthesis from the corpus metadata)
    inferred_observations = []
    if abstract_only_count > 0:
        inferred_observations.append({
            "observation": (
                f"{abstract_only_count} of {len(papers)} papers lack full-text extraction "
                f"(abstract/matrix-only metadata). Full-text PDF evaluation is recommended before finalizing claims."
            ),
            "evidence_type": "ai_inferred_observation",
            "basis": "source_scope inventory across corpus",
        })
    if missing_limitations_count > 0:
        inferred_observations.append({
            "observation": (
                f"{missing_limitations_count} of {len(papers)} saved papers have no explicitly reported limitations "
                f"in the available source, indicating a reporting or source-depth gap."
            ),
            "evidence_type": "ai_inferred_observation",
            "basis": "explicit limitation coverage check",
        })
    if missing_sample_count > 0 and len(papers) >= 2:
        inferred_observations.append({
            "observation": (
                f"{missing_sample_count} of {len(papers)} studies do not isolate an explicit sample size in structured metadata, "
                f"limiting direct cross-cohort statistical power comparison."
            ),
            "evidence_type": "ai_inferred_observation",
            "basis": "structured sample_size slot coverage",
        })

    year_span = f"{min(years_seen)}–{max(years_seen)}" if years_seen else "Unknown span"
    summary = (
        f"Analyzed {len(papers)} saved paper(s) across {len(journals_seen)} venue(s) ({year_span}). "
        f"Found {len(reported_gaps)} study/studies with author-reported limitations and {len(inferred_observations)} inferred corpus observation(s)."
    )

    return {
        "topic": topic_name or "Selected papers",
        "paper_count": len(papers),
        "year_span": year_span,
        "venue_count": len(journals_seen),
        "author_reported_gaps": reported_gaps,
        "inferred_cross_study_observations": inferred_observations,
        "dataset_and_sample_overview": dataset_overview,
        "summary": summary,
    }


def _slug_cite_key(paper: dict) -> str:
    first_author = ((paper.get("author") or "ref").split(",")[0].strip().split()[-1] if paper.get("author") else "ref")
    first_author = re.sub(r"[^A-Za-z0-9]", "", first_author) or "ref"
    yr = re.sub(r"[^0-9]", "", str(paper.get("year") or ""))[:4] or "nd"
    pid = paper.get("id") or "0"
    return f"{first_author.lower()}{yr}_{pid}"


def format_citations(papers: list[dict], style: str = "bibtex") -> str:
    norm_style = (style or "bibtex").strip().lower()
    entries = []
    for idx, p in enumerate(papers, start=1):
        title = (p.get("title") or "Untitled").strip()
        author = (p.get("author") or "Unknown Author").strip()
        journal = (p.get("journal") or "Unknown Venue").strip()
        year = (p.get("year") or "n.d.").strip()
        doi = (p.get("doi") or "").strip()

        if norm_style == "bibtex":
            key = _slug_cite_key(p)
            doi_line = f",\n  doi = {{{doi}}}" if doi else ""
            entries.append(
                f"@article{{{key},\n"
                f"  title = {{{title}}},\n"
                f"  author = {{{author}}},\n"
                f"  journal = {{{journal}}},\n"
                f"  year = {{{year}}}{doi_line}\n"
                f"}}"
            )
        elif norm_style == "ris":
            lines = [
                "TY  - JOUR",
                f"TI  - {title}",
                f"AU  - {author}",
                f"JO  - {journal}",
                f"PY  - {year}",
            ]
            if doi:
                lines.append(f"DO  - {doi}")
            lines.append("ER  - ")
            entries.append("\n".join(lines))
        elif norm_style == "ieee":
            doi_str = f" doi: {doi}." if doi else ""
            entries.append(f"[{idx}] {author}, \"{title},\" {journal}, {year}.{doi_str}")
        else:  # apa
            doi_str = f" https://doi.org/{doi}" if doi else ""
            entries.append(f"{author} ({year}). {title}. {journal}.{doi_str}")

    sep = "\n\n" if norm_style in ("bibtex", "ris") else "\n"
    return sep.join(entries)


def extraction_cache_key(mode: str, raw_identifier: str) -> str:
    digest = hashlib.sha256(f"{mode}:{raw_identifier}".encode("utf-8")).hexdigest()
    return digest


def try_get_cached_public_extraction(mode: str, raw_identifier: str) -> Optional[dict]:
    if not raw_identifier:
        return None
    return get_cached_extraction(extraction_cache_key(mode, raw_identifier))


def save_public_extraction_cache(mode: str, raw_identifier: str, result: dict):
    if not raw_identifier or not isinstance(result, dict):
        return
    set_cached_extraction(extraction_cache_key(mode, raw_identifier), mode, result)
