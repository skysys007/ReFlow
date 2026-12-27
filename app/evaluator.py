import math
from datetime import datetime
from typing import Optional


def format_percentile(value, short: bool = False) -> str:
    """Formats a 0-100 percentile safely: integers get English ordinals (11th/12th/13th), fractional values omit ordinals."""
    if value is None or isinstance(value, bool):
        return ""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return ""
    if math.isnan(num) or math.isinf(num) or num < 0.0 or num > 100.0:
        return ""
    rounded = round(num, 2)
    unit = "pct" if short else "percentile"
    if rounded.is_integer():
        n = int(rounded)
        if 11 <= (n % 100) <= 13:
            suffix = "th"
        else:
            suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix} {unit}"
    num_str = f"{rounded:.2f}".rstrip("0").rstrip(".")
    return f"{num_str} {unit}"

from .academic_api import (
    fetch_elsevier_serial_metrics,
    get_wikidata_identifiers,
    search_openalex_source,
)
from .rankings import lookup_core_conference, lookup_sjr_venue

LIST_LABELS = {
    "cwts-core": {"label": "CWTS Core (Leiden)", "tier": "core"},
    "doaj": {"label": "DOAJ Verified OA", "tier": "oa"},
    "medline": {"label": "MEDLINE / PubMed", "tier": "index"},
    "erih-plus": {"label": "ERIH PLUS", "tier": "index"},
    "ft50": {"label": "FT50 Top Business", "tier": "elite"},
    "utd24": {"label": "UTD24 Top Business", "tier": "elite"},
    "ccf-a": {"label": "CCF Class A", "tier": "elite"},
    "ccf-b": {"label": "CCF Class B", "tier": "strong"},
    "ccf-c": {"label": "CCF Class C", "tier": "standard"},
    "norway-2": {"label": "Norway Register L2", "tier": "elite"},
    "norway-1": {"label": "Norway Register L1", "tier": "standard"},
    "jufo-3": {"label": "JUFO Tier 3 (Top)", "tier": "elite"},
    "jufo-2": {"label": "JUFO Tier 2 (Leading)", "tier": "strong"},
    "jufo-1": {"label": "JUFO Tier 1", "tier": "standard"},
    "anvur-class-a": {"label": "ANVUR Class A", "tier": "elite"},
    "dongbi-a": {"label": "Dongbi Grade A", "tier": "elite"},
    "dongbi-b": {"label": "Dongbi Grade B", "tier": "strong"},
    "poland-200": {"label": "Poland 200 pts", "tier": "elite"},
    "poland-140": {"label": "Poland 140 pts", "tier": "strong"},
}


def decode_listed_in(listed_in: list[str]) -> list[dict]:
    badges = []
    seen = set()
    for code in listed_in or []:
        info = LIST_LABELS.get(code)
        if info and code not in seen:
            seen.add(code)
            badges.append({"id": code, "label": info["label"], "tier": info["tier"]})
    return badges


def _is_preprint_venue(journal_name: str, oa_source: dict, work_type: str = "") -> bool:
    if work_type == "preprint":
        return True
    if (oa_source or {}).get("is_preprint_repository"):
        return True
    low = (journal_name or "").lower()
    return any(tok in low for tok in ["arxiv", "biorxiv", "medrxiv", "chemrxiv", "ssrn", "research square", "preprint"])


def evaluate_journal(
    journal_name: str,
    issn=None,
    oa_source_hint: Optional[dict] = None,
    use_external_source_lookup: bool = True,
) -> dict:
    """
    Evaluates a publication venue using:
    1. Local authoritative SCImago/Scopus 1999-2025 SQLite database
    2. Local CORE 2026 Computer Science conference rankings
    3. OpenAlex Source metadata & external trust lists (CWTS Core, DOAJ, MEDLINE, FT50, etc.)
    4. Optional Elsevier Serial Title API (when configured) & Wikidata fallback
    """
    if not journal_name and not issn and not oa_source_hint:
        return {"error": "No journal title or ISSN provided for evaluation."}

    oa_source = dict(oa_source_hint or {})
    if use_external_source_lookup and (not oa_source or not oa_source.get("summary_stats")):
        fetched = search_openalex_source(
            journal_name=journal_name,
            issn=(issn[0] if isinstance(issn, list) and issn else issn),
        )
        if fetched:
            # Merge without losing hint fields
            merged = dict(fetched)
            merged.update({k: v for k, v in oa_source.items() if v is not None})
            if fetched.get("summary_stats"):
                merged["summary_stats"] = fetched["summary_stats"]
            oa_source = merged

    display_name = oa_source.get("display_name") or journal_name or "Unknown Venue"
    all_issns = []
    for candidate in ([issn] if isinstance(issn, str) else (issn or [])) + ([oa_source.get("issn_l")] if oa_source.get("issn_l") else []) + (oa_source.get("issn") or []):
        if candidate and candidate not in all_issns:
            all_issns.append(candidate)
    issn_l = oa_source.get("issn_l") or (all_issns[0] if all_issns else "")

    # 1. Authoritative SCImago/Scopus lookup
    sjr_match = lookup_sjr_venue(journal_name=display_name, issns=all_issns)
    if not sjr_match.get("found") and journal_name and journal_name != display_name:
        sjr_match = lookup_sjr_venue(journal_name=journal_name, issns=all_issns)

    # 2. CORE 2026 Conference lookup
    core_match = lookup_core_conference(display_name)
    if not core_match.get("found") and journal_name and journal_name != display_name:
        core_match = lookup_core_conference(journal_name)

    # 3. Optional Elsevier API lookup (if API key configured and useful)
    elsevier_data = fetch_elsevier_serial_metrics(issn=issn_l, title=display_name) if use_external_source_lookup else {}

    # Combine identifiers & stats preferring authoritative SCImago/Scopus + Elsevier
    scopus_source_id = (
        sjr_match.get("source_id")
        or elsevier_data.get("source_id")
        or None
    )
    if not scopus_source_id and use_external_source_lookup:
        wikidata_url = (oa_source.get("ids") or {}).get("wikidata")
        if wikidata_url:
            wiki_ids = get_wikidata_identifiers(wikidata_url)
            scopus_source_id = wiki_ids.get("scopus_id")

    summary_stats = oa_source.get("summary_stats") or {}
    oa_two_yr = summary_stats.get("2yr_mean_citedness")
    oa_h_index = summary_stats.get("h_index")
    oa_i10_index = summary_stats.get("i10_index")

    is_preprint = _is_preprint_venue(display_name, oa_source)
    is_suspected_hijacked = bool(oa_source.get("is_suspected_hijacked"))
    is_core_wos = bool(oa_source.get("is_core")) or ("cwts-core" in (oa_source.get("listed_in") or []))
    is_oa = bool(sjr_match.get("open_access")) or bool(oa_source.get("is_oa"))
    is_diamond_oa = bool(sjr_match.get("open_access_diamond"))
    is_doaj = bool(oa_source.get("is_in_doaj")) or ("doaj" in (oa_source.get("listed_in") or []))
    listed_badges = decode_listed_in(oa_source.get("listed_in") or [])

    host_org = sjr_match.get("publisher") or oa_source.get("host_organization_name") or "Unknown Publisher"
    country = sjr_match.get("country") or oa_source.get("country_code") or ""
    region = sjr_match.get("region") or ""
    homepage = oa_source.get("homepage_url") or ""
    issn_str = sjr_match.get("issn") or (", ".join(all_issns) if all_issns else "Not available")

    # Scopus Evaluation
    sjr_found = bool(sjr_match.get("found"))
    sjr_active = bool(sjr_match.get("is_active_in_scopus"))
    latest_sjr_year = sjr_match.get("latest_year")

    if is_preprint:
        scopus_indexed = False
        scopus_status = "Preprint Repository (Not Peer-Reviewed Scopus Journal)"
    elif sjr_found and sjr_active:
        scopus_indexed = True
        scopus_status = f"Active in Scopus ({latest_sjr_year} Edition)"
    elif sjr_found and not sjr_active:
        scopus_indexed = False
        scopus_status = f"Discontinued / Inactive in Scopus (Last SJR: {latest_sjr_year})"
    elif elsevier_data.get("source_id"):
        scopus_indexed = True
        scopus_status = "Active in Scopus (Verified via Elsevier API)"
    elif scopus_source_id:
        scopus_indexed = True
        scopus_status = "Listed in Scopus (Source ID Verified)"
    else:
        scopus_indexed = False
        scopus_status = "Not Found in Scopus / SCImago Catalog"

    scopus_link = (
        f"https://www.scopus.com/sourceid/{scopus_source_id}"
        if scopus_source_id
        else f"https://www.scopus.com/sources.uri"
    )

    citescore_official = elsevier_data.get("citescore")
    cit_2yr = sjr_match.get("citations_doc_2years")
    if cit_2yr is None and oa_two_yr is not None:
        cit_2yr = round(float(oa_two_yr), 2)
    three_yr_density = sjr_match.get("three_year_citation_density")

    scopus_rank = sjr_match.get("rank")
    scopus_total = sjr_match.get("year_total_ranked")
    scopus_percentile = sjr_match.get("percentile")

    scopus_details_parts = []
    if scopus_rank and scopus_total:
        pct_str = format_percentile(scopus_percentile)
        pct_suffix = f" ({pct_str})" if pct_str else ""
        scopus_details_parts.append(f"Global SJR Rank #{scopus_rank:,} of {scopus_total:,}{pct_suffix}.")
    if sjr_match.get("coverage"):
        scopus_details_parts.append(f"Coverage: {sjr_match['coverage']}.")
    if three_yr_density is not None:
        scopus_details_parts.append(f"3-Yr Citation Density: {three_yr_density}/doc.")
    if not scopus_details_parts:
        works_cnt = oa_source.get("works_count") or 0
        scopus_details_parts.append(
            f"OpenAlex tracks {works_cnt:,} works for this venue." if works_cnt else "No verified Scopus serial record found."
        )

    scopus_report = {
        "status": scopus_status,
        "is_indexed": scopus_indexed,
        "discontinued": bool(sjr_found and not sjr_active),
        "latest_year": latest_sjr_year,
        "source_id": scopus_source_id,
        "rank": scopus_rank,
        "total_ranked": scopus_total,
        "percentile": scopus_percentile,
        "coverage": sjr_match.get("coverage") or "",
        "citescore_official": float(citescore_official) if citescore_official is not None else None,
        "citescore_approx": float(citescore_official) if citescore_official is not None else three_yr_density,
        "citations_doc_2years": cit_2yr,
        "three_year_citation_density": three_yr_density,
        "snip": float(elsevier_data["snip"]) if elsevier_data.get("snip") is not None else None,
        "verification_link": scopus_link,
        "details": " ".join(scopus_details_parts),
    }

    # Web of Science / CWTS Core & International Registries Evaluation
    wos_link = f"https://mjl.clarivate.com/search-results?issn={issn_l}" if issn_l else "https://mjl.clarivate.com/"
    if is_preprint:
        wos_status = "Preprint Server (Not in Core Collection)"
    elif is_core_wos:
        wos_status = "CWTS Core / Major Citation Index"
    elif any(b["tier"] == "elite" for b in listed_badges):
        wos_status = "Recognized in Selective International Registries"
    elif scopus_indexed:
        wos_status = "Check Clarivate MJL (Scopus Verified, CWTS Unlisted)"
    else:
        wos_status = "Not Listed in CWTS Core"

    wos_report = {
        "status": wos_status,
        "is_indexed": is_core_wos,
        "impact_factor_proxy": cit_2yr,
        "is_open_access": is_oa,
        "is_diamond_oa": is_diamond_oa,
        "in_doaj": is_doaj,
        "apc_usd": oa_source.get("apc_usd"),
        "listed_in": listed_badges,
        "verification_link": wos_link,
        "details": (
            f"CWTS Core: {'Yes' if is_core_wos else 'No'} • "
            f"2-Yr Citations/Doc: {cit_2yr if cit_2yr is not None else 'N/A'} • "
            f"Registries: {', '.join(b['label'] for b in listed_badges) if listed_badges else 'None listed'}"
        ),
    }

    # SCImago (SJR) & Quartile Evaluation
    best_quartile = sjr_match.get("best_quartile") or "Unranked"
    h_index = sjr_match.get("h_index") if sjr_match.get("h_index") is not None else oa_h_index
    sjr_score = sjr_match.get("sjr")
    if sjr_score is None and elsevier_data.get("sjr") is not None:
        try:
            sjr_score = round(float(elsevier_data["sjr"]), 3)
        except Exception:
            sjr_score = None

    scimago_link = (
        f"https://www.scimagojr.com/journalsearch.php?q={scopus_source_id}&tip=sid&exact=true"
        if scopus_source_id
        else (f"https://www.scimagojr.com/journalsearch.php?q={issn_l}" if issn_l else f"https://www.scimagojr.com/journalsearch.php?q={display_name}")
    )

    if best_quartile in ("Q1", "Q2", "Q3", "Q4"):
        scimago_status = f"SCImago {best_quartile} ({latest_sjr_year})"
    elif sjr_found and sjr_match.get("type") == "conference and proceedings":
        scimago_status = f"Scopus Proceedings (#{scopus_rank:,})" if scopus_rank else "Scopus Proceedings"
    elif core_match.get("found"):
        scimago_status = f"CORE {core_match['rank']} Conference"
    elif is_preprint:
        scimago_status = "Preprint Repository"
    else:
        scimago_status = "Unranked in SCImago"

    scimago_report = {
        "status": scimago_status,
        "best_quartile": best_quartile,
        "h_index": h_index,
        "i10_index": oa_i10_index,
        "sjr": sjr_score,
        "sjr_approx": sjr_score,  # compatibility field
        "rank": scopus_rank,
        "percentile": scopus_percentile,
        "categories": sjr_match.get("categories") or [],
        "areas": sjr_match.get("areas") or [],
        "overton_policy_citations": sjr_match.get("overton"),
        "history": sjr_match.get("history") or {},
        "venue_type": sjr_match.get("type") or oa_source.get("type") or "journal",
        "verification_link": scimago_link,
        "details": (
            f"Official Quartile: {best_quartile} • SJR: {sjr_score if sjr_score is not None else 'N/A'} • H-Index: {h_index if h_index is not None else 'N/A'}"
            + (f" • Policy Citations (Overton): {sjr_match['overton']:,}" if sjr_match.get("overton") else "")
        ),
    }

    # Venue Quality Score (0-60 scale, or normalized 0-100 for standalone journal evaluation)
    core_rank = core_match.get("rank") if core_match.get("found") else None
    venue_points = _compute_venue_points(
        quartile=best_quartile,
        core_rank=core_rank,
        scopus_indexed=scopus_indexed,
        scopus_discontinued=bool(sjr_found and not sjr_active),
        percentile=scopus_percentile,
        is_core_wos=is_core_wos,
        listed_badges=listed_badges,
        is_preprint=is_preprint,
        is_suspected_hijacked=is_suspected_hijacked,
    )
    venue_score_100 = round(venue_points * (100.0 / 60.0))

    label, badge, rec = _classify_score(
        venue_score_100,
        is_retracted=False,
        is_suspected_hijacked=is_suspected_hijacked,
        is_preprint=is_preprint,
        discontinued=bool(sjr_found and not sjr_active),
    )

    comparative_analysis = _build_comparative_summary(
        display_name=display_name,
        host_org=host_org,
        issn_str=issn_str,
        scopus_report=scopus_report,
        wos_report=wos_report,
        scimago_report=scimago_report,
        core_match=core_match,
        recommendation=rec,
    )

    return {
        "journal_name": display_name,
        "issn": issn_str,
        "publisher": host_org,
        "country": country,
        "region": region,
        "homepage": homepage,
        "is_preprint": is_preprint,
        "is_suspected_hijacked": is_suspected_hijacked,
        "core_conference": core_match if core_match.get("found") else None,
        "scopus": scopus_report,
        "web_of_science": wos_report,
        "scimago": scimago_report,
        "venue_points_60": venue_points,
        "credibility_score": label,
        "credibility_badge": badge,
        "credibility_points": venue_score_100,
        "comparative_analysis": comparative_analysis,
        "recommendation": rec,
    }


def _compute_venue_points(
    quartile: str,
    core_rank: Optional[str],
    scopus_indexed: bool,
    scopus_discontinued: bool,
    percentile: Optional[float],
    is_core_wos: bool,
    listed_badges: list[dict],
    is_preprint: bool,
    is_suspected_hijacked: bool,
) -> int:
    if is_suspected_hijacked:
        return 0
    if is_preprint:
        return 0

    pts = 0
    # 1. Quartile / CORE Rank (max 30)
    if quartile == "Q1" or core_rank == "A*":
        pts += 30
    elif quartile == "Q2" or core_rank == "A":
        pts += 22
    elif quartile == "Q3" or core_rank == "B":
        pts += 14
    elif quartile == "Q4" or core_rank == "C":
        pts += 7
    elif percentile is not None:
        if percentile >= 90:
            pts += 26
        elif percentile >= 75:
            pts += 20
        elif percentile >= 50:
            pts += 14
        else:
            pts += 8

    # 2. Scopus Active Coverage (max 15)
    if scopus_indexed:
        pts += 15
    elif scopus_discontinued:
        pts += 3  # formerly indexed but penalized

    # 3. Selective Registries / CWTS Core (max 15)
    if is_core_wos:
        pts += 8
    elite_count = sum(1 for b in listed_badges if b["tier"] in ("elite", "strong"))
    standard_count = sum(1 for b in listed_badges if b["tier"] in ("oa", "index", "standard"))
    if core_rank in ("A*", "A"):
        elite_count += 1
    reg_pts = min(7, elite_count * 4 + standard_count * 2)
    pts += reg_pts

    return min(60, pts)


def _compute_paper_impact_points(paper: dict, venue_points_60: int) -> dict:
    """Computes paper-level impact score (0-40) transparently from FWCI, percentiles, velocity, refs & OA."""
    cited = paper.get("cited_by_count") or 0
    fwci = paper.get("fwci")
    cit_pct = paper.get("citation_percentile")
    refs = paper.get("referenced_works_count") or 0
    is_oa = bool(paper.get("is_oa"))

    try:
        pub_year = int(paper.get("year") or 0)
    except ValueError:
        pub_year = 0
    curr_year = datetime.now().year
    age = max(1, (curr_year - pub_year) + 1) if pub_year else 3
    citations_per_year = round(cited / age, 2)

    # 1. Field-weighted / citation velocity (max 20)
    if fwci is not None:
        if fwci >= 5.0:
            fwci_pts = 20
        elif fwci >= 2.0:
            fwci_pts = 16
        elif fwci >= 1.0:
            fwci_pts = 12
        elif fwci >= 0.5:
            fwci_pts = 7
        elif fwci > 0:
            fwci_pts = 3
        else:
            fwci_pts = 0
    else:
        if citations_per_year >= 25:
            fwci_pts = 20
        elif citations_per_year >= 10:
            fwci_pts = 15
        elif citations_per_year >= 3:
            fwci_pts = 10
        elif citations_per_year >= 1:
            fwci_pts = 5
        else:
            fwci_pts = 0

    # Fair grace for brand-new papers published in current/previous year in reputable venues
    if pub_year >= curr_year - 1 and cited < 3 and venue_points_60 >= 30:
        fwci_pts = max(fwci_pts, 8)

    # 2. Citation percentile / citation reach (max 15)
    if paper.get("is_in_top_1_percent") or (cit_pct is not None and cit_pct >= 99):
        pct_pts = 15
    elif paper.get("is_in_top_10_percent") or (cit_pct is not None and cit_pct >= 90):
        pct_pts = 12
    elif cit_pct is not None and cit_pct >= 75:
        pct_pts = 8
    elif cit_pct is not None and cit_pct >= 50:
        pct_pts = 5
    elif cited >= 100:
        pct_pts = 13
    elif cited >= 25:
        pct_pts = 9
    elif cited >= 5:
        pct_pts = 5
    elif cited >= 1:
        pct_pts = 2
    else:
        pct_pts = 0

    # 3. Scholarly structure & access (max 5)
    hygiene_pts = 0
    if refs >= 15:
        hygiene_pts += 3
    elif refs >= 5:
        hygiene_pts += 1
    if is_oa:
        hygiene_pts += 2

    total = min(40, fwci_pts + pct_pts + hygiene_pts)
    return {
        "paper_points_40": total,
        "fwci_points": fwci_pts,
        "percentile_points": pct_pts,
        "hygiene_points": hygiene_pts,
        "citations_per_year": citations_per_year,
    }


def _classify_score(
    score: Optional[int],
    is_retracted: bool,
    is_suspected_hijacked: bool,
    is_preprint: bool,
    discontinued: bool,
):
    if is_retracted:
        return (
            "RETRACTED PAPER",
            "danger",
            "Warning: This article has been retracted. Do not rely on its findings for literature review.",
        )
    if is_suspected_hijacked:
        return (
            "Suspected Hijacked Venue",
            "danger",
            "Warning: OpenAlex flags this venue as potentially hijacked/predatory. Verify publisher authenticity directly.",
        )
    if score is None:
        if is_preprint:
            return (
                "Preprint • Unscored",
                "neutral",
                "Hosted on a preprint repository without SCImago quartile or citation metadata yet. Review the paper directly.",
            )
        return (
            "Unscored • Missing Metadata",
            "neutral",
            "No active SCImago quartile or citation metrics were available for this record. Verify the venue and paper details directly.",
        )
    if is_preprint:
        return (
            "Preprint (Not Peer-Reviewed)",
            "neutral",
            "Hosted on a preprint repository; not yet indexed as a peer-reviewed Scopus/WoS journal publication.",
        )
    if discontinued:
        return (
            "Caution: Discontinued from Scopus",
            "warning",
            "This journal had prior SCImago/Scopus records but is absent from the latest 2025 edition. Verify active indexing carefully.",
        )
    if score >= 80:
        return (
            "Tier 1 • High Quality",
            "success",
            "Strongly recommended. Published in a top-quartile / high-ranking Scopus-indexed venue with strong scholarly indicators.",
        )
    if score >= 55:
        return (
            "Tier 2 • Strong / Solid",
            "primary",
            "Recommended for literature review. Verified Scopus/SCImago indexing and solid citation standing.",
        )
    if score >= 30:
        return (
            "Tier 3 • Moderate / Emerging",
            "warning",
            "Moderate credibility. Indexed in select rankings or newer venue; review methodology and citations carefully.",
        )
    return (
        "Unranked / Verify Venue",
        "neutral",
        "Venue lacks active Scopus/SCImago quartile verification. Confirm editorial and peer-review rigor manually.",
    )


def _build_comparative_summary(
    display_name: str,
    host_org: str,
    issn_str: str,
    scopus_report: dict,
    wos_report: dict,
    scimago_report: dict,
    core_match: dict,
    recommendation: str,
) -> str:
    pct_short = format_percentile(scopus_report.get("percentile"), short=True)
    rank_text = (
        f"Global SJR Rank #{scopus_report['rank']:,} of {scopus_report['total_ranked']:,}"
        + (f" ({pct_short})" if pct_short else "")
        if scopus_report.get("rank")
        else "Unranked in SCImago"
    )
    core_text = f" CORE 2026 Rank: **{core_match['rank']}** ({core_match.get('acronym') or 'Conf'})." if core_match.get("found") else ""
    return (
        f"**Venue Overview:** '{display_name}' (Publisher: {host_org}, ISSN: {issn_str}).\n\n"
        f"1. **Scopus Index Status:** {scopus_report['status']}. {rank_text}. "
        f"2-Yr Citations/Doc: {scopus_report.get('citations_doc_2years') or 'N/A'}.\n"
        f"2. **SCImago (SJR) Quartile:** **{scimago_report['best_quartile']}** | SJR Score: {scimago_report.get('sjr') or 'N/A'} | H-Index: {scimago_report.get('h_index') or 'N/A'}.{core_text}\n"
        f"3. **International Lists & WoS/CWTS:** {wos_report['status']}.\n\n"
        f"**Synthesis:** {recommendation}"
    )


def evaluate_paper_quality(paper: dict, oa_source_override: Optional[dict] = None) -> dict:
    """
    Fast, authoritative paper + venue evaluation used for both Search Results and Single-Paper Review.
    Avoids redundant external lookups when oa_source_override is supplied.
    """
    oa_source = oa_source_override or paper.get("source_data") or {}
    eval_res = evaluate_journal(
        journal_name=paper.get("journal", ""),
        issn=paper.get("issn_list") or paper.get("issn"),
        oa_source_hint=oa_source,
        use_external_source_lookup=False,
    )
    if "error" in eval_res:
        eval_res = {
            "journal_name": paper.get("journal") or "Unknown Venue",
            "issn": paper.get("issn") or "Not available",
            "publisher": "Unknown",
            "is_preprint": paper.get("work_type") == "preprint",
            "is_suspected_hijacked": False,
            "core_conference": None,
            "scopus": {"status": "Not Found", "is_indexed": False, "discontinued": False},
            "web_of_science": {"status": "Unlisted", "is_indexed": False, "listed_in": []},
            "scimago": {"status": "Unranked", "best_quartile": "Unranked", "categories": [], "areas": [], "history": {}},
            "venue_points_60": 0,
        }

    venue_pts = eval_res.get("venue_points_60", 0)
    impact = _compute_paper_impact_points(paper, venue_pts)
    total_score: Optional[int] = venue_pts + impact["paper_points_40"]

    is_retracted = bool(paper.get("is_retracted"))
    is_hijacked = bool(eval_res.get("is_suspected_hijacked"))
    is_preprint = bool(eval_res.get("is_preprint")) or paper.get("work_type") == "preprint"
    discontinued = bool(eval_res.get("scopus", {}).get("discontinued"))

    if is_retracted:
        total_score = 0
    elif is_hijacked:
        total_score = min(total_score, 15)
    elif venue_pts == 0 and impact["paper_points_40"] == 0:
        # Reserve 0 strictly for retracted papers; show Unscored when venue & impact signals are absent.
        total_score = None
    elif discontinued:
        total_score = max(1, total_score - 15)

    label, badge, rec = _classify_score(
        total_score,
        is_retracted=is_retracted,
        is_suspected_hijacked=is_hijacked,
        is_preprint=is_preprint,
        discontinued=discontinued,
    )

    eval_res["paper_impact"] = impact
    eval_res["quality_score"] = total_score
    eval_res["credibility_score"] = label
    eval_res["credibility_badge"] = badge
    eval_res["credibility_points"] = total_score
    eval_res["recommendation"] = rec
    return eval_res
