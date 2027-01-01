import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Optional

from .config import BASE_DIR

RANKINGS_DB_PATH = BASE_DIR / "data" / "rankings.db"
_OVERVIEW_CACHE: dict = {"key": None, "value": None}
_TOP_VENUES_CACHE: dict = {"key": None, "value": None}


def _rankings_cache_key() -> tuple:
    try:
        mtime = RANKINGS_DB_PATH.stat().st_mtime if RANKINGS_DB_PATH.exists() else None
    except OSError:
        mtime = None
    return (str(RANKINGS_DB_PATH), mtime)

SPECIAL_CHAR_FOLD = str.maketrans({
    "ß": "ss", "ẞ": "SS",
    "æ": "ae", "Æ": "AE",
    "œ": "oe", "Œ": "OE",
    "ø": "o", "Ø": "O",
    "đ": "d", "Đ": "D",
    "ð": "d", "Ð": "D",
    "þ": "th", "Þ": "TH",
    "ł": "l", "Ł": "L",
    "ħ": "h", "Ħ": "H",
    "ı": "i",
    "ŋ": "n", "Ŋ": "N",
})

ABBREVIATION_EXPANSIONS = {
    "int": "international",
    "intl": "international",
    "conf": "conference",
    "proc": "proceedings",
    "symp": "symposium",
    "j": "journal",
    "jour": "journal",
    "trans": "transactions",
    "annu": "annual",
    "comput": "computer",
    "commun": "communications",
    "comm": "communications",
    "rev": "review",
    "syst": "systems",
    "sci": "science",
    "tech": "technology",
    "technol": "technology",
    "eng": "engineering",
    "med": "medicine",
    "biomed": "biomedical",
    "res": "research",
    "appl": "applied",
    "lett": "letters",
    "bull": "bulletin",
    "arch": "archives",
    "ann": "annals",
    "soc": "society",
    "assoc": "association",
    "natl": "national",
    "acad": "academy",
    "univ": "university",
    "elec": "electrical",
    "electron": "electronics",
    "mach": "machine",
    "intell": "intelligence",
    "artif": "artificial",
    "inf": "information",
    "manag": "management",
    "environ": "environmental",
}

CORE_RANK_ORDER = {"A*": 1, "A": 2, "B": 3, "C": 4}
QUARTILE_ORDER = {"Q1": 1, "Q2": 2, "Q3": 3, "Q4": 4}


def fold_diacritics(text: str) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(text))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.translate(SPECIAL_CHAR_FOLD)


def normalize_title(title: str) -> str:
    if not title:
        return ""
    text = fold_diacritics(title).lower()
    text = text.replace("&", " and ")
    # Collapse possessive or punctuation into spaces while keeping alphanumeric tokens
    text = re.sub(r"['’`]+", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def expand_abbreviations(title_norm: str) -> str:
    if not title_norm:
        return ""
    tokens = title_norm.split()
    expanded = [ABBREVIATION_EXPANSIONS.get(tok, tok) for tok in tokens]
    return " ".join(expanded)


def extract_issns(issn_input) -> list[str]:
    if not issn_input:
        return []
    if isinstance(issn_input, (list, tuple, set)):
        raw = " ".join(str(x) for x in issn_input if x)
    else:
        raw = str(issn_input)
    cleaned = re.sub(r"[^0-9Xx,\s;]", "", raw.replace("-", "")).upper()
    found = re.findall(r"\b[0-9]{7}[0-9X]\b", cleaned)
    # Preserve order while deduplicating
    seen = set()
    result = []
    for item in found:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def parse_categories(categories_str: str) -> list[dict]:
    """Parses SCImago 'Hematology (Q1); Oncology (Q1)' into structured category dicts."""
    if not categories_str:
        return []
    parsed = []
    for part in str(categories_str).split(";"):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(.*?)\s*\((Q[1-4])\)\s*$", part)
        if m:
            parsed.append({"name": m.group(1).strip(), "quartile": m.group(2)})
        else:
            parsed.append({"name": part, "quartile": None})
    return parsed


def _get_conn() -> Optional[sqlite3.Connection]:
    if not RANKINGS_DB_PATH.exists():
        return None
    conn = sqlite3.connect(RANKINGS_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _format_sjr_row(row: sqlite3.Row, match_method: str, match_confidence: str) -> dict:
    d = dict(row)
    history = {}
    if d.get("history_json"):
        try:
            history = json.loads(d["history_json"])
        except Exception:
            history = {}

    quartile = d.get("sjr_best_quartile") or "Unranked"
    if quartile == "-":
        quartile = "Unranked"

    rank = d.get("rank")
    total_ranked = d.get("year_total_ranked") or 32193
    percentile = d.get("percentile")
    if percentile is None and rank and total_ranked:
        percentile = round(100.0 * (1.0 - (rank - 1) / total_ranked), 2)

    three_yr_density = None
    if d.get("citable_docs_3years") and d["citable_docs_3years"] > 0 and d.get("total_citations_3years") is not None:
        three_yr_density = round(d["total_citations_3years"] / d["citable_docs_3years"], 2)

    latest_year = d.get("latest_year")
    is_active = bool(d.get("is_active_latest"))

    return {
        "found": True,
        "match_method": match_method,
        "match_confidence": match_confidence,
        "source_id": str(d["sourceid"]),
        "title": d["title"],
        "type": d.get("type") or "journal",
        "issn": d.get("issn_raw") or "",
        "publisher": d.get("publisher") or "",
        "country": d.get("country") or "",
        "region": d.get("region") or "",
        "open_access": bool(d.get("open_access")),
        "open_access_diamond": bool(d.get("open_access_diamond")),
        "latest_year": latest_year,
        "is_active_in_scopus": is_active,
        "rank": int(rank) if rank is not None else None,
        "year_total_ranked": int(total_ranked) if total_ranked else None,
        "percentile": percentile,
        "sjr": round(float(d["sjr"]), 3) if d.get("sjr") is not None else None,
        "best_quartile": quartile,
        "h_index": int(d["h_index"]) if d.get("h_index") is not None else None,
        "citations_doc_2years": round(float(d["citations_doc_2years"]), 2) if d.get("citations_doc_2years") is not None else None,
        "three_year_citation_density": three_yr_density,
        "total_docs_year": int(d["total_docs_year"]) if d.get("total_docs_year") is not None else None,
        "total_docs_3years": int(d["total_docs_3years"]) if d.get("total_docs_3years") is not None else None,
        "total_citations_3years": int(d["total_citations_3years"]) if d.get("total_citations_3years") is not None else None,
        "citable_docs_3years": int(d["citable_docs_3years"]) if d.get("citable_docs_3years") is not None else None,
        "ref_doc": round(float(d["ref_doc"]), 2) if d.get("ref_doc") is not None else None,
        "overton": int(d["overton"]) if d.get("overton") is not None else None,
        "coverage": d.get("coverage") or "",
        "categories": parse_categories(d.get("categories") or ""),
        "categories_raw": d.get("categories") or "",
        "areas": [a.strip() for a in (d.get("areas") or "").split(";") if a.strip()],
        "history": history,
    }


def _pick_best_row(rows: list[sqlite3.Row]) -> Optional[sqlite3.Row]:
    if not rows:
        return None
    if len(rows) == 1:
        return rows[0]
    # Prefer active 2025 entries with higher rank/SJR; if conflicting quartiles for same title without ISSN, return None for safety
    active_rows = [r for r in rows if r["is_active_latest"]]
    candidates = active_rows if active_rows else rows
    if len(candidates) == 1:
        return candidates[0]
    # Check if they share the exact same quartile or one is clearly dominant journal vs book series
    journals = [r for r in candidates if r["type"] == "journal"]
    if len(journals) == 1:
        return journals[0]
    quartiles = {r["sjr_best_quartile"] for r in candidates if r["sjr_best_quartile"] not in (None, "-")}
    if len(quartiles) <= 1:
        return sorted(candidates, key=lambda r: (-(r["latest_year"] or 0), -(r["sjr"] or 0.0)))[0]
    return None


def lookup_sjr_venue(journal_name: str = None, issns=None, source_id: str = None) -> dict:
    """
    Looks up a venue in the authoritative SCImago/Scopus database using:
    1. Exact Scopus Source ID (if given)
    2. Exact ISSN match (print, electronic, or linking ISSN)
    3. Exact normalized title match (preserving discriminating words)
    4. Title match with leading 'the ' stripped or abbreviation expansion (only when unambiguous)
    """
    conn = _get_conn()
    if conn is None:
        return {"found": False}

    try:
        cur = conn.cursor()

        if source_id and str(source_id).isdigit():
            row = cur.execute("SELECT * FROM sjr_sources WHERE sourceid = ?", (int(source_id),)).fetchone()
            if row:
                return _format_sjr_row(row, "source_id", "exact")

        issn_list = extract_issns(issns)
        if issn_list:
            placeholders = ",".join("?" for _ in issn_list)
            rows = cur.execute(
                f"""
                SELECT s.* FROM sjr_sources s
                JOIN sjr_issn i ON i.sourceid = s.sourceid
                WHERE i.issn_norm IN ({placeholders})
                """,
                issn_list,
            ).fetchall()
            # Deduplicate by sourceid
            by_id = {r["sourceid"]: r for r in rows}
            if len(by_id) == 1:
                return _format_sjr_row(next(iter(by_id.values())), "issn", "exact")
            if len(by_id) > 1:
                # If title is provided, use title to disambiguate shared ISSNs
                norm = normalize_title(journal_name or "")
                if norm:
                    title_hits = [r for r in by_id.values() if r["title_norm"] == norm]
                    if len(title_hits) == 1:
                        return _format_sjr_row(title_hits[0], "issn+title", "exact")
                best = _pick_best_row(list(by_id.values()))
                if best:
                    return _format_sjr_row(best, "issn", "high")

        norm = normalize_title(journal_name or "")
        if not norm:
            return {"found": False}

        # 3. Exact normalized title match
        rows = cur.execute("SELECT * FROM sjr_sources WHERE title_norm = ?", (norm,)).fetchall()
        best = _pick_best_row(rows)
        if best:
            return _format_sjr_row(best, "title_exact", "exact")

        # 4. Try stripping leading 'the ' or matching without subtitle after ':'
        variants = []
        if norm.startswith("the "):
            variants.append(norm[4:])
        else:
            variants.append(f"the {norm}")
        expanded = expand_abbreviations(norm)
        if expanded != norm:
            variants.append(expanded)
            if expanded.startswith("the "):
                variants.append(expanded[4:])

        for variant in variants:
            v_rows = cur.execute("SELECT * FROM sjr_sources WHERE title_norm = ?", (variant,)).fetchall()
            best = _pick_best_row(v_rows)
            if best:
                return _format_sjr_row(best, "title_normalized", "high")

        # Subtitle-free check only if original title contained ':' or ' - '
        if journal_name and (":" in journal_name or " - " in journal_name):
            head = re.split(r"[:]|(?:\s-\s)", journal_name, maxsplit=1)[0]
            head_norm = normalize_title(head)
            if len(head_norm) >= 6:
                h_rows = cur.execute("SELECT * FROM sjr_sources WHERE title_norm = ?", (head_norm,)).fetchall()
                if len(h_rows) == 1:
                    return _format_sjr_row(h_rows[0], "title_prefix", "medium")

        # 5. Conference proceedings prefix handling (e.g. "Proceedings - ICASSP, IEEE Int Conf...")
        if len(norm) >= 18:
            proc_rows = cur.execute(
                """
                SELECT * FROM sjr_sources
                WHERE type = 'conference and proceedings'
                  AND (title_norm = 'proceedings ' || ?
                       OR title_norm = 'proceedings of the ' || ?
                       OR title_norm LIKE 'proceedings % ' || ?)
                """,
                (norm, norm, norm),
            ).fetchall()
            best = _pick_best_row(proc_rows)
            if best:
                return _format_sjr_row(best, "proceedings_title", "high")

        return {"found": False}
    finally:
        conn.close()


def lookup_core_conference(venue_name: str) -> dict:
    """Matches conference venues against CORE 2026 rankings (A*, A, B, C)."""
    if not venue_name:
        return {"found": False}
    conn = _get_conn()
    if conn is None:
        return {"found": False}

    try:
        cur = conn.cursor()
        norm = normalize_title(venue_name)
        if not norm:
            return {"found": False}

        # 1. Exact normalized title match
        rows = cur.execute("SELECT * FROM core_conferences WHERE title_norm = ?", (norm,)).fetchall()
        if len(rows) == 1:
            r = dict(rows[0])
            r["found"] = True
            r["match_method"] = "title_exact"
            return r

        # Strip common proceedings prefixes like "proceedings of the", "2023 ieee/cvf", etc.
        cleaned = re.sub(
            r"^(?:proceedings of (?:the )?|proc\.? of (?:the )?|\d{4}\s+)",
            "",
            norm,
        ).strip()
        # Strip trailing year or parenthetical acronym
        cleaned_no_year = re.sub(r"\b(?:19|20)\d{2}\b", "", cleaned).strip()
        cleaned_no_year = re.sub(r"\s+", " ", cleaned_no_year)

        for cand in {cleaned, cleaned_no_year}:
            if cand and cand != norm:
                c_rows = cur.execute("SELECT * FROM core_conferences WHERE title_norm = ?", (cand,)).fetchall()
                if len(c_rows) == 1:
                    r = dict(c_rows[0])
                    r["found"] = True
                    r["match_method"] = "title_cleaned"
                    return r

        # 2. Well-known conference name aliases in OpenAlex / Crossref
        # Check acronym tokens inside parentheses or standalone uppercase tokens in original venue_name
        paren_acronyms = re.findall(r"\(([A-Za-z0-9*/-]{2,15})\)", venue_name)
        upper_tokens = re.findall(r"\b([A-Z]{3,10})\b", venue_name)
        acronym_candidates = [a.lower() for a in paren_acronyms + upper_tokens]

        # Also handle OpenAlex canonical lowercase conference names
        known_aliases = {
            "neural information processing systems": "neurips",
            "advances in neural information processing systems": "neurips",
            "international conference on learning representations": "iclr",
            "international conference on machine learning": "icml",
            "ieee cvf conference on computer vision and pattern recognition": "cvpr",
            "computer vision and pattern recognition": "cvpr",
            "ieee international conference on computer vision": "iccv",
            "european conference on computer vision": "eccv",
            "meeting of the association for computational linguistics": "acl",
            "conference on empirical methods in natural language processing": "emnlp",
            "aaai conference on artificial intelligence": "aaai",
            "international joint conference on artificial intelligence": "ijcai",
            "acm sigkdd international conference on knowledge discovery and data mining": "kdd",
            "conference on human factors in computing systems": "chi",
        }
        if cleaned_no_year in known_aliases:
            acronym_candidates.insert(0, known_aliases[cleaned_no_year])

        for acr in acronym_candidates:
            if not acr or acr in {"ieee", "acm", "conf", "proc", "int", "intl", "symp", "workshop"}:
                continue
            a_rows = cur.execute("SELECT * FROM core_conferences WHERE acronym_norm = ?", (acr,)).fetchall()
            if len(a_rows) == 1:
                r = dict(a_rows[0])
                r["found"] = True
                r["match_method"] = "acronym"
                return r

        return {"found": False}
    finally:
        conn.close()


def search_venues(
    query: str = "",
    quartile: str = "",
    area: str = "",
    venue_type: str = "",
    open_access_only: bool = False,
    active_only: bool = True,
    sort_by: str = "rank",
    limit: int = 50,
    offset: int = 0,
) -> dict:
    """Searches the SCImago/Scopus venue database with rich filters and pagination."""
    is_default_home_query = (
        not query
        and not quartile
        and not area
        and not venue_type
        and not open_access_only
        and active_only
        and sort_by == "rank"
        and offset == 0
        and limit <= 20
    )
    cache_key = (_rankings_cache_key(), limit) if is_default_home_query else None
    if cache_key and _TOP_VENUES_CACHE["key"] == cache_key and _TOP_VENUES_CACHE["value"] is not None:
        return _TOP_VENUES_CACHE["value"]

    conn = _get_conn()
    if conn is None:
        return {"venues": [], "total": 0, "areas": []}

    try:
        cur = conn.cursor()
        where_clauses = []
        params = []

        query_clean = (query or "").strip()
        is_issn_query = False
        fts_tokens = []
        if query_clean:
            issns = extract_issns(query_clean)
            if issns and re.fullmatch(r"[\dXx\-\s,;]+", query_clean):
                is_issn_query = True
                placeholders = ",".join("?" for _ in issns)
                where_clauses.append(
                    f"s.sourceid IN (SELECT sourceid FROM sjr_issn WHERE issn_norm IN ({placeholders}))"
                )
                params.extend(issns)
            else:
                fts_tokens = [t for t in re.findall(r"[a-zA-Z0-9]+", fold_diacritics(query_clean)) if len(t) >= 2]
                if fts_tokens:
                    fts_expr = " AND ".join(f'"{t}"*' for t in fts_tokens[:6])
                    where_clauses.append("s.sourceid IN (SELECT rowid FROM sjr_fts WHERE sjr_fts MATCH ?)")
                    params.append(fts_expr)
                else:
                    where_clauses.append("s.title LIKE ?")
                    params.append(f"%{query_clean}%")

        if quartile and quartile in ("Q1", "Q2", "Q3", "Q4"):
            where_clauses.append("s.sjr_best_quartile = ?")
            params.append(quartile)
        elif quartile == "ranked":
            where_clauses.append("s.sjr_best_quartile IN ('Q1','Q2','Q3','Q4')")

        if area:
            where_clauses.append("s.areas LIKE ?")
            params.append(f"%{area}%")

        if venue_type:
            where_clauses.append("s.type = ?")
            params.append(venue_type)

        if open_access_only:
            where_clauses.append("s.open_access = 1")

        if active_only:
            where_clauses.append("s.is_active_latest = 1")

        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        sort_map = {
            "rank": "CASE WHEN s.rank IS NULL THEN 9999999 ELSE s.rank END ASC",
            "sjr": "COALESCE(s.sjr, -1) DESC",
            "h_index": "COALESCE(s.h_index, -1) DESC",
            "citations_2yr": "COALESCE(s.citations_doc_2years, -1) DESC",
            "overton": "COALESCE(s.overton, -1) DESC",
        }
        order_sql = sort_map.get(sort_by, sort_map["rank"])

        rel_terms = []
        rel_params = []
        if query_clean and not is_issn_query:
            q_norm = normalize_title(query_clean)
            if q_norm:
                rel_terms.append(
                    "(CASE WHEN s.title_norm = ? OR s.title_norm = ? THEN 100 "
                    "WHEN s.title_norm LIKE ? OR s.title_norm LIKE ? THEN 30 "
                    "WHEN (' ' || s.title_norm || ' ') LIKE ? THEN 20 ELSE 0 END)"
                )
                rel_params.extend([q_norm, f"the {q_norm}", f"{q_norm} %", f"the {q_norm} %", f"% {q_norm} %"])
            for tok in [t.lower() for t in fts_tokens[:6]]:
                rel_terms.append(
                    "(CASE WHEN (' ' || s.title_norm || ' ') LIKE ? THEN 10 "
                    "WHEN (' ' || s.title_norm || ' ') LIKE ? THEN 5 ELSE 0 END)"
                )
                rel_params.extend([f"% {tok} %", f"% {tok}%"])

        effective_order_sql = (
            f"({' + '.join(rel_terms)}) DESC, {order_sql}"
            if rel_terms
            else order_sql
        )

        total = cur.execute(f"SELECT COUNT(*) FROM sjr_sources s {where_sql}", params).fetchone()[0]
        rows = cur.execute(
            f"SELECT s.* FROM sjr_sources s {where_sql} ORDER BY {effective_order_sql} LIMIT ? OFFSET ?",
            [*params, *rel_params, limit, offset],
        ).fetchall()

        venues = [_format_sjr_row(r, "browse", "exact") for r in rows]

        meta_rows = cur.execute("SELECT key, value FROM meta").fetchall()
        meta = {r["key"]: r["value"] for r in meta_rows}

        result = {
            "venues": venues,
            "total": total,
            "limit": limit,
            "offset": offset,
            "meta": meta,
        }
        if cache_key:
            _TOP_VENUES_CACHE["key"] = cache_key
            _TOP_VENUES_CACHE["value"] = result
        return result
    finally:
        conn.close()


def get_rankings_overview() -> dict:
    key = _rankings_cache_key()
    if _OVERVIEW_CACHE["key"] == key and _OVERVIEW_CACHE["value"] is not None:
        return _OVERVIEW_CACHE["value"]

    conn = _get_conn()
    if conn is None:
        return {"available": False}
    try:
        cur = conn.cursor()
        meta = {r["key"]: r["value"] for r in cur.execute("SELECT key, value FROM meta").fetchall()}
        quartiles = {
            r["sjr_best_quartile"]: r["c"]
            for r in cur.execute(
                "SELECT sjr_best_quartile, COUNT(*) c FROM sjr_sources WHERE is_active_latest = 1 GROUP BY sjr_best_quartile"
            ).fetchall()
        }
        result = {"available": True, "meta": meta, "active_quartiles": quartiles}
        _OVERVIEW_CACHE["key"] = key
        _OVERVIEW_CACHE["value"] = result
        return result
    finally:
        conn.close()
