from contextlib import asynccontextmanager
import re
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .academic_api import batch_fetch_openalex_sources, compute_query_relevance, search_papers
from .auth import (
    create_access_token,
    create_download_token,
    get_current_user,
    get_export_user,
    get_optional_user,
    hash_password,
    seed_owner_account,
    verify_password,
)
from .config import BASE_DIR, load_config, save_config
from .database import (
    add_paper,
    archive_group,
    check_sliding_window_rate_limit,
    create_group,
    create_user,
    delete_group,
    delete_paper,
    delete_user_account,
    export_to_csv,
    export_to_excel,
    export_to_markdown,
    find_duplicate_papers,
    get_group,
    get_group_counts,
    get_groups,
    get_paper,
    get_papers,
    get_user_by_email,
    get_user_workspace_usage,
    init_db,
    update_group,
    update_paper,
)
from .directory import (
    get_conferences_directory,
    get_directory_catalog,
    get_journal_profile_by_slug,
    get_journals_directory,
    render_category_page_html,
    render_collection_page_html,
    render_collections_index_html,
    render_conferences_directory_html,
    render_directory_home_html,
    render_journal_profile_html,
    render_journals_directory_html,
    render_paper_detail_html,
    render_papers_directory_html,
    render_sitemap_xml,
    render_topics_index_html,
    search_public_directory,
    search_public_papers,
)
from .evaluator import evaluate_journal, evaluate_paper_quality
from .extractor import extract_paper_info, extract_sections_from_abstract
from .plans import (
    EntitlementError,
    apply_subscription_change,
    cancel_user_subscription,
    check_and_consume_usage,
    check_feature_entitlement,
    get_plan_config,
    get_subscription_snapshot,
    list_plans,
    normalize_plan_id,
    process_billing_webhook,
    start_test_checkout,
)
from .rankings import get_rankings_overview, lookup_sjr_venue, search_venues
from .research_tools import (
    format_citations,
    identify_research_gaps,
    save_public_extraction_cache,
    try_get_cached_public_extraction,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    seed_owner_account()
    yield


app = FastAPI(
    title="ReFlow — Research Paper Directory & Complete Literature Workflow SaaS",
    lifespan=lifespan,
)


@app.exception_handler(EntitlementError)
async def entitlement_error_handler(_request: Request, exc: EntitlementError):
    return JSONResponse(
        status_code=402,
        content={
            "detail": exc.message,
            "code": exc.code,
            "current_plan": exc.current_plan,
            "required_feature": exc.required_feature,
        },
    )


@app.get("/api/health")
def health_check():
    return {"status": "ok"}

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_no_cache_headers(request, call_next):
    response = await call_next(request)
    path = request.url.path or ""
    if path == "/" or path.endswith(".html") or path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response

STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)


class PaperCreateRequest(BaseModel):
    title: str
    author: str
    journal: str
    year: str
    doi: Optional[str] = ""
    group_id: Optional[int] = None
    tags: Optional[str] = ""
    notes: Optional[str] = ""
    methodology: Optional[str] = ""
    result: Optional[str] = ""
    limitations: Optional[str] = ""
    relevance: Optional[str] = ""
    scopus_status: Optional[str] = "Unknown"
    scopus_citescore: Optional[float] = None
    wos_status: Optional[str] = "Unknown"
    wos_impact_factor: Optional[float] = None
    scimago_quartile: Optional[str] = "Unknown"
    scimago_h_index: Optional[int] = None
    credibility_score: Optional[str] = "Unverified"
    evaluation_report: Optional[Dict[str, Any]] = None


class PaperUpdateRequest(BaseModel):
    group_id: Optional[int] = None
    title: Optional[str] = None
    author: Optional[str] = None
    journal: Optional[str] = None
    year: Optional[str] = None
    doi: Optional[str] = None
    tags: Optional[str] = None
    notes: Optional[str] = None
    methodology: Optional[str] = None
    result: Optional[str] = None
    limitations: Optional[str] = None
    relevance: Optional[str] = None


class GroupCreateRequest(BaseModel):
    name: str
    description: Optional[str] = ""


class GroupUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_archived: Optional[bool] = None


class ArchiveGroupRequest(BaseModel):
    archived: bool = True


class DuplicateCheckRequest(BaseModel):
    doi: Optional[str] = ""
    title: Optional[str] = ""
    year: Optional[str] = ""


class GapAnalysisRequest(BaseModel):
    group_id: Optional[int] = None
    paper_ids: Optional[list[int]] = None
    idempotency_key: Optional[str] = None


class CitationsRequest(BaseModel):
    paper_ids: Optional[list[int]] = None
    group_id: Optional[int] = None
    style: str = "bibtex"


class CheckoutRequest(BaseModel):
    plan: str
    idempotency_key: Optional[str] = None
    auto_confirm: bool = True


class CancelSubscriptionRequest(BaseModel):
    immediate: bool = False


class PlanUpdateRequest(BaseModel):
    plan: str


class ComparePapersRequest(BaseModel):
    paper_ids: list[int]
    idempotency_key: Optional[str] = None


class ExtractFromSearchRequest(BaseModel):
    title: str
    abstract: Optional[str] = ""
    topic: Optional[str] = ""
    field: Optional[str] = ""
    idempotency_key: Optional[str] = None


class SettingsRequest(BaseModel):
    gemini_api_key: Optional[str] = None
    elsevier_api_key: Optional[str] = None
    openalex_api_key: Optional[str] = None


class RegisterRequest(BaseModel):
    email: str
    name: str
    password: str


class LoginRequest(BaseModel):
    email: str
    password: str


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.post("/api/auth/register")
def register_user(req: RegisterRequest):
    email = (req.email or "").strip().lower()
    name = (req.name or "").strip()
    password = req.password or ""
    if not _EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Name must be at least 2 characters.")
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    if get_user_by_email(email):
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    user = create_user(email=email, name=name, password_hash=hash_password(password))
    token = create_access_token(user)
    return {"success": True, "token": token, "token_type": "bearer", "user": user}


@app.post("/api/auth/login")
def login_user(req: LoginRequest):
    email = (req.email or "").strip().lower()
    password = req.password or ""
    user_row = get_user_by_email(email)
    if not user_row or not verify_password(password, user_row.get("password_hash", "")):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    user = {
        "id": user_row["id"],
        "email": user_row["email"],
        "name": user_row["name"],
        "plan": user_row.get("plan") or "free",
        "created_at": user_row["created_at"],
    }
    token = create_access_token(user)
    return {"success": True, "token": token, "token_type": "bearer", "user": user}


@app.get("/api/auth/me")
def get_auth_me(user: dict = Depends(get_current_user)):
    snap = get_subscription_snapshot(user["id"])
    return {"success": True, "user": user, "subscription": snap["subscription"], "plan": snap["plan"], "usage": snap["usage"]}


@app.delete("/api/auth/account")
def delete_my_account(user: dict = Depends(get_current_user)):
    deleted = delete_user_account(user["id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="Account not found.")
    return {"success": True, "message": "Account and personal research data deleted."}


@app.post("/api/auth/download-token")
def issue_download_token(user: dict = Depends(get_current_user)):
    return {"success": True, "download_token": create_download_token(user)}


def _matches_quartile_filter(paper_eval: dict, quartile_filter: str) -> bool:
    if not quartile_filter or quartile_filter == "all":
        return True
    q = (paper_eval.get("scimago") or {}).get("best_quartile") or "Unranked"
    core = (paper_eval.get("core_conference") or {}).get("rank")
    if quartile_filter == "Q1":
        return q == "Q1" or core == "A*"
    if quartile_filter == "Q2":
        return q == "Q2" or core == "A"
    if quartile_filter == "Q3":
        return q == "Q3" or core == "B"
    if quartile_filter == "Q4":
        return q == "Q4" or core == "C"
    if quartile_filter == "Q1-Q2":
        return q in ("Q1", "Q2") or core in ("A*", "A")
    if quartile_filter == "ranked":
        return q in ("Q1", "Q2", "Q3", "Q4") or core in ("A*", "A", "B", "C")
    return True


def _compute_search_summary(items: list[dict]) -> dict:
    summary = {
        "count": len(items),
        "q1": 0,
        "q2": 0,
        "q3": 0,
        "q4": 0,
        "unranked": 0,
        "core_ranked": 0,
        "scopus_active": 0,
        "open_access": 0,
        "preprints": 0,
        "retracted": 0,
    }
    for item in items:
        paper_clean = item.get("paper") or {}
        quality = item.get("quality") or {}
        best_q = (quality.get("scimago") or {}).get("best_quartile")
        if best_q == "Q1":
            summary["q1"] += 1
        elif best_q == "Q2":
            summary["q2"] += 1
        elif best_q == "Q3":
            summary["q3"] += 1
        elif best_q == "Q4":
            summary["q4"] += 1
        else:
            summary["unranked"] += 1
        core_obj = quality.get("core_conference")
        if core_obj and core_obj.get("rank") in ("A*", "A", "B", "C"):
            summary["core_ranked"] += 1
        if (quality.get("scopus") or {}).get("is_indexed"):
            summary["scopus_active"] += 1
        if paper_clean.get("is_oa"):
            summary["open_access"] += 1
        if quality.get("is_preprint"):
            summary["preprints"] += 1
        if paper_clean.get("is_retracted"):
            summary["retracted"] += 1
    return summary


@app.get("/api/papers/search")
def discover_papers(
    q: str = Query(..., min_length=1),
    provider: str = Query("auto"),
    year_from: Optional[int] = Query(None),
    year_to: Optional[int] = Query(None),
    quartile: str = Query("all"),
    scopus_only: bool = Query(False),
    open_access_only: bool = Query(False),
    exclude_preprints: bool = Query(False),
    core_only: bool = Query(False),
    sort_by: str = Query("recommended"),
    page: int = Query(1, ge=1, le=50),
    per_page: int = Query(20, ge=1, le=50),
):
    """
    Searches for research papers and enriches every result with venue credibility
    (SCImago Quartiles, Scopus coverage, CORE conference tiers, CWTS/DOAJ lists),
    citation context, and structured metadata for systematic literature reviews.
    """
    has_local_filter = bool((quartile and quartile != "all") or scopus_only)
    has_provider_gap_filter = bool(
        provider in ("crossref", "arxiv")
        and (open_access_only or exclude_preprints or (provider == "arxiv" and (year_from or year_to)))
    )
    has_post_filter = has_local_filter or has_provider_gap_filter
    needs_rerank = sort_by in ("recommended", "relevance", "quality")
    use_two_page_window = (not has_post_filter) and needs_rerank and (per_page * 2 <= 40)

    if use_two_page_window:
        fetch_size = per_page * 2
        api_page = ((page - 1) // 2) + 1
        local_offset = ((page - 1) % 2) * per_page
    elif has_post_filter or needs_rerank:
        fetch_size = min(40, max(per_page, 35))
        api_page = page
        local_offset = 0
    else:
        fetch_size = per_page
        api_page = page
        local_offset = 0

    api_sort = "relevance" if needs_rerank else sort_by
    raw = search_papers(
        query=q,
        provider=provider,
        year_from=year_from,
        year_to=year_to,
        open_access_only=open_access_only,
        exclude_preprints=exclude_preprints,
        core_only=core_only,
        sort_by=api_sort,
        page=api_page,
        per_page=fetch_size,
    )

    papers = raw.get("results", [])
    actual_provider = raw.get("provider", provider)
    fallback_from = raw.get("fallback_from")

    # Batch-fetch OpenAlex source stats for venues not in local rankings.db (or all distinct OA source IDs)
    oa_source_ids = []
    for p in papers:
        sid = ((p.get("source_data") or {}).get("id") or "").split("/")[-1]
        if sid.startswith("S"):
            oa_source_ids.append(sid)
    oa_source_map = batch_fetch_openalex_sources(oa_source_ids) if oa_source_ids else {}

    enriched = []
    for p in papers:
        src = dict(p.get("source_data") or {})
        sid = (src.get("id") or "").split("/")[-1]
        if sid in oa_source_map:
            merged_src = dict(oa_source_map[sid])
            merged_src.update({k: v for k, v in src.items() if v is not None})
            if oa_source_map[sid].get("summary_stats"):
                merged_src["summary_stats"] = oa_source_map[sid]["summary_stats"]
            src = merged_src

        quality = evaluate_paper_quality(p, oa_source_override=src)
        # Drop verbose source_data blob from JSON payload to keep API snappy
        paper_clean = {k: v for k, v in p.items() if k != "source_data"}

        if year_from or year_to:
            try:
                yr_int = int(paper_clean.get("year") or 0)
            except (TypeError, ValueError):
                yr_int = 0
            if yr_int <= 0:
                continue
            if year_from and yr_int < year_from:
                continue
            if year_to and yr_int > year_to:
                continue
        if open_access_only and not paper_clean.get("is_oa"):
            continue
        if exclude_preprints and (quality.get("is_preprint") or paper_clean.get("work_type") == "preprint"):
            continue
        if scopus_only and not (quality.get("scopus") or {}).get("is_indexed"):
            continue
        if not _matches_quartile_filter(quality, quartile):
            continue

        enriched.append({"paper": paper_clean, "quality": quality})

    if sort_by == "quality":
        enriched.sort(
            key=lambda item: (
                item["quality"].get("quality_score") if item["quality"].get("quality_score") is not None else -1,
                item["paper"].get("cited_by_count", 0),
            ),
            reverse=True,
        )
    elif sort_by == "recommended":
        # Keep query relevance primary while breaking ties with venue quality and complete metadata.
        def _recommended_score(indexed_item):
            idx, item = indexed_item
            paper = item["paper"]
            quality = item["quality"]
            lex_pts = compute_query_relevance(q, paper)
            rel_pts = max(0.0, 20.0 - idx * 0.5)
            q_val = quality.get("quality_score")
            q_pts = (float(q_val) * 0.28) if q_val is not None else 4.0
            bonus = 0.0
            if (paper.get("abstract") or "").strip():
                bonus += 4.0
            if paper.get("author") and paper.get("author") != "Unknown Authors":
                bonus += 2.0
            if (quality.get("scopus") or {}).get("is_indexed"):
                bonus += 3.0
            if (quality.get("core_conference") or {}).get("rank") in ("A*", "A"):
                bonus += 5.0
            try:
                yr = int(paper.get("year") or 0)
            except (TypeError, ValueError):
                yr = 0
            if yr >= 2020:
                bonus += 4.0
            elif yr >= 2015:
                bonus += 2.0
            cites = int(paper.get("cited_by_count") or 0)
            if (quality.get("scimago") or {}).get("best_quartile") in (None, "Unranked") and not (quality.get("core_conference") or {}).get("rank"):
                if cites < 5:
                    bonus -= 10.0
            if quality.get("is_preprint"):
                bonus -= 8.0
            if paper.get("is_retracted"):
                bonus -= 60.0
            return (lex_pts + rel_pts + q_pts + bonus, cites)

        enriched = [
            item for _, item in sorted(enumerate(enriched), key=_recommended_score, reverse=True)
        ]
    elif sort_by == "relevance":
        # Pure lexical query relevance first, using provider rank and citations only to break ties.
        def _relevance_score(indexed_item):
            idx, item = indexed_item
            paper = item["paper"]
            lex_pts = compute_query_relevance(q, paper)
            rel_pts = max(0.0, 20.0 - idx * 0.5)
            cites = int(paper.get("cited_by_count") or 0)
            return (lex_pts, rel_pts, cites)

        enriched = [
            item for _, item in sorted(enumerate(enriched), key=_relevance_score, reverse=True)
        ]

    displayed = enriched[local_offset:local_offset + per_page]
    summary = _compute_search_summary(displayed)
    filtered_summary = _compute_search_summary(enriched)

    raw_total = int(raw.get("total") or 0)
    provider_total_is_filtered = (
        not raw.get("error")
        and (
            actual_provider == "doi"
            or (
                actual_provider == "openalex"
                and not has_local_filter
                and fallback_from != "core_empty"
            )
        )
    )
    effective_post_filter = has_post_filter or (len(enriched) < len(papers))

    if actual_provider == "doi" or not papers:
        has_more = False
    elif use_two_page_window:
        has_more = (
            (local_offset + len(displayed) < len(enriched))
            or (api_page * fetch_size < raw_total and not (len(enriched) < len(papers) and local_offset > 0))
        )
    else:
        has_more = bool(api_page * fetch_size < raw_total)

    return {
        "success": True,
        "query": q,
        "provider": actual_provider,
        "fallback_from": fallback_from,
        "error": raw.get("error"),
        "total_remote": raw_total,
        "provider_total": raw_total,
        "provider_total_is_filtered": provider_total_is_filtered,
        "candidate_pool_count": len(papers),
        "filtered_candidate_count": len(enriched),
        "displayed_count": len(displayed),
        "has_post_filter": effective_post_filter,
        "has_more": has_more,
        "page": page,
        "per_page": per_page,
        "summary": summary,
        "filtered_summary": filtered_summary,
        "results": displayed,
    }


@app.get("/api/venues/search")
def browse_venues(
    q: str = Query(""),
    quartile: str = Query(""),
    area: str = Query(""),
    venue_type: str = Query(""),
    open_access_only: bool = Query(False),
    active_only: bool = Query(True),
    sort_by: str = Query("rank"),
    limit: int = Query(40, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    data = search_venues(
        query=q,
        quartile=quartile,
        area=area,
        venue_type=venue_type,
        open_access_only=open_access_only,
        active_only=active_only,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    return {"success": True, **data}


@app.get("/api/venues/lookup")
def lookup_venue_detail(
    title: str = Query(""),
    issn: str = Query(""),
    source_id: str = Query(""),
):
    if not title and not issn and not source_id:
        raise HTTPException(status_code=400, detail="Provide title, issn, or source_id")
    if source_id and not title:
        sjr_row = lookup_sjr_venue(source_id=source_id)
        if sjr_row.get("found"):
            title = sjr_row.get("title", "")
            issn = issn or sjr_row.get("issn", "")
    eval_data = evaluate_journal(journal_name=title, issn=issn or None, use_external_source_lookup=True)
    return {"success": True, "evaluation": eval_data}


@app.get("/api/rankings/overview")
def rankings_overview():
    return get_rankings_overview()


@app.post("/api/papers/extract-from-search")
def extract_search_paper_sections(
    req: ExtractFromSearchRequest,
    request: Request,
    x_idempotency_key: Optional[str] = Header(None),
    user: Optional[dict] = Depends(get_optional_user),
):
    rate_key = f"extract:user:{user['id']}" if user else f"extract:ip:{request.client.host if request.client else 'anon'}"
    allowed, _ = check_sliding_window_rate_limit(rate_key, max_requests=40, window_seconds=60)
    if not allowed:
        raise HTTPException(status_code=429, detail="Extraction rate limit exceeded. Wait a moment and retry.")

    idem = req.idempotency_key or x_idempotency_key
    if user:
        check_and_consume_usage(
            user["id"],
            "extraction",
            amount=1,
            idempotency_key=idem,
            ai_tokens=450,
            estimated_cost_usd=0.0005,
        )

    cache_id = f"{req.title.strip().lower()}|{(req.abstract or '').strip()}"
    cached = try_get_cached_public_extraction("search_abstract", cache_id) if (req.abstract or "").strip() else None
    if cached:
        return {"success": True, "sections": cached, "cached": True}

    sections = extract_sections_from_abstract(
        title=req.title,
        abstract=req.abstract or "",
        topic=req.topic or "",
        field=req.field or "",
    )
    if (req.abstract or "").strip():
        save_public_extraction_cache("search_abstract", cache_id, sections)
    return {"success": True, "sections": sections}


MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_UPLOAD_EXTS = (".pdf", ".png", ".jpg", ".jpeg", ".webp")


@app.post("/api/evaluate")
async def evaluate_input(
    request: Request,
    input_type: str = Form(...),
    text_content: Optional[str] = Form(None),
    doi: Optional[str] = Form(None),
    file: Optional[UploadFile] = File(None),
    x_idempotency_key: Optional[str] = Header(None),
    user: Optional[dict] = Depends(get_optional_user),
):
    if input_type not in ("image", "text", "doi", "pdf"):
        raise HTTPException(status_code=400, detail="Unsupported input_type. Choose image, text, doi, or pdf.")

    rate_key = f"eval:user:{user['id']}" if user else f"eval:ip:{request.client.host if request.client else 'anon'}"
    allowed, _ = check_sliding_window_rate_limit(rate_key, max_requests=25, window_seconds=60)
    if not allowed:
        raise HTTPException(status_code=429, detail="Evaluation rate limit exceeded. Wait a moment and retry.")

    image_bytes = None
    pdf_bytes = None
    image_mime = "image/png"

    if file:
        filename = (file.filename or "").lower()
        if not any(filename.endswith(ext) for ext in ALLOWED_UPLOAD_EXTS):
            raise HTTPException(status_code=400, detail="Unsupported file type. Upload PDF, PNG, JPG, or WEBP.")
        content = await file.read()
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds 20 MB limit.")
        if filename.endswith(".pdf"):
            pdf_bytes = content
        else:
            image_bytes = content
            image_mime = file.content_type or "image/png"

    if user:
        check_and_consume_usage(
            user["id"],
            "extraction",
            amount=1,
            idempotency_key=x_idempotency_key,
            ai_tokens=900 if (pdf_bytes or image_bytes) else 450,
            estimated_cost_usd=0.0012 if (pdf_bytes or image_bytes) else 0.0005,
        )

    extracted = extract_paper_info(
        text=text_content,
        image_bytes=image_bytes,
        image_mime=image_mime,
        pdf_bytes=pdf_bytes,
        doi=doi,
    )

    evaluation = evaluate_paper_quality(
        extracted,
        oa_source_override=extracted.get("source_data"),
    )
    if not evaluation.get("scopus", {}).get("source_id"):
        evaluation = evaluate_journal(
            journal_name=extracted.get("journal", ""),
            issn=extracted.get("issn_list") or extracted.get("issn", ""),
            oa_source_hint=extracted.get("source_data"),
            use_external_source_lookup=True,
        )

    paper_clean = {k: v for k, v in extracted.items() if k != "source_data"}
    return {
        "success": True,
        "paper": paper_clean,
        "evaluation": evaluation,
    }


@app.get("/api/groups")
def list_groups(include_archived: bool = Query(False), user: dict = Depends(get_current_user)):
    groups = get_groups(user_id=user["id"], include_archived=include_archived)
    counts = get_group_counts(user_id=user["id"])
    return {
        "success": True,
        "groups": groups,
        "total_count": counts["total_count"],
        "ungrouped_count": counts["ungrouped_count"],
    }


@app.post("/api/groups")
def create_review_group(data: GroupCreateRequest, user: dict = Depends(get_current_user)):
    name = (data.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Enter a name for the research topic group.")
    if len(name) > 80:
        raise HTTPException(status_code=400, detail="Group name must be 80 characters or fewer.")
    desc = (data.description or "").strip()
    if len(desc) > 240:
        raise HTTPException(status_code=400, detail="Description must be 240 characters or fewer.")

    existing_groups = get_groups(user_id=user["id"], include_archived=True)
    if any(g["name"].strip().lower() == name.lower() for g in existing_groups):
        raise HTTPException(status_code=409, detail=f"A research group named '{name}' already exists.")

    snap = get_subscription_snapshot(user["id"])
    max_projects = snap["plan"]["limits"].get("max_projects")
    if max_projects is not None and snap["usage"]["projects_used"] >= int(max_projects):
        raise EntitlementError(
            message=f"{snap['plan']['name']} plan limit reached ({max_projects} personal research projects). Upgrade to Student or Researcher for higher limits.",
            code="project_limit_reached",
            current_plan=snap["plan"]["id"],
            required_feature="max_projects",
        )

    try:
        group = create_group(user_id=user["id"], name=name, description=desc)
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err))
    return {"success": True, "group": group}


@app.put("/api/groups/{group_id}")
def edit_review_group(group_id: int, data: GroupUpdateRequest, user: dict = Depends(get_current_user)):
    raw = data.model_dump(exclude_unset=True)
    if "name" in raw:
        name = (raw["name"] or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Group name cannot be empty.")
        if len(name) > 80:
            raise HTTPException(status_code=400, detail="Group name must be 80 characters or fewer.")
    if "description" in raw and len((raw["description"] or "").strip()) > 240:
        raise HTTPException(status_code=400, detail="Description must be 240 characters or fewer.")
    try:
        group = update_group(
            group_id=group_id,
            user_id=user["id"],
            name=raw.get("name"),
            description=raw.get("description"),
        )
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err))
    if not group:
        raise HTTPException(status_code=404, detail="Research group not found.")
    if "is_archived" in raw and raw["is_archived"] is not None:
        group = archive_group(group_id=group_id, user_id=user["id"], archived=bool(raw["is_archived"]))
    return {"success": True, "group": group}


@app.post("/api/groups/{group_id}/archive")
def archive_review_group(group_id: int, req: ArchiveGroupRequest, user: dict = Depends(get_current_user)):
    group = archive_group(group_id=group_id, user_id=user["id"], archived=req.archived)
    if not group:
        raise HTTPException(status_code=404, detail="Research project not found.")
    return {"success": True, "group": group}


@app.delete("/api/groups/{group_id}")
def remove_review_group(group_id: int, user: dict = Depends(get_current_user)):
    deleted = delete_group(group_id=group_id, user_id=user["id"])
    if not deleted:
        raise HTTPException(status_code=404, detail="Research group not found.")
    return {"success": True}


@app.get("/api/papers")
def list_papers(
    search: Optional[str] = None,
    group_id: Optional[int] = Query(None),
    ungrouped: bool = Query(False),
    tag: Optional[str] = Query(None),
    quartile: Optional[str] = Query(None),
    year_from: Optional[int] = Query(None),
    year_to: Optional[int] = Query(None),
    sort_by: str = Query("newest"),
    user: dict = Depends(get_current_user),
):
    if any([tag, quartile and quartile != "all", year_from, year_to]):
        check_feature_entitlement(
            user,
            "allow_advanced_filters",
            "Advanced project filtering (quartile, tags, year range) requires Student (₹199/month) or Researcher (₹499/month).",
        )
    return {
        "papers": get_papers(
            search=search,
            user_id=user["id"],
            group_id=group_id,
            ungrouped=ungrouped,
            tag=tag,
            quartile=quartile,
            year_from=year_from,
            year_to=year_to,
            sort_by=sort_by,
        )
    }


@app.post("/api/papers/check-duplicate")
def check_duplicate_paper(req: DuplicateCheckRequest, user: dict = Depends(get_current_user)):
    dupes = find_duplicate_papers(
        user_id=user["id"],
        doi=req.doi or "",
        title=req.title or "",
        year=req.year or "",
    )
    return {"success": True, "is_duplicate": len(dupes) > 0, "duplicates": dupes}


@app.post("/api/papers")
def create_paper(
    data: PaperCreateRequest,
    allow_duplicate: bool = Query(True),
    user: dict = Depends(get_current_user),
):
    snap = get_subscription_snapshot(user["id"])
    max_papers = snap["plan"]["limits"].get("max_papers")
    if max_papers is not None and snap["usage"]["papers_used"] >= int(max_papers):
        raise EntitlementError(
            message=f"{snap['plan']['name']} plan limit reached ({max_papers} saved papers). Upgrade to Student or Researcher for higher storage.",
            code="paper_limit_reached",
            current_plan=snap["plan"]["id"],
            required_feature="max_papers",
        )

    dupes = find_duplicate_papers(
        user_id=user["id"],
        doi=data.doi or "",
        title=data.title,
        year=data.year,
    )
    if dupes and not allow_duplicate:
        raise HTTPException(
            status_code=409,
            detail=f"Duplicate paper detected already in your workspace ({dupes[0]['title']}).",
        )

    try:
        paper_id = add_paper(data.model_dump(), user_id=user["id"])
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    return {
        "success": True,
        "paper_id": paper_id,
        "duplicates_found": dupes,
        "message": "Paper approved and added to literature review table!",
    }


@app.post("/api/papers/compare")
def compare_papers(
    req: ComparePapersRequest,
    x_idempotency_key: Optional[str] = Header(None),
    user: dict = Depends(get_current_user),
):
    check_feature_entitlement(
        user,
        "allow_comparison",
        "Side-by-side paper comparison requires Student (₹199/month) or Researcher (₹499/month).",
    )
    unique_ids = []
    for pid in req.paper_ids:
        if pid not in unique_ids:
            unique_ids.append(pid)
    if len(unique_ids) < 2 or len(unique_ids) > 4:
        raise HTTPException(status_code=400, detail="Select 2 to 4 papers to compare side by side.")

    compared = []
    for pid in unique_ids:
        paper = get_paper(pid, user_id=user["id"])
        if not paper:
            raise HTTPException(status_code=404, detail=f"Paper {pid} not found in your workspace.")
        eval_rep = paper.get("evaluation_report") if isinstance(paper.get("evaluation_report"), dict) else {}
        ext_det = eval_rep.get("extraction_details") if isinstance(eval_rep, dict) else None
        compared.append({
            "id": paper["id"],
            "title": paper.get("title", ""),
            "author": paper.get("author", ""),
            "journal": paper.get("journal", ""),
            "year": paper.get("year", ""),
            "doi": paper.get("doi", ""),
            "group_name": paper.get("group_name") or "Ungrouped",
            "tags": paper.get("tags") or "",
            "notes": paper.get("notes") or "",
            "scimago_quartile": paper.get("scimago_quartile") or "Unranked",
            "credibility_score": paper.get("credibility_score") or "",
            "methodology": paper.get("methodology") or "",
            "result": paper.get("result") or "",
            "limitations": paper.get("limitations") or "",
            "relevance": paper.get("relevance") or "",
            "methodology_details": (ext_det or {}).get("methodology_details") if isinstance(ext_det, dict) else None,
        })
    check_and_consume_usage(
        user["id"],
        "comparison",
        amount=1,
        idempotency_key=req.idempotency_key or x_idempotency_key,
    )
    return {"success": True, "papers": compared}


@app.post("/api/projects/analyze-gaps")
def analyze_project_research_gaps(
    req: GapAnalysisRequest,
    x_idempotency_key: Optional[str] = Header(None),
    user: dict = Depends(get_current_user),
):
    check_feature_entitlement(
        user,
        "allow_gap_identification",
        "Evidence-supported research gap identification requires Researcher (₹499/month).",
    )
    topic_name = "Workspace Papers"
    if req.paper_ids:
        selected = []
        for pid in req.paper_ids:
            p = get_paper(pid, user_id=user["id"])
            if not p:
                raise HTTPException(status_code=404, detail=f"Paper {pid} not found.")
            selected.append(p)
        papers = selected
    elif req.group_id is not None:
        grp = get_group(req.group_id, user_id=user["id"])
        if not grp:
            raise HTTPException(status_code=404, detail="Research project not found.")
        topic_name = grp["name"]
        papers = get_papers(user_id=user["id"], group_id=req.group_id)
    else:
        papers = get_papers(user_id=user["id"])

    check_and_consume_usage(
        user["id"],
        "analysis",
        amount=1,
        idempotency_key=req.idempotency_key or x_idempotency_key,
        ai_tokens=600,
        estimated_cost_usd=0.0006,
    )
    analysis = identify_research_gaps(papers, topic_name=topic_name)
    return {"success": True, "analysis": analysis}


@app.post("/api/papers/citations")
def export_citations(req: CitationsRequest, user: dict = Depends(get_current_user)):
    if req.paper_ids:
        papers = []
        for pid in req.paper_ids:
            p = get_paper(pid, user_id=user["id"])
            if not p:
                raise HTTPException(status_code=404, detail=f"Paper {pid} not found.")
            papers.append(p)
    else:
        papers = get_papers(user_id=user["id"], group_id=req.group_id)
    formatted = format_citations(papers, style=req.style)
    return {"success": True, "style": req.style, "count": len(papers), "citations": formatted}


@app.get("/api/plans")
def get_public_plans():
    return {"success": True, "plans": list_plans()}


@app.get("/api/workspace/plan")
@app.get("/api/subscription")
def get_workspace_plan(user: dict = Depends(get_current_user)):
    snap = get_subscription_snapshot(user["id"])
    return {"success": True, **snap}


@app.post("/api/workspace/plan")
@app.post("/api/billing/subscription/change")
def set_workspace_plan(req: PlanUpdateRequest, user: dict = Depends(get_current_user)):
    raw = (req.plan or "").strip().lower()
    if raw not in ("free", "student", "researcher", "pro"):
        raise HTTPException(status_code=400, detail="Invalid plan. Choose 'free', 'student', or 'researcher'.")
    target = normalize_plan_id(raw)
    result = apply_subscription_change(user_id=user["id"], target_plan_id=target, status="active")
    return {"success": True, **result}


@app.post("/api/billing/checkout")
def billing_checkout(
    req: CheckoutRequest,
    x_idempotency_key: Optional[str] = Header(None),
    user: dict = Depends(get_current_user),
):
    raw = (req.plan or "").strip().lower()
    if raw not in ("free", "student", "researcher", "pro"):
        raise HTTPException(status_code=400, detail="Invalid plan. Choose 'free', 'student', or 'researcher'.")
    res = start_test_checkout(
        user=user,
        target_plan_id=raw,
        idempotency_key=req.idempotency_key or x_idempotency_key,
        auto_confirm=req.auto_confirm,
    )
    return {"success": True, **res}


@app.post("/api/billing/subscription/cancel")
def billing_cancel(req: CancelSubscriptionRequest, user: dict = Depends(get_current_user)):
    res = cancel_user_subscription(user_id=user["id"], immediate=req.immediate)
    return {"success": True, **res}


@app.post("/api/billing/webhook")
async def billing_webhook(
    request: Request,
    x_reflow_signature: Optional[str] = Header(None),
):
    raw_body = await request.body()
    try:
        out = process_billing_webhook(raw_body=raw_body, signature=x_reflow_signature or "")
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    return {"success": True, **out}


@app.get("/api/papers/{paper_id}")
def read_paper(paper_id: int, user: dict = Depends(get_current_user)):
    p = get_paper(paper_id, user_id=user["id"])
    if not p:
        raise HTTPException(status_code=404, detail="Paper not found")
    return p


@app.put("/api/papers/{paper_id}")
def edit_paper(paper_id: int, data: PaperUpdateRequest, user: dict = Depends(get_current_user)):
    updates = {}
    for k, v in data.model_dump(exclude_unset=True).items():
        if k == "group_id":
            updates[k] = v
        elif v is not None:
            updates[k] = v
    try:
        success = update_paper(paper_id, updates, user_id=user["id"])
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))
    if not success:
        raise HTTPException(status_code=404, detail="Paper not found or no updates provided")
    return {"success": True}


@app.delete("/api/papers/{paper_id}")
def remove_paper(paper_id: int, user: dict = Depends(get_current_user)):
    success = delete_paper(paper_id, user_id=user["id"])
    if not success:
        raise HTTPException(status_code=404, detail="Paper not found")
    return {"success": True}


@app.get("/api/export/{fmt}")
def export_papers(
    fmt: str,
    group_id: Optional[int] = Query(None),
    ungrouped: bool = Query(False),
    user: dict = Depends(get_export_user),
):
    filename_suffix = ""
    if ungrouped:
        filename_suffix = "_ungrouped"
    elif group_id is not None:
        grp = get_group(group_id, user_id=user["id"])
        if not grp:
            raise HTTPException(status_code=404, detail="Research group not found.")
        slug = re.sub(r"[^a-z0-9]+", "_", grp["name"].lower()).strip("_")[:40]
        filename_suffix = f"_{slug}" if slug else f"_group_{group_id}"

    if fmt == "csv":
        csv_path = export_to_csv(user_id=user["id"], group_id=group_id, ungrouped=ungrouped)
        return FileResponse(csv_path, media_type="text/csv", filename=f"literature_review{filename_suffix}.csv")
    elif fmt == "xlsx":
        xlsx_path = export_to_excel(user_id=user["id"], group_id=group_id, ungrouped=ungrouped)
        return FileResponse(
            xlsx_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"literature_review{filename_suffix}.xlsx",
        )
    elif fmt == "markdown":
        md_text = export_to_markdown(user_id=user["id"], group_id=group_id, ungrouped=ungrouped)
        return PlainTextResponse(md_text, media_type="text/markdown")
    else:
        raise HTTPException(status_code=400, detail="Invalid format. Choose csv, xlsx, or markdown.")


@app.get("/api/settings")
def get_settings(user: dict = Depends(get_current_user)):
    cfg = load_config()
    gkey = cfg.get("gemini_api_key", "")
    gemini_masked = (gkey[:6] + "..." + gkey[-4:]) if len(gkey) > 10 else ("Configured" if gkey else "None")
    okey = cfg.get("openalex_api_key", "")
    oa_masked = (okey[:6] + "..." + okey[-4:]) if len(okey) > 10 else ("Configured" if okey else "None")
    return {
        "gemini_api_key_status": gemini_masked,
        "elsevier_api_key_status": "Configured" if cfg.get("elsevier_api_key") else "None",
        "openalex_api_key_status": oa_masked,
        "has_gemini_key": bool(gkey),
        "export_csv_path": cfg.get("export_csv_path"),
        "export_xlsx_path": cfg.get("export_xlsx_path"),
    }


@app.post("/api/settings")
def update_settings(data: SettingsRequest, user: dict = Depends(get_current_user)):
    updates = {}
    if data.gemini_api_key is not None:
        updates["gemini_api_key"] = data.gemini_api_key.strip()
    if data.elsevier_api_key is not None:
        updates["elsevier_api_key"] = data.elsevier_api_key.strip()
    if data.openalex_api_key is not None:
        updates["openalex_api_key"] = data.openalex_api_key.strip()
    save_config(updates)
    return {"success": True, "message": "Settings updated successfully"}


@app.get("/api/directory/catalog")
def directory_catalog():
    return {"success": True, **get_directory_catalog()}


@app.get("/api/directory/search")
def directory_search(q: str = Query(""), per_page: int = Query(12, ge=1, le=25)):
    return {"success": True, **search_public_directory(query=q, per_page=per_page)}


@app.get("/api/directory/papers")
def directory_papers_api(
    q: str = Query(""),
    topic: str = Query(""),
    year_from: Optional[int] = Query(None),
    year_to: Optional[int] = Query(None),
    quartile: str = Query(""),
    core_rank: str = Query(""),
    oa: bool = Query(False),
    work_type: str = Query(""),
    min_citations: Optional[int] = Query(None),
    scopus_active: bool = Query(False),
    sort_by: Optional[str] = Query(None),
    page: int = Query(1, ge=1, le=50),
    per_page: int = Query(12, ge=1, le=25),
):
    resolved_sort = sort_by if sort_by else ("relevance" if q.strip() else "citations")
    return {
        "success": True,
        **search_public_papers(
            query=q,
            topic=topic,
            year_from=year_from,
            year_to=year_to,
            quartile=quartile,
            core_rank=core_rank,
            open_access_only=oa,
            work_type=work_type,
            min_citations=min_citations,
            scopus_active_only=scopus_active,
            sort_by=resolved_sort,
            page=page,
            per_page=per_page,
        ),
    }


@app.get("/api/directory/journals")
def directory_journals_api(
    q: str = Query(""),
    quartile: str = Query(""),
    area: str = Query(""),
    oa: bool = Query(False),
    page: int = Query(1, ge=1, le=200),
    per_page: int = Query(24, ge=1, le=50),
):
    return {"success": True, **get_journals_directory(query=q, quartile=quartile, area=area, open_access_only=oa, page=page, per_page=per_page)}


@app.get("/api/directory/conferences")
def directory_conferences_api(
    q: str = Query(""),
    rank: str = Query(""),
    page: int = Query(1, ge=1, le=200),
    per_page: int = Query(25, ge=1, le=50),
):
    return {"success": True, **get_conferences_directory(query=q, rank=rank, page=page, per_page=per_page)}


def _parse_optional_int(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None
    stripped = str(value).strip()
    if not stripped:
        return None
    try:
        return int(stripped)
    except ValueError:
        return None


@app.get("/papers", response_class=HTMLResponse)
def public_papers_directory(
    request: Request,
    q: str = Query(""),
    topic: str = Query(""),
    year_from: Optional[str] = Query(None),
    year_to: Optional[str] = Query(None),
    quartile: str = Query(""),
    core_rank: str = Query(""),
    oa: bool = Query(False),
    work_type: str = Query(""),
    min_citations: Optional[str] = Query(None),
    scopus_active: bool = Query(False),
    sort_by: Optional[str] = Query(None),
    page: int = Query(1, ge=1, le=50),
):
    resolved_sort = sort_by if sort_by else ("relevance" if q.strip() else "citations")
    return HTMLResponse(
        render_papers_directory_html(
            str(request.base_url),
            query=q,
            topic=topic,
            year_from=_parse_optional_int(year_from),
            year_to=_parse_optional_int(year_to),
            quartile=quartile,
            core_rank=core_rank,
            open_access_only=oa,
            work_type=work_type,
            min_citations=_parse_optional_int(min_citations),
            scopus_active_only=scopus_active,
            sort_by=resolved_sort,
            page=page,
        )
    )


@app.get("/papers/{slug}", response_class=HTMLResponse)
@app.get("/directory/paper/{slug}", response_class=HTMLResponse)
def public_paper_by_slug(slug: str, request: Request):
    page = render_paper_detail_html(str(request.base_url), slug=slug)
    if page is None:
        raise HTTPException(status_code=404, detail="Paper not found in directory")
    return HTMLResponse(page)


@app.get("/topics", response_class=HTMLResponse)
def public_topics_index(request: Request):
    return HTMLResponse(render_topics_index_html(str(request.base_url)))


@app.get("/topics/{slug}", response_class=HTMLResponse)
@app.get("/directory/category/{slug}", response_class=HTMLResponse)
def public_topic_detail(slug: str, request: Request):
    page = render_category_page_html(slug, str(request.base_url))
    if page is None:
        raise HTTPException(status_code=404, detail="Research category not found")
    return HTMLResponse(page)


@app.get("/journals", response_class=HTMLResponse)
def public_journals_directory(
    request: Request,
    q: str = Query(""),
    quartile: str = Query(""),
    area: str = Query(""),
    oa: bool = Query(False),
    page: int = Query(1, ge=1, le=200),
):
    return HTMLResponse(
        render_journals_directory_html(
            str(request.base_url),
            query=q,
            quartile=quartile,
            area=area,
            open_access_only=oa,
            page=page,
        )
    )


@app.get("/journals/{slug}", response_class=HTMLResponse)
def public_journal_profile(slug: str, request: Request):
    page = render_journal_profile_html(slug, str(request.base_url))
    if page is None:
        raise HTTPException(status_code=404, detail="Journal profile not found")
    return HTMLResponse(page)


@app.get("/conferences", response_class=HTMLResponse)
def public_conferences_directory(
    request: Request,
    q: str = Query(""),
    rank: str = Query(""),
    page: int = Query(1, ge=1, le=200),
):
    return HTMLResponse(render_conferences_directory_html(str(request.base_url), query=q, rank=rank, page=page))


@app.get("/collections", response_class=HTMLResponse)
def public_collections_index(request: Request):
    return HTMLResponse(render_collections_index_html(str(request.base_url)))


@app.get("/collections/{slug}", response_class=HTMLResponse)
@app.get("/directory/collection/{slug}", response_class=HTMLResponse)
def public_collection_detail(slug: str, request: Request):
    page = render_collection_page_html(slug, str(request.base_url))
    if page is None:
        raise HTTPException(status_code=404, detail="Curated collection not found")
    return HTMLResponse(page)


@app.get("/directory", response_class=HTMLResponse)
def directory_home(request: Request, q: str = Query("")):
    return HTMLResponse(render_directory_home_html(str(request.base_url), query=q))


@app.get("/directory/paper", response_class=HTMLResponse)
def directory_paper_by_doi(request: Request, doi: str = Query(...)):
    page = render_paper_detail_html(str(request.base_url), doi=doi)
    if page is None:
        raise HTTPException(status_code=404, detail="Paper metadata not found")
    return HTMLResponse(page)


@app.get("/sitemap.xml")
def sitemap_xml(request: Request):
    xml = render_sitemap_xml(str(request.base_url))
    return Response(content=xml, media_type="application/xml")


@app.get("/robots.txt")
def robots_txt(request: Request):
    base = str(request.base_url).rstrip("/")
    txt = (
        "User-agent: *\n"
        "Allow: /landing.html\n"
        "Allow: /papers\n"
        "Allow: /topics\n"
        "Allow: /journals\n"
        "Allow: /conferences\n"
        "Allow: /collections\n"
        "Disallow: /api/\n"
        "Disallow: /exports/\n"
        "Disallow: /?\n"
        f"Sitemap: {base}/sitemap.xml\n"
    )
    return PlainTextResponse(txt, media_type="text/plain")


# Serve frontend static files
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
