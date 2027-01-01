import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from typing import Optional

import requests

from .config import load_config

HEADERS = {
    "User-Agent": "ReFlow-Academic-Tool/2.0 (mailto:academic-review@reflow.local; research paper discovery & quality evaluation)"
}

# Lightweight in-memory TTL cache to protect external rate limits / OpenAlex daily credit
_CACHE: dict[str, tuple[float, object]] = {}
_CACHE_TTL_SECONDS = 900  # 15 minutes


def _cache_get(key: str):
    entry = _CACHE.get(key)
    if not entry:
        return None
    ts, val = entry
    if time.time() - ts > _CACHE_TTL_SECONDS:
        _CACHE.pop(key, None)
        return None
    return val


def _cache_set(key: str, val):
    if len(_CACHE) > 500:
        # Evict oldest quarter
        oldest = sorted(_CACHE.items(), key=lambda kv: kv[1][0])[:125]
        for k, _ in oldest:
            _CACHE.pop(k, None)
    _CACHE[key] = (time.time(), val)


def _openalex_params(extra: Optional[dict] = None) -> dict:
    params = dict(extra or {})
    cfg = load_config()
    oa_key = (cfg.get("openalex_api_key") or "").strip()
    if oa_key:
        params["api_key"] = oa_key
    else:
        params.setdefault("mailto", "academic-review@reflow.local")
    return params


_QUERY_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in",
    "into", "is", "of", "on", "or", "that", "the", "this", "to", "using",
    "via", "with",
})


def extract_query_tokens(query: str) -> list[str]:
    """Extract normalized, deduplicated meaningful tokens from a search query."""
    q_clean = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q_clean:
        return []
    tokens = re.findall(r"[a-z0-9]+", q_clean)
    meaningful = [t for t in tokens if len(t) >= 2 and t not in _QUERY_STOPWORDS]
    if not meaningful:
        meaningful = [t for t in tokens if len(t) >= 2] or tokens
    return list(dict.fromkeys(meaningful))


def _token_match_weight(token: str, text_lower: str) -> float:
    """Score exact, prefix, or simple stemmed token presence inside lowercase text."""
    if not token or not text_lower:
        return 0.0
    esc = re.escape(token)
    if re.search(rf"\b{esc}\b", text_lower):
        return 1.0
    if re.search(rf"\b{esc}", text_lower):
        return 0.9
    if len(token) >= 6:
        stem = token
        for suffix in ("ies", "ing", "ed", "es", "s"):
            if token.endswith(suffix) and len(token) - len(suffix) >= 4:
                stem = token[:-len(suffix)]
                break
        if stem != token and re.search(rf"\b{re.escape(stem)}", text_lower):
            return 0.75
    return 0.0


def compute_query_relevance(query: str, paper: dict) -> float:
    """Compute a lexical query-relevance score prioritizing title and full-token coverage."""
    q_clean = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q_clean or not isinstance(paper, dict):
        return 0.0

    doi_l = (paper.get("doi") or "").strip().lower()
    if doi_l and q_clean in doi_l and ("10." in q_clean or "/" in q_clean):
        return 100.0

    title_l = re.sub(r"\s+", " ", (paper.get("title") or "").strip().lower())
    abstract_l = re.sub(r"\s+", " ", (paper.get("abstract") or paper.get("summary") or "").strip().lower())
    topic_l = (paper.get("topic") or paper.get("field") or "").strip().lower()
    venue_l = (paper.get("journal") or "").strip().lower()
    author_l = (paper.get("author") or "").strip().lower()
    body_l = f"{topic_l} {abstract_l}".strip()
    meta_l = f"{venue_l} {author_l}".strip()

    tokens = extract_query_tokens(q_clean)
    if not tokens:
        if q_clean in title_l:
            return 35.0
        if q_clean in f"{title_l} {body_l} {meta_l}":
            return 15.0
        return 0.0

    title_hits = sum(_token_match_weight(t, title_l) for t in tokens)
    combined_hits = sum(
        max(
            _token_match_weight(t, title_l),
            _token_match_weight(t, body_l),
            0.5 * _token_match_weight(t, meta_l),
        )
        for t in tokens
    )

    n = float(len(tokens))
    title_ratio = min(1.0, title_hits / n)
    combined_ratio = min(1.0, combined_hits / n)

    score = 0.0
    if q_clean in title_l:
        score += 36.0
    elif len(tokens) >= 2 and q_clean in abstract_l:
        score += 18.0

    score += (title_ratio ** 1.35) * 34.0
    if title_ratio >= 0.95:
        score += 10.0

    score += (combined_ratio ** 1.35) * 20.0
    if combined_ratio >= 0.95:
        score += 6.0

    if len(tokens) >= 2:
        if combined_ratio == 0.0:
            score -= 35.0
        elif combined_ratio < 0.5:
            score -= 22.0

    return round(score, 4)


def matches_query_text(query: str, text: str) -> bool:
    """Match multi-word queries across tokens instead of requiring a contiguous substring."""
    q_clean = re.sub(r"\s+", " ", (query or "").strip().lower())
    if not q_clean:
        return True
    hay = (text or "").lower()
    if q_clean in hay:
        return True
    tokens = extract_query_tokens(q_clean)
    if not tokens:
        return False
    matched = sum(1 for t in tokens if _token_match_weight(t, hay) > 0.0)
    if len(tokens) <= 2:
        return matched == len(tokens)
    return matched >= max(2, (len(tokens) * 2 + 2) // 3)


def clean_doi(doi_str: str) -> str:
    if not doi_str:
        return ""
    doi_match = re.search(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", doi_str)
    if doi_match:
        return doi_match.group(0).rstrip(".,;")
    return doi_str.strip()


def reconstruct_abstract(inverted_index: dict) -> str:
    if not inverted_index:
        return ""
    words = []
    for word, positions in inverted_index.items():
        for pos in positions:
            words.append((pos, word))
    words.sort()
    return " ".join(w for _, w in words)


def _strip_jats(text: str) -> str:
    if not text:
        return ""
    return re.sub(r"<[^>]+>", "", text).strip()


def _format_openalex_work(work: dict) -> dict:
    title = (work.get("title") or work.get("display_name") or "").strip()
    authors = []
    for authorship in work.get("authorships", []):
        author_name = (authorship.get("author") or {}).get("display_name")
        if author_name:
            authors.append(author_name)
    author_str = ", ".join(authors[:5])
    if len(authors) > 5:
        author_str += " et al."

    pub_year = str(work.get("publication_year") or "")
    doi = clean_doi(work.get("doi") or "")
    abstract = reconstruct_abstract(work.get("abstract_inverted_index") or {})

    primary_loc = work.get("primary_location") or {}
    source = primary_loc.get("source") or {}
    if not source:
        best_oa = work.get("best_oa_location") or {}
        source = best_oa.get("source") or {}

    journal_name = source.get("display_name") or primary_loc.get("raw_source_name") or ""
    issn_l = source.get("issn_l") or ""
    issn_list = source.get("issn") or ([] if not issn_l else [issn_l])
    if issn_l and issn_l not in issn_list:
        issn_list = [issn_l] + list(issn_list)

    oa_info = work.get("open_access") or {}
    best_oa_loc = work.get("best_oa_location") or {}
    pdf_url = best_oa_loc.get("pdf_url") or primary_loc.get("pdf_url") or ""
    landing_url = primary_loc.get("landing_page_url") or best_oa_loc.get("landing_page_url") or oa_info.get("oa_url") or ""

    pct_info = work.get("citation_normalized_percentile") or {}
    yr_pct = work.get("cited_by_percentile_year") or {}
    primary_topic = work.get("primary_topic") or {}

    return {
        "provider": "openalex",
        "openalex_id": (work.get("id") or "").split("/")[-1],
        "title": title,
        "author": author_str or "Unknown Authors",
        "authors_list": authors,
        "journal": journal_name or "Unknown Venue",
        "year": pub_year,
        "publication_date": work.get("publication_date") or pub_year,
        "doi": doi,
        "issn": issn_l or (issn_list[0] if issn_list else ""),
        "issn_list": issn_list,
        "abstract": abstract,
        "work_type": work.get("type") or "article",
        "cited_by_count": work.get("cited_by_count") or 0,
        "fwci": round(float(work["fwci"]), 2) if work.get("fwci") is not None else None,
        "citation_percentile": round(float(pct_info["value"]) * 100, 1) if pct_info.get("value") is not None else None,
        "is_in_top_1_percent": bool(pct_info.get("is_in_top_1_percent")),
        "is_in_top_10_percent": bool(pct_info.get("is_in_top_10_percent")),
        "cited_by_percentile_year": yr_pct,
        "is_retracted": bool(work.get("is_retracted")),
        "referenced_works_count": work.get("referenced_works_count") or 0,
        "counts_by_year": work.get("counts_by_year") or [],
        "is_oa": bool(oa_info.get("is_oa")),
        "oa_status": oa_info.get("oa_status") or ("open" if oa_info.get("is_oa") else "closed"),
        "oa_url": oa_info.get("oa_url") or "",
        "pdf_url": pdf_url,
        "landing_url": landing_url,
        "topic": primary_topic.get("display_name") or "",
        "subfield": (primary_topic.get("subfield") or {}).get("display_name") or "",
        "field": (primary_topic.get("field") or {}).get("display_name") or "",
        "domain": (primary_topic.get("domain") or {}).get("display_name") or "",
        "source_data": source,
    }


def _format_crossref_work(item: dict, fallback_doi: str = "") -> dict:
    title = ""
    if item.get("title"):
        title = item["title"][0] if isinstance(item["title"], list) else item["title"]

    authors = []
    for a in item.get("author", []):
        given = a.get("given", "")
        family = a.get("family", "")
        if family:
            authors.append(f"{given} {family}".strip())
        elif a.get("name"):
            authors.append(a.get("name"))
    author_str = ", ".join(authors[:5])
    if len(authors) > 5:
        author_str += " et al."

    containers = item.get("container-title", [])
    journal = (containers[0] if isinstance(containers, list) else containers) if containers else ""

    year = ""
    issued = (item.get("issued") or {}).get("date-parts") or [[]]
    if issued and issued[0] and issued[0][0] is not None:
        year = str(issued[0][0])

    doi = item.get("DOI") or fallback_doi
    issn_list = item.get("ISSN") or []
    pdf_url = ""
    for link in item.get("link", []):
        if link.get("content-type") == "application/pdf" and link.get("URL"):
            pdf_url = link["URL"]
            break

    return {
        "provider": "crossref",
        "title": title.strip(),
        "author": author_str or "Unknown Authors",
        "authors_list": authors,
        "journal": journal or item.get("publisher") or "Unknown Venue",
        "year": year,
        "publication_date": year,
        "doi": doi,
        "issn": issn_list[0] if issn_list else "",
        "issn_list": issn_list,
        "publisher": item.get("publisher", ""),
        "abstract": _strip_jats(item.get("abstract", "")),
        "work_type": item.get("type") or "journal-article",
        "cited_by_count": item.get("is-referenced-by-count") or 0,
        "fwci": None,
        "citation_percentile": None,
        "is_in_top_1_percent": False,
        "is_in_top_10_percent": False,
        "is_retracted": False,
        "referenced_works_count": item.get("reference-count") or 0,
        "counts_by_year": [],
        "is_oa": bool(pdf_url),
        "oa_status": "unknown",
        "oa_url": item.get("URL") or "",
        "pdf_url": pdf_url,
        "landing_url": item.get("URL") or (f"https://doi.org/{doi}" if doi else ""),
        "topic": (item.get("subject") or [""])[0] if item.get("subject") else "",
        "subfield": "",
        "field": "",
        "domain": "",
        "source_data": {},
    }


def search_crossref(query_or_doi: str) -> dict:
    cleaned = clean_doi(query_or_doi)
    is_doi = cleaned.startswith("10.") and "/" in cleaned

    url = (
        f"https://api.crossref.org/works/{urllib.parse.quote(cleaned)}"
        if is_doi
        else f"https://api.crossref.org/works?query={urllib.parse.quote(query_or_doi)}&rows=1"
    )
    cached = _cache_get(f"cr:{url}")
    if cached is not None:
        return cached

    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            item = data.get("message", {})
            if not is_doi:
                items = item.get("items", [])
                if not items:
                    return {}
                item = items[0]
            res = _format_crossref_work(item, fallback_doi=cleaned if is_doi else "")
            _cache_set(f"cr:{url}", res)
            return res
    except Exception as e:
        print("Crossref lookup error:", e)
    return {}


_NOISY_TITLE_RE = re.compile(
    r"^\s*(correction(\s+to)?|corrigendum|erratum|author correction|publisher correction|retraction(\s+note|\s+of)?|withdrawn|fig\.?\s*\d+|table\s+\d+|cover\s+image|front\s+cover|back\s+cover|issue\s+information)\b",
    re.IGNORECASE,
)


def _is_noisy_title(title: str) -> bool:
    t = (title or "").strip()
    if len(t) < 6:
        return True
    return bool(_NOISY_TITLE_RE.match(t))


def search_crossref_works(
    query: str,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    sort_by: str = "relevance",
    page: int = 1,
    per_page: int = 20,
) -> dict:
    # Over-fetch so filtering corrections, noise pruning, and re-ranking yield focused hits
    is_multi_token = len(extract_query_tokens(query)) >= 2
    fetch_rows = (
        min(60, max(per_page + 20, 45))
        if (sort_by == "relevance" or is_multi_token)
        else min(50, max(per_page + 10, 25))
    )
    params = {
        "query.bibliographic": query,
        "rows": fetch_rows,
        "offset": max(0, (page - 1) * per_page),
    }
    filters = ["type:journal-article", "type:proceedings-article"]
    if year_from:
        filters.append(f"from-pub-date:{year_from}-01-01")
    if year_to:
        filters.append(f"until-pub-date:{year_to}-12-31")
    params["filter"] = ",".join(filters)

    if sort_by == "citations":
        params["sort"] = "is-referenced-by-count"
        params["order"] = "desc"
    elif sort_by == "newest":
        params["sort"] = "published"
        params["order"] = "desc"
    else:
        params["sort"] = "relevance"

    cache_key = f"cr_search:{urllib.parse.urlencode(sorted(params.items()))}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    error_msg = None
    try:
        resp = requests.get("https://api.crossref.org/works", params=params, headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            msg = resp.json().get("message", {})
            raw_items = [_format_crossref_work(it) for it in msg.get("items", [])]
            items = [it for it in raw_items if not _is_noisy_title(it.get("title", ""))]
            if sort_by == "relevance":
                items.sort(
                    key=lambda it: (
                        compute_query_relevance(query, it),
                        1 if (it.get("abstract") or "").strip() else 0,
                    ),
                    reverse=True,
                )
            elif is_multi_token and items:
                on_topic = [
                    it for it in items
                    if matches_query_text(
                        query,
                        f"{it.get('title', '')} {it.get('topic', '')} {it.get('abstract', '')}",
                    )
                ]
                if len(on_topic) >= min(len(items), 5):
                    on_topic_ids = {id(it) for it in on_topic}
                    items = on_topic + [it for it in items if id(it) not in on_topic_ids]
            items = items[:per_page]
            res = {
                "provider": "crossref",
                "total": msg.get("total-results", len(items)),
                "page": page,
                "per_page": per_page,
                "results": items,
            }
            _cache_set(cache_key, res)
            return res
        error_msg = f"Crossref HTTP {resp.status_code}"
        print(f"Crossref search HTTP {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        error_msg = f"Crossref error: {e}"
        print("Crossref search error:", e)
    return {"provider": "crossref", "error": error_msg, "total": 0, "page": page, "per_page": per_page, "results": []}


def search_arxiv_works(
    query: str,
    sort_by: str = "relevance",
    page: int = 1,
    per_page: int = 15,
) -> dict:
    start = max(0, (page - 1) * per_page)
    is_relevance = sort_by in ("relevance", "recommended", "quality")
    fetch_max = min(50, max(per_page + 20, 40)) if is_relevance else per_page
    params = {
        "search_query": f"all:{query}",
        "start": start,
        "max_results": fetch_max,
    }
    if sort_by == "newest":
        params["sortBy"] = "submittedDate"
        params["sortOrder"] = "descending"
    cache_key = f"arxiv:{urllib.parse.urlencode(sorted(params.items()))}:{sort_by}:{per_page}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        resp = requests.get("http://export.arxiv.org/api/query", params=params, headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            ns = {"atom": "http://www.w3.org/2005/Atom", "opensearch": "http://a9.com/-/spec/opensearch/1.1/"}
            root = ET.fromstring(resp.text)
            total_el = root.find("opensearch:totalResults", ns)
            total = int(total_el.text) if total_el is not None and total_el.text else 0
            results = []
            for entry in root.findall("atom:entry", ns):
                title = " ".join((entry.findtext("atom:title", "", ns) or "").split())
                summary = " ".join((entry.findtext("atom:summary", "", ns) or "").split())
                published = entry.findtext("atom:published", "", ns) or ""
                year = published[:4] if len(published) >= 4 else ""
                authors = [a.findtext("atom:name", "", ns) for a in entry.findall("atom:author", ns)]
                authors = [a for a in authors if a]
                author_str = ", ".join(authors[:5]) + (" et al." if len(authors) > 5 else "")
                entry_id = entry.findtext("atom:id", "", ns) or ""
                pdf_url = ""
                for link in entry.findall("atom:link", ns):
                    if link.attrib.get("title") == "pdf":
                        pdf_url = link.attrib.get("href", "")
                doi_el = entry.find("{http://arxiv.org/schemas/atom}doi")
                doi = doi_el.text.strip() if doi_el is not None and doi_el.text else ""
                results.append({
                    "provider": "arxiv",
                    "title": title,
                    "author": author_str or "Unknown Authors",
                    "authors_list": authors,
                    "journal": "arXiv (Preprint)",
                    "year": year,
                    "publication_date": published[:10],
                    "doi": doi,
                    "issn": "2331-8422",
                    "issn_list": ["2331-8422"],
                    "abstract": summary,
                    "work_type": "preprint",
                    "cited_by_count": 0,
                    "fwci": None,
                    "citation_percentile": None,
                    "is_in_top_1_percent": False,
                    "is_in_top_10_percent": False,
                    "is_retracted": False,
                    "referenced_works_count": 0,
                    "counts_by_year": [],
                    "is_oa": True,
                    "oa_status": "green",
                    "oa_url": entry_id,
                    "pdf_url": pdf_url or entry_id.replace("/abs/", "/pdf/"),
                    "landing_url": entry_id,
                    "topic": "Preprint",
                    "subfield": "",
                    "field": "",
                    "domain": "",
                    "source_data": {"display_name": "arXiv", "is_preprint_repository": True, "issn_l": "2331-8422"},
                })
            if is_relevance:
                results.sort(
                    key=lambda it: compute_query_relevance(query, it),
                    reverse=True,
                )
            results = results[:per_page]
            res = {"provider": "arxiv", "total": total, "page": page, "per_page": per_page, "results": results}
            _cache_set(cache_key, res)
            return res
    except Exception as e:
        print("arXiv search error:", e)
    return {"provider": "arxiv", "total": 0, "page": page, "per_page": per_page, "results": []}


def search_openalex_work(query_or_doi: str) -> dict:
    cleaned = clean_doi(query_or_doi)
    is_doi = cleaned.startswith("10.") and "/" in cleaned

    if is_doi:
        url = f"https://api.openalex.org/works/https://doi.org/{cleaned}"
        params = _openalex_params()
    else:
        url = "https://api.openalex.org/works"
        params = _openalex_params({"search": query_or_doi, "per-page": 1})

    cache_key = f"oa_work:{url}:{urllib.parse.urlencode(sorted(params.items()))}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            work = data if is_doi else (data.get("results", [{}])[0] if data.get("results") else {})
            if not work:
                return {}
            res = _format_openalex_work(work)
            _cache_set(cache_key, res)
            return res
    except Exception as e:
        print("OpenAlex work lookup error:", e)
    return {}


def search_openalex_works(
    query: str,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    open_access_only: bool = False,
    exclude_preprints: bool = False,
    core_only: bool = False,
    sort_by: str = "relevance",
    page: int = 1,
    per_page: int = 20,
) -> dict:
    filters = [
        "type:!paratext",
        "type:!erratum",
        "type:!letter",
        "type:!editorial",
        "type:!retraction",
        "is_retracted:false",
    ]
    if year_from and year_to:
        filters.append(f"publication_year:{year_from}-{year_to}")
    elif year_from:
        filters.append(f"publication_year:>{year_from - 1}")
    elif year_to:
        filters.append(f"publication_year:<{year_to + 1}")

    if open_access_only:
        filters.append("is_oa:true")
    if exclude_preprints:
        filters.append("type:!preprint")
        filters.append("primary_location.source.is_preprint_repository:false")
    if core_only:
        filters.append("primary_location.source.is_core:true")

    sort_map = {
        "relevance": "relevance_score:desc",
        "citations": "cited_by_count:desc",
        "newest": "publication_year:desc,cited_by_count:desc",
        "fwci": "fwci:desc",
    }
    sort_param = sort_map.get(sort_by, "relevance_score:desc")

    params = _openalex_params({
        "search": query,
        "filter": ",".join(filters),
        "sort": sort_param,
        "page": page,
        "per-page": per_page,
    })

    cache_key = f"oa_search:{urllib.parse.urlencode(sorted(params.items()))}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        resp = requests.get("https://api.openalex.org/works", params=params, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            data = resp.json()
            meta = data.get("meta", {})
            results = [_format_openalex_work(w) for w in data.get("results", [])]
            out = {
                "provider": "openalex",
                "total": meta.get("count", len(results)),
                "page": page,
                "per_page": per_page,
                "results": results,
            }
            _cache_set(cache_key, out)
            return out
        else:
            print(f"OpenAlex search HTTP {resp.status_code}: {resp.text[:200]}")
            err_msg = (
                "OpenAlex anonymous rate limit reached (HTTP 429). "
                "Add a free OPENALEX_API_KEY in Settings (or Render environment variables), retry in a minute, or switch provider."
                if resp.status_code == 429
                else f"OpenAlex HTTP {resp.status_code}"
            )
            return {
                "provider": "openalex",
                "error": err_msg,
                "total": 0,
                "page": page,
                "per_page": per_page,
                "results": [],
            }
    except Exception as e:
        print("OpenAlex search error:", e)
        return {"provider": "openalex", "error": f"OpenAlex error: {e}", "total": 0, "page": page, "per_page": per_page, "results": []}


def search_papers(
    query: str,
    provider: str = "auto",
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    open_access_only: bool = False,
    exclude_preprints: bool = False,
    core_only: bool = False,
    sort_by: str = "relevance",
    page: int = 1,
    per_page: int = 20,
) -> dict:
    """Unified multi-provider paper discovery engine with smart DOI detection & fallback."""
    query = (query or "").strip()
    if not query:
        return {"provider": provider, "total": 0, "page": page, "per_page": per_page, "results": []}

    # Direct DOI lookup if query is a DOI / doi.org URL
    cleaned_doi = clean_doi(query)
    if cleaned_doi.startswith("10.") and "/" in cleaned_doi and len(query.split()) <= 2:
        work = search_openalex_work(cleaned_doi) or search_crossref(cleaned_doi)
        if work:
            return {"provider": work.get("provider", "doi"), "total": 1, "page": 1, "per_page": per_page, "results": [work]}

    if provider == "crossref":
        return search_crossref_works(query, year_from=year_from, year_to=year_to, sort_by=sort_by, page=page, per_page=per_page)
    if provider == "arxiv":
        return search_arxiv_works(query, sort_by=sort_by, page=page, per_page=per_page)

    oa_res = search_openalex_works(
        query=query,
        year_from=year_from,
        year_to=year_to,
        open_access_only=open_access_only,
        exclude_preprints=exclude_preprints,
        core_only=core_only,
        sort_by=sort_by,
        page=page,
        per_page=per_page,
    )
    if oa_res.get("results"):
        return oa_res

    # If a niche query returned zero results under core_only in auto mode, retry across all OpenAlex sources
    if core_only and provider == "auto" and not oa_res.get("error"):
        broad_res = search_openalex_works(
            query=query,
            year_from=year_from,
            year_to=year_to,
            open_access_only=open_access_only,
            exclude_preprints=exclude_preprints,
            core_only=False,
            sort_by=sort_by,
            page=page,
            per_page=per_page,
        )
        if broad_res.get("results"):
            broad_res["fallback_from"] = "core_empty"
            return broad_res
        if broad_res.get("error"):
            oa_res = broad_res

    # Fallback cleanly to Crossref if OpenAlex rate-limits or returns empty on an obscure query
    if oa_res.get("error") or provider == "auto":
        cr_res = search_crossref_works(query, year_from=year_from, year_to=year_to, sort_by=sort_by, page=page, per_page=per_page)
        if cr_res.get("results"):
            cr_res["fallback_from"] = oa_res.get("error") or "openalex_empty"
            return cr_res
        errors = [e for e in (oa_res.get("error"), cr_res.get("error")) if e]
        if errors:
            oa_res["error"] = " | ".join(errors)

    return oa_res


def search_openalex_source(journal_name: str = None, issn: str = None) -> dict:
    cache_key = f"oa_src:{issn or ''}:{journal_name or ''}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    url = "https://api.openalex.org/sources"
    params = None
    if issn:
        clean_i = issn.strip().replace(" ", "").upper()
        params = _openalex_params({"filter": f"issn:{clean_i}", "per-page": 1})
    elif journal_name:
        params = _openalex_params({"filter": f"display_name.search:{journal_name}", "per-page": 1})

    if not params:
        return {}

    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=10)
        if resp.status_code == 200:
            results = resp.json().get("results", [])
            if results:
                _cache_set(cache_key, results[0])
                return results[0]
            if issn and journal_name:
                fb_params = _openalex_params({"filter": f"display_name.search:{journal_name}", "per-page": 1})
                resp_fb = requests.get(url, params=fb_params, headers=HEADERS, timeout=10)
                if resp_fb.status_code == 200:
                    fb_res = resp_fb.json().get("results", [])
                    if fb_res:
                        _cache_set(cache_key, fb_res[0])
                        return fb_res[0]
    except Exception as e:
        print("OpenAlex source lookup error:", e)
    return {}


def batch_fetch_openalex_sources(source_ids: list[str]) -> dict[str, dict]:
    """Batch-fetches up to 25 OpenAlex sources in a single API call to obtain summary_stats."""
    clean_ids = []
    out = {}
    for sid in source_ids:
        short = (sid or "").split("/")[-1].strip()
        if not short.startswith("S"):
            continue
        cached = _cache_get(f"oa_sid:{short}")
        if cached is not None:
            out[short] = cached
        elif short not in clean_ids:
            clean_ids.append(short)

    if not clean_ids:
        return out

    try:
        # OpenAlex pipe filter supports up to 50 IDs per request
        chunk = clean_ids[:25]
        params = _openalex_params({
            "filter": "openalex:" + "|".join(chunk),
            "per-page": len(chunk),
            "select": "id,display_name,issn_l,issn,is_core,is_in_doaj,is_oa,is_suspected_hijacked,listed_in,summary_stats,apc_usd,country_code,works_count,cited_by_count,homepage_url,ids,type",
        })
        resp = requests.get("https://api.openalex.org/sources", params=params, headers=HEADERS, timeout=12)
        if resp.status_code == 200:
            for src in resp.json().get("results", []):
                short = (src.get("id") or "").split("/")[-1]
                if short:
                    _cache_set(f"oa_sid:{short}", src)
                    out[short] = src
    except Exception as e:
        print("Batch OpenAlex sources error:", e)
    return out


def fetch_elsevier_serial_metrics(issn: str = None, title: str = None) -> dict:
    """Queries official Elsevier Serial Title API when user provides an Elsevier API key."""
    cfg = load_config()
    api_key = (cfg.get("elsevier_api_key") or "").strip()
    if not api_key or (not issn and not title):
        return {}

    cache_key = f"els:{issn or ''}:{title or ''}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    params = {"view": "ENHANCED"}
    if issn:
        params["issn"] = issn.strip()
    else:
        params["title"] = title.strip()

    try:
        resp = requests.get(
            "https://api.elsevier.com/content/serial/title",
            params=params,
            headers={"X-ELS-APIKey": api_key, "Accept": "application/json"},
            timeout=10,
        )
        if resp.status_code == 200:
            entries = resp.json().get("serial-metadata-response", {}).get("entry", [])
            if entries:
                entry = entries[0]
                citescore_info = entry.get("citeScoreYearInfoList", {})
                snip_list = (entry.get("SNIPList") or {}).get("SNIP", [])
                sjr_list = (entry.get("SJRList") or {}).get("SJR", [])
                res = {
                    "source_id": entry.get("source-id"),
                    "title": entry.get("dc:title"),
                    "citescore": citescore_info.get("citeScoreCurrentMetric"),
                    "citescore_year": citescore_info.get("citeScoreCurrentMetricYear"),
                    "citescore_tracker": citescore_info.get("citeScoreTracker"),
                    "snip": snip_list[0].get("$") if snip_list else None,
                    "sjr": sjr_list[0].get("$") if sjr_list else None,
                }
                _cache_set(cache_key, res)
                return res
    except Exception as e:
        print("Elsevier API lookup error:", e)
    return {}


def get_wikidata_identifiers(wikidata_url_or_id: str) -> dict:
    if not wikidata_url_or_id:
        return {}
    qid = wikidata_url_or_id.split("/")[-1].strip()
    if not qid.startswith("Q"):
        return {}

    cached = _cache_get(f"wd:{qid}")
    if cached is not None:
        return cached

    url = f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=8)
        if resp.status_code == 200:
            entity = resp.json().get("entities", {}).get(qid, {})
            claims = entity.get("claims", {})

            scopus_id = None
            if "P1156" in claims:
                scopus_id = claims["P1156"][0].get("mainsnak", {}).get("datavalue", {}).get("value")

            scimago_id = None
            if "P1059" in claims:
                scimago_id = claims["P1059"][0].get("mainsnak", {}).get("datavalue", {}).get("value")

            res = {
                "scopus_id": scopus_id,
                "scimago_id": scimago_id,
                "wikidata_id": qid,
            }
            _cache_set(f"wd:{qid}", res)
            return res
    except Exception as e:
        print("Wikidata lookup error:", e)
    return {}
