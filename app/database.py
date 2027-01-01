import csv
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

from .config import BASE_DIR, load_config

DB_PATH = BASE_DIR / "reflow.db"
EXPORTS_DIR = BASE_DIR / "exports"

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

_DB_INIT_LOCK = threading.Lock()
_INITIALIZED_TARGET: Optional[tuple] = None


def _get_database_url() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


def is_postgres() -> bool:
    url = _get_database_url()
    return bool(url.startswith("postgresql://") and psycopg is not None)


def _current_db_target() -> tuple:
    return (is_postgres(), _get_database_url() if is_postgres() else str(DB_PATH))


def _raw_db_connection():
    if is_postgres():
        return psycopg.connect(_get_database_url(), row_factory=dict_row, connect_timeout=10)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_db_initialized():
    global _INITIALIZED_TARGET
    target = _current_db_target()
    if _INITIALIZED_TARGET == target:
        return
    with _DB_INIT_LOCK:
        target = _current_db_target()
        if _INITIALIZED_TARGET != target:
            init_db()


def get_db_connection():
    ensure_db_initialized()
    return _raw_db_connection()


def _sql(query: str) -> str:
    return query.replace("?", "%s") if is_postgres() else query


def _fetchone(conn, query: str, params: tuple = ()) -> Optional[dict]:
    cur = conn.execute(_sql(query), params)
    row = cur.fetchone()
    return dict(row) if row else None


def _fetchall(conn, query: str, params: tuple = ()) -> list[dict]:
    cur = conn.execute(_sql(query), params)
    return [dict(r) for r in cur.fetchall()]


def init_db():
    global _INITIALIZED_TARGET
    conn = _raw_db_connection()
    pg = is_postgres()
    id_col = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS users (
            id {id_col},
            email TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            plan TEXT DEFAULT 'free',
            subscription_status TEXT DEFAULT 'active',
            billing_period TEXT DEFAULT 'monthly',
            renewal_date TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    if pg:
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS plan TEXT DEFAULT 'free'")
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_status TEXT DEFAULT 'active'")
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS billing_period TEXT DEFAULT 'monthly'")
        conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS renewal_date TEXT DEFAULT ''")
    else:
        u_cols = {row["name"] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "plan" not in u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN plan TEXT DEFAULT 'free'")
        if "subscription_status" not in u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN subscription_status TEXT DEFAULT 'active'")
        if "billing_period" not in u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN billing_period TEXT DEFAULT 'monthly'")
        if "renewal_date" not in u_cols:
            conn.execute("ALTER TABLE users ADD COLUMN renewal_date TEXT DEFAULT ''")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS review_groups (
            id {id_col},
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            is_archived INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    if pg:
        conn.execute("ALTER TABLE review_groups ADD COLUMN IF NOT EXISTS is_archived INTEGER DEFAULT 0")
    else:
        rg_cols = {row["name"] for row in conn.execute("PRAGMA table_info(review_groups)").fetchall()}
        if "is_archived" not in rg_cols:
            conn.execute("ALTER TABLE review_groups ADD COLUMN is_archived INTEGER DEFAULT 0")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_review_groups_user_id ON review_groups(user_id)")
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS papers (
            id {id_col},
            user_id INTEGER,
            group_id INTEGER,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            journal TEXT NOT NULL,
            year TEXT NOT NULL,
            doi TEXT,
            canonical_paper_key TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            methodology TEXT,
            result TEXT,
            limitations TEXT,
            relevance TEXT,
            scopus_status TEXT,
            scopus_citescore DOUBLE PRECISION,
            wos_status TEXT,
            wos_impact_factor DOUBLE PRECISION,
            scimago_quartile TEXT,
            scimago_h_index INTEGER,
            credibility_score TEXT,
            evaluation_report TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    if pg:
        conn.execute("ALTER TABLE papers ADD COLUMN IF NOT EXISTS user_id INTEGER")
        conn.execute("ALTER TABLE papers ADD COLUMN IF NOT EXISTS group_id INTEGER")
        conn.execute("ALTER TABLE papers ADD COLUMN IF NOT EXISTS canonical_paper_key TEXT DEFAULT ''")
        conn.execute("ALTER TABLE papers ADD COLUMN IF NOT EXISTS tags TEXT DEFAULT ''")
        conn.execute("ALTER TABLE papers ADD COLUMN IF NOT EXISTS notes TEXT DEFAULT ''")
    else:
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(papers)").fetchall()}
        if "user_id" not in cols:
            conn.execute("ALTER TABLE papers ADD COLUMN user_id INTEGER")
        if "group_id" not in cols:
            conn.execute("ALTER TABLE papers ADD COLUMN group_id INTEGER")
        if "canonical_paper_key" not in cols:
            conn.execute("ALTER TABLE papers ADD COLUMN canonical_paper_key TEXT DEFAULT ''")
        if "tags" not in cols:
            conn.execute("ALTER TABLE papers ADD COLUMN tags TEXT DEFAULT ''")
        if "notes" not in cols:
            conn.execute("ALTER TABLE papers ADD COLUMN notes TEXT DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_papers_user_id ON papers(user_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_papers_group_id ON papers(group_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_papers_user_group_id ON papers(user_id, group_id, id DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_papers_user_canonical ON papers(user_id, canonical_paper_key)")

    # Configurable subscription plans, subscriptions, usage & payment idempotency
    conn.execute("""
        CREATE TABLE IF NOT EXISTS subscription_plans (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            price_inr INTEGER NOT NULL,
            currency TEXT DEFAULT 'INR',
            billing_interval TEXT DEFAULT 'monthly',
            limits_json TEXT NOT NULL,
            features_json TEXT NOT NULL,
            is_active INTEGER DEFAULT 1,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS subscriptions (
            id {id_col},
            user_id INTEGER NOT NULL UNIQUE,
            plan_id TEXT NOT NULL DEFAULT 'free',
            status TEXT NOT NULL DEFAULT 'active',
            billing_period TEXT NOT NULL DEFAULT 'monthly',
            provider TEXT NOT NULL DEFAULT 'mock',
            provider_subscription_id TEXT DEFAULT '',
            current_period_start TEXT NOT NULL,
            current_period_end TEXT NOT NULL,
            cancel_at_period_end INTEGER DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id)")
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS usage_records (
            id {id_col},
            user_id INTEGER NOT NULL,
            period_key TEXT NOT NULL,
            extractions_used INTEGER DEFAULT 0,
            analyses_used INTEGER DEFAULT 0,
            comparisons_used INTEGER DEFAULT 0,
            ai_tokens_used INTEGER DEFAULT 0,
            estimated_cost_usd DOUBLE PRECISION DEFAULT 0.0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, period_key)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_records_user_period ON usage_records(user_id, period_key)")
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS usage_events (
            id {id_col},
            user_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            period_key TEXT NOT NULL,
            delta INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, action, idempotency_key)
        )
    """)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS payment_events (
            id {id_col},
            event_id TEXT NOT NULL UNIQUE,
            user_id INTEGER,
            provider TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'processed',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Global deduplicated public metadata cache, extraction cache, and rate limiting
    conn.execute("""
        CREATE TABLE IF NOT EXISTS public_papers_cache (
            canonical_key TEXT PRIMARY KEY,
            slug TEXT,
            doi TEXT,
            title TEXT NOT NULL,
            topic_slug TEXT DEFAULT '',
            collection_slug TEXT DEFAULT '',
            metadata_json TEXT NOT NULL,
            cached_at DOUBLE PRECISION NOT NULL,
            ttl_seconds INTEGER DEFAULT 86400
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_public_papers_doi ON public_papers_cache(doi)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_public_papers_slug ON public_papers_cache(slug)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS extraction_cache (
            content_hash TEXT PRIMARY KEY,
            extractor_mode TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at DOUBLE PRECISION NOT NULL
        )
    """)
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS rate_limit_events (
            id {id_col},
            rate_key TEXT NOT NULL,
            created_at DOUBLE PRECISION NOT NULL
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rate_limit_key_time ON rate_limit_events(rate_key, created_at)")

    conn.commit()
    conn.close()
    _INITIALIZED_TARGET = _current_db_target()
    seed_default_plans_if_missing()


def get_meta_value(key: str) -> Optional[str]:
    conn = get_db_connection()
    row = _fetchone(conn, "SELECT value FROM app_meta WHERE key = ?", (key,))
    conn.close()
    return row["value"] if row else None


def set_meta_value(key: str, value: str):
    conn = get_db_connection()
    conn.execute(
        _sql("""
            INSERT INTO app_meta (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
        """),
        (key, value),
    )
    conn.commit()
    conn.close()


def create_user(email: str, name: str, password_hash: str) -> dict:
    conn = get_db_connection()
    clean_email = email.strip().lower()
    clean_name = name.strip()
    if is_postgres():
        row = _fetchone(
            conn,
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?) RETURNING id",
            (clean_email, clean_name, password_hash),
        )
        user_id = row["id"]
    else:
        cur = conn.execute(
            "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
            (clean_email, clean_name, password_hash),
        )
        user_id = cur.lastrowid
    conn.commit()
    conn.close()
    return get_user_by_id(user_id)


def get_user_by_email(email: str) -> Optional[dict]:
    conn = get_db_connection()
    row = _fetchone(
        conn,
        """
        SELECT id, email, name, password_hash,
               COALESCE(plan, 'free') AS plan,
               COALESCE(subscription_status, 'active') AS subscription_status,
               COALESCE(billing_period, 'monthly') AS billing_period,
               COALESCE(renewal_date, '') AS renewal_date,
               created_at
        FROM users WHERE email = ?
        """,
        (email.strip().lower(),),
    )
    conn.close()
    return row


def get_user_by_id(user_id: int) -> Optional[dict]:
    conn = get_db_connection()
    row = _fetchone(
        conn,
        """
        SELECT id, email, name,
               COALESCE(plan, 'free') AS plan,
               COALESCE(subscription_status, 'active') AS subscription_status,
               COALESCE(billing_period, 'monthly') AS billing_period,
               COALESCE(renewal_date, '') AS renewal_date,
               created_at
        FROM users WHERE id = ?
        """,
        (user_id,),
    )
    conn.close()
    return row


def update_user_plan(
    user_id: int,
    plan: str,
    status: str = "active",
    billing_period: str = "monthly",
    renewal_date: str = "",
) -> Optional[dict]:
    clean_plan = str(plan or "free").strip().lower()
    if clean_plan == "pro":
        clean_plan = "researcher"
    if clean_plan not in ("free", "student", "researcher"):
        clean_plan = "free"
    conn = get_db_connection()
    conn.execute(
        _sql(
            "UPDATE users SET plan = ?, subscription_status = ?, billing_period = ?, renewal_date = ? WHERE id = ?"
        ),
        (clean_plan, status, billing_period, renewal_date, user_id),
    )
    conn.commit()
    conn.close()
    return get_user_by_id(user_id)


def delete_user_account(user_id: int) -> bool:
    conn = get_db_connection()
    conn.execute(_sql("DELETE FROM papers WHERE user_id = ?"), (user_id,))
    conn.execute(_sql("DELETE FROM review_groups WHERE user_id = ?"), (user_id,))
    conn.execute(_sql("DELETE FROM subscriptions WHERE user_id = ?"), (user_id,))
    conn.execute(_sql("DELETE FROM usage_records WHERE user_id = ?"), (user_id,))
    conn.execute(_sql("DELETE FROM usage_events WHERE user_id = ?"), (user_id,))
    cur = conn.execute(_sql("DELETE FROM users WHERE id = ?"), (user_id,))
    deleted = cur.rowcount > 0
    conn.commit()
    conn.close()
    if deleted and EXPORTS_DIR.exists():
        for path in EXPORTS_DIR.glob(f"user_{user_id}_*"):
            try:
                path.unlink()
            except OSError:
                pass
    return deleted


def get_user_workspace_usage(user_id: int) -> dict:
    conn = get_db_connection()
    g_row = _fetchone(
        conn,
        "SELECT COUNT(*) AS c FROM review_groups WHERE user_id = ? AND COALESCE(is_archived, 0) = 0",
        (user_id,),
    )
    p_row = _fetchone(conn, "SELECT COUNT(*) AS c FROM papers WHERE user_id = ?", (user_id,))
    conn.close()
    return {
        "projects_used": int(g_row["c"]) if g_row else 0,
        "papers_used": int(p_row["c"]) if p_row else 0,
    }


def _validate_group_ownership(conn, group_id: Optional[int], user_id: Optional[int]) -> Optional[int]:
    if group_id is None:
        return None
    if user_id is None:
        row = _fetchone(conn, "SELECT id FROM review_groups WHERE id = ?", (group_id,))
    else:
        row = _fetchone(
            conn,
            "SELECT id FROM review_groups WHERE id = ? AND user_id = ?",
            (group_id, user_id),
        )
    if not row:
        raise ValueError("Selected research group was not found.")
    return int(row["id"])


def create_group(user_id: int, name: str, description: str = "") -> dict:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Group name cannot be empty.")
    clean_desc = (description or "").strip()

    conn = get_db_connection()
    existing = _fetchone(
        conn,
        "SELECT id FROM review_groups WHERE user_id = ? AND LOWER(name) = LOWER(?)",
        (user_id, clean_name),
    )
    if existing:
        conn.close()
        raise ValueError(f"A research group named '{clean_name}' already exists.")

    if is_postgres():
        row = _fetchone(
            conn,
            "INSERT INTO review_groups (user_id, name, description) VALUES (?, ?, ?) RETURNING id",
            (user_id, clean_name, clean_desc),
        )
        group_id = row["id"]
    else:
        cur = conn.execute(
            "INSERT INTO review_groups (user_id, name, description) VALUES (?, ?, ?)",
            (user_id, clean_name, clean_desc),
        )
        group_id = cur.lastrowid
    conn.commit()
    conn.close()
    return get_group(group_id, user_id=user_id)


def get_group(group_id: int, user_id: Optional[int] = None) -> Optional[dict]:
    conn = get_db_connection()
    if user_id is not None:
        row = _fetchone(
            conn,
            """
            SELECT g.id, g.user_id, g.name, g.description, COALESCE(g.is_archived, 0) AS is_archived,
                   g.created_at, COUNT(p.id) AS paper_count
            FROM review_groups g
            LEFT JOIN papers p ON p.group_id = g.id AND p.user_id = g.user_id
            WHERE g.id = ? AND g.user_id = ?
            GROUP BY g.id, g.user_id, g.name, g.description, g.is_archived, g.created_at
            """,
            (group_id, user_id),
        )
    else:
        row = _fetchone(
            conn,
            """
            SELECT g.id, g.user_id, g.name, g.description, COALESCE(g.is_archived, 0) AS is_archived,
                   g.created_at, COUNT(p.id) AS paper_count
            FROM review_groups g
            LEFT JOIN papers p ON p.group_id = g.id
            WHERE g.id = ?
            GROUP BY g.id, g.user_id, g.name, g.description, g.is_archived, g.created_at
            """,
            (group_id,),
        )
    conn.close()
    if row:
        row["is_archived"] = bool(row.get("is_archived"))
    return row


def get_groups(user_id: int, include_archived: bool = False) -> list[dict]:
    conn = get_db_connection()
    arch_clause = "" if include_archived else "AND COALESCE(g.is_archived, 0) = 0"
    rows = _fetchall(
        conn,
        f"""
        SELECT g.id, g.user_id, g.name, g.description, COALESCE(g.is_archived, 0) AS is_archived,
               g.created_at, COUNT(p.id) AS paper_count
        FROM review_groups g
        LEFT JOIN papers p ON p.group_id = g.id AND p.user_id = g.user_id
        WHERE g.user_id = ? {arch_clause}
        GROUP BY g.id, g.user_id, g.name, g.description, g.is_archived, g.created_at
        ORDER BY COALESCE(g.is_archived, 0) ASC, LOWER(g.name) ASC, g.id ASC
        """,
        (user_id,),
    )
    conn.close()
    for r in rows:
        r["is_archived"] = bool(r.get("is_archived"))
    return rows


def archive_group(group_id: int, user_id: int, archived: bool = True) -> Optional[dict]:
    conn = get_db_connection()
    cur = conn.execute(
        _sql("UPDATE review_groups SET is_archived = ? WHERE id = ? AND user_id = ?"),
        (1 if archived else 0, group_id, user_id),
    )
    conn.commit()
    changed = cur.rowcount > 0
    conn.close()
    return get_group(group_id, user_id=user_id) if changed else None


def get_group_counts(user_id: int) -> dict:
    conn = get_db_connection()
    row = _fetchone(
        conn,
        """
        SELECT
            COUNT(p.id) AS total_count,
            COALESCE(SUM(CASE WHEN p.group_id IS NULL OR g.id IS NULL THEN 1 ELSE 0 END), 0) AS ungrouped_count
        FROM papers p
        LEFT JOIN review_groups g ON p.group_id = g.id AND g.user_id = p.user_id
        WHERE p.user_id = ?
        """,
        (user_id,),
    )
    conn.close()
    return {
        "total_count": int(row["total_count"]) if row else 0,
        "ungrouped_count": int(row["ungrouped_count"]) if row else 0,
    }


def update_group(
    group_id: int,
    user_id: int,
    name: Optional[str] = None,
    description: Optional[str] = None,
) -> Optional[dict]:
    conn = get_db_connection()
    existing = _fetchone(
        conn,
        "SELECT id, name, description FROM review_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    )
    if not existing:
        conn.close()
        return None

    set_clauses = []
    values = []
    if name is not None:
        clean_name = name.strip()
        if not clean_name:
            conn.close()
            raise ValueError("Group name cannot be empty.")
        dup = _fetchone(
            conn,
            "SELECT id FROM review_groups WHERE user_id = ? AND LOWER(name) = LOWER(?) AND id != ?",
            (user_id, clean_name, group_id),
        )
        if dup:
            conn.close()
            raise ValueError(f"A research group named '{clean_name}' already exists.")
        set_clauses.append("name = ?")
        values.append(clean_name)

    if description is not None:
        set_clauses.append("description = ?")
        values.append(description.strip())

    if set_clauses:
        values.extend([group_id, user_id])
        conn.execute(
            _sql(f"UPDATE review_groups SET {', '.join(set_clauses)} WHERE id = ? AND user_id = ?"),
            tuple(values),
        )
        conn.commit()
    conn.close()
    if set_clauses and name is not None:
        sync_exports(user_id=user_id)
    return get_group(group_id, user_id=user_id)


def delete_group(group_id: int, user_id: int) -> bool:
    conn = get_db_connection()
    existing = _fetchone(
        conn,
        "SELECT id FROM review_groups WHERE id = ? AND user_id = ?",
        (group_id, user_id),
    )
    if not existing:
        conn.close()
        return False

    upd_cur = conn.execute(
        _sql("UPDATE papers SET group_id = NULL WHERE group_id = ? AND user_id = ?"),
        (group_id, user_id),
    )
    moved_papers = upd_cur.rowcount > 0
    cur = conn.execute(
        _sql("DELETE FROM review_groups WHERE id = ? AND user_id = ?"),
        (group_id, user_id),
    )
    deleted = cur.rowcount > 0
    conn.commit()
    conn.close()
    if deleted and moved_papers:
        sync_exports(user_id=user_id)
    return deleted


def compute_canonical_paper_key(doi: str = "", title: str = "", year: str = "") -> str:
    clean_doi = (doi or "").strip().lower()
    doi_m = re.search(r"10\.\d{4,9}/[-._;()/:a-z0-9]+", clean_doi)
    if doi_m:
        return f"doi:{doi_m.group(0).rstrip('.,;')}"
    norm_title = re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()
    if not norm_title:
        return ""
    norm_year = re.sub(r"[^0-9]", "", str(year or ""))[:4]
    digest = hashlib.sha1(f"{norm_title}|{norm_year}".encode("utf-8")).hexdigest()[:20]
    return f"title:{digest}"


def find_duplicate_papers(
    user_id: int,
    doi: str = "",
    title: str = "",
    year: str = "",
    exclude_paper_id: Optional[int] = None,
) -> list[dict]:
    key = compute_canonical_paper_key(doi=doi, title=title, year=year)
    if not key:
        return []
    conn = get_db_connection()
    params = [user_id, key]
    exclude_clause = ""
    if exclude_paper_id is not None:
        exclude_clause = "AND p.id != ?"
        params.append(exclude_paper_id)
    rows = _fetchall(
        conn,
        f"""
        SELECT p.id, p.title, p.author, p.journal, p.year, p.doi, p.group_id, g.name AS group_name
        FROM papers p
        LEFT JOIN review_groups g ON p.group_id = g.id AND g.user_id = p.user_id
        WHERE p.user_id = ? AND p.canonical_paper_key = ? {exclude_clause}
        ORDER BY p.id DESC
        """,
        tuple(params),
    )
    if not rows and key.startswith("doi:"):
        doi_val = key[4:]
        params2 = [user_id, doi_val]
        if exclude_paper_id is not None:
            params2.append(exclude_paper_id)
        rows = _fetchall(
            conn,
            f"""
            SELECT p.id, p.title, p.author, p.journal, p.year, p.doi, p.group_id, g.name AS group_name
            FROM papers p
            LEFT JOIN review_groups g ON p.group_id = g.id AND g.user_id = p.user_id
            WHERE p.user_id = ? AND LOWER(COALESCE(p.doi, '')) = ? {exclude_clause}
            ORDER BY p.id DESC
            """,
            tuple(params2),
        )
    conn.close()
    return rows


def add_paper(paper: dict, user_id: Optional[int] = None) -> int:
    conn = get_db_connection()
    try:
        validated_group_id = _validate_group_ownership(conn, paper.get("group_id"), user_id)
    except Exception:
        conn.close()
        raise

    title_val = paper.get("title", "").strip()
    year_val = str(paper.get("year", "")).strip()
    doi_val = paper.get("doi", "").strip()
    canon_key = compute_canonical_paper_key(doi=doi_val, title=title_val, year=year_val)

    params = (
        user_id,
        validated_group_id,
        title_val,
        paper.get("author", "").strip(),
        paper.get("journal", "").strip(),
        year_val,
        doi_val,
        canon_key,
        (paper.get("tags") or "").strip(),
        (paper.get("notes") or "").strip(),
        paper.get("methodology", "").strip(),
        paper.get("result", "").strip(),
        paper.get("limitations", "").strip(),
        paper.get("relevance", "").strip(),
        paper.get("scopus_status", "Unknown"),
        paper.get("scopus_citescore"),
        paper.get("wos_status", "Unknown"),
        paper.get("wos_impact_factor"),
        paper.get("scimago_quartile", "Unknown"),
        paper.get("scimago_h_index"),
        paper.get("credibility_score", "Unverified"),
        json.dumps(paper.get("evaluation_report", {}))
        if isinstance(paper.get("evaluation_report"), dict)
        else str(paper.get("evaluation_report", "")),
    )
    insert_sql = """
        INSERT INTO papers (
            user_id, group_id, title, author, journal, year, doi, canonical_paper_key, tags, notes,
            methodology, result, limitations, relevance,
            scopus_status, scopus_citescore, wos_status, wos_impact_factor,
            scimago_quartile, scimago_h_index, credibility_score, evaluation_report
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    if is_postgres():
        row = _fetchone(conn, insert_sql + " RETURNING id", params)
        paper_id = row["id"]
    else:
        cur = conn.execute(insert_sql, params)
        paper_id = cur.lastrowid
    conn.commit()
    conn.close()
    sync_exports(user_id=user_id)
    return paper_id


def get_papers(
    search: str = None,
    user_id: Optional[int] = None,
    group_id: Optional[int] = None,
    ungrouped: bool = False,
    tag: Optional[str] = None,
    quartile: Optional[str] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    sort_by: str = "newest",
) -> list:
    conn = get_db_connection()
    clauses = []
    params = []
    like_op = "ILIKE" if is_postgres() else "LIKE"
    if user_id is not None:
        clauses.append("p.user_id = ?")
        params.append(user_id)
    if ungrouped:
        clauses.append("(p.group_id IS NULL OR g.id IS NULL)")
    elif group_id is not None:
        clauses.append("p.group_id = ?")
        params.append(group_id)
    if tag:
        clauses.append(f"COALESCE(p.tags, '') {like_op} ?")
        params.append(f"%{tag.strip()}%")
    if quartile and quartile != "all":
        clauses.append("p.scimago_quartile = ?")
        params.append(quartile)
    if search:
        tokens = [t for t in search.strip().split() if t][:6]
        for tok in tokens:
            pat = f"%{tok}%"
            clauses.append(
                f"(p.title {like_op} ? OR p.author {like_op} ? OR p.journal {like_op} ? "
                f"OR p.methodology {like_op} ? OR p.result {like_op} ? OR p.relevance {like_op} ? "
                f"OR COALESCE(p.tags, '') {like_op} ? OR COALESCE(p.notes, '') {like_op} ? "
                f"OR COALESCE(g.name, '') {like_op} ?)"
            )
            params.extend([pat] * 9)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_map = {
        "newest": "p.id DESC",
        "oldest": "p.id ASC",
        "year_desc": "p.year DESC, p.id DESC",
        "title": "LOWER(p.title) ASC, p.id DESC",
    }
    order_sql = order_map.get(sort_by, "p.id DESC")
    rows = _fetchall(
        conn,
        f"""
        SELECT p.*, g.name AS group_name
        FROM papers p
        LEFT JOIN review_groups g ON p.group_id = g.id AND g.user_id = p.user_id
        {where_sql}
        ORDER BY {order_sql}
        """,
        tuple(params),
    )
    conn.close()

    filtered = []
    for item in rows:
        if year_from or year_to:
            try:
                yr_int = int(re.sub(r"[^0-9]", "", str(item.get("year") or ""))[:4] or 0)
            except (TypeError, ValueError):
                yr_int = 0
            if year_from and yr_int < year_from:
                continue
            if year_to and yr_int > year_to:
                continue
        if item.get("evaluation_report"):
            try:
                item["evaluation_report"] = json.loads(item["evaluation_report"])
            except Exception:
                pass
        filtered.append(item)
    return filtered


def get_paper(paper_id: int, user_id: Optional[int] = None):
    conn = get_db_connection()
    base_sql = """
        SELECT p.*, g.name AS group_name
        FROM papers p
        LEFT JOIN review_groups g ON p.group_id = g.id AND g.user_id = p.user_id
    """
    if user_id is not None:
        item = _fetchone(conn, base_sql + " WHERE p.id = ? AND p.user_id = ?", (paper_id, user_id))
    else:
        item = _fetchone(conn, base_sql + " WHERE p.id = ?", (paper_id,))
    conn.close()
    if not item:
        return None
    if item.get("evaluation_report"):
        try:
            item["evaluation_report"] = json.loads(item["evaluation_report"])
        except Exception:
            pass
    return item


def update_paper(paper_id: int, updates: dict, user_id: Optional[int] = None) -> bool:
    allowed_fields = [
        "group_id", "title", "author", "journal", "year", "doi",
        "tags", "notes", "methodology", "result", "limitations", "relevance",
        "scopus_status", "scopus_citescore", "wos_status", "wos_impact_factor",
        "scimago_quartile", "scimago_h_index", "credibility_score", "evaluation_report",
    ]
    conn = get_db_connection()
    if "group_id" in updates:
        try:
            updates["group_id"] = _validate_group_ownership(conn, updates["group_id"], user_id)
        except Exception:
            conn.close()
            raise
    if any(k in updates for k in ("doi", "title", "year")):
        existing = _fetchone(
            conn,
            "SELECT doi, title, year FROM papers WHERE id = ?" + (" AND user_id = ?" if user_id is not None else ""),
            (paper_id, user_id) if user_id is not None else (paper_id,),
        )
        if existing:
            updates["canonical_paper_key"] = compute_canonical_paper_key(
                doi=updates.get("doi", existing.get("doi") or ""),
                title=updates.get("title", existing.get("title") or ""),
                year=updates.get("year", existing.get("year") or ""),
            )
            allowed_fields.append("canonical_paper_key")

    set_clauses = []
    values = []
    for key, val in updates.items():
        if key in allowed_fields:
            set_clauses.append(f"{key} = ?")
            if key == "evaluation_report" and isinstance(val, dict):
                values.append(json.dumps(val))
            else:
                values.append(val)
    if not set_clauses:
        conn.close()
        return False
    values.append(paper_id)

    if user_id is not None:
        values.append(user_id)
        cur = conn.execute(
            _sql(f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = ? AND user_id = ?"),
            tuple(values),
        )
    else:
        cur = conn.execute(
            _sql(f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = ?"),
            tuple(values),
        )
    changed = cur.rowcount > 0
    conn.commit()
    conn.close()
    if changed:
        sync_exports(user_id=user_id)
    return changed


def delete_paper(paper_id: int, user_id: Optional[int] = None) -> bool:
    conn = get_db_connection()
    if user_id is not None:
        cur = conn.execute(_sql("DELETE FROM papers WHERE id = ? AND user_id = ?"), (paper_id, user_id))
    else:
        cur = conn.execute(_sql("DELETE FROM papers WHERE id = ?"), (paper_id,))
    deleted = cur.rowcount > 0
    conn.commit()
    conn.close()
    if deleted:
        sync_exports(user_id=user_id)
    return deleted


TABLE_COLUMNS = [
    "Title", "Author", "Journal", "Year", "Doi",
    "Methodology", "Result", "Limitations", "Relevance",
]


def _resolve_export_group_label(
    papers: list[dict],
    user_id: Optional[int],
    group_id: Optional[int],
    ungrouped: bool,
) -> str:
    if ungrouped:
        return "Ungrouped"
    if group_id is not None:
        grp = get_group(group_id, user_id=user_id)
        return grp["name"] if grp else f"Group {group_id}"
    seen = []
    for p in reversed(papers):
        label = (p.get("group_name") or "Ungrouped").strip()
        if label not in seen:
            seen.append(label)
    if not seen:
        return "All Topics"
    return f"All Topics ({', '.join(seen)})"


def _user_export_path(
    fmt: str,
    user_id: Optional[int],
    cfg: dict,
    group_id: Optional[int] = None,
    ungrouped: bool = False,
) -> Path:
    suffix = ""
    if ungrouped:
        suffix = "_ungrouped"
    elif group_id is not None:
        suffix = f"_group_{group_id}"

    if user_id is not None:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        return EXPORTS_DIR / f"user_{user_id}_literature_review{suffix}.{fmt}"
    default_name = f"literature_review{suffix}.{fmt}"
    if not suffix:
        cfg_key = "export_csv_path" if fmt == "csv" else "export_xlsx_path"
        return Path(cfg.get(cfg_key, BASE_DIR / default_name))
    return BASE_DIR / default_name


def export_to_csv(
    filepath: str = None,
    user_id: Optional[int] = None,
    group_id: Optional[int] = None,
    ungrouped: bool = False,
    papers: Optional[list] = None,
    cfg: Optional[dict] = None,
) -> str:
    cfg = cfg or load_config()
    target_path = Path(filepath) if filepath else _user_export_path("csv", user_id, cfg, group_id=group_id, ungrouped=ungrouped)
    if papers is None:
        papers = get_papers(user_id=user_id, group_id=group_id, ungrouped=ungrouped)
    group_label = _resolve_export_group_label(papers, user_id=user_id, group_id=group_id, ungrouped=ungrouped)

    with open(target_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Topic Group", group_label])
        writer.writerow([])
        writer.writerow(TABLE_COLUMNS)
        for p in reversed(papers):
            writer.writerow([
                p.get("title", ""),
                p.get("author", ""),
                p.get("journal", ""),
                p.get("year", ""),
                p.get("doi", ""),
                p.get("methodology", ""),
                p.get("result", ""),
                p.get("limitations", ""),
                p.get("relevance", ""),
            ])
    return str(target_path)


def export_to_excel(
    filepath: str = None,
    user_id: Optional[int] = None,
    group_id: Optional[int] = None,
    ungrouped: bool = False,
    papers: Optional[list] = None,
    cfg: Optional[dict] = None,
) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    cfg = cfg or load_config()
    target_path = Path(filepath) if filepath else _user_export_path("xlsx", user_id, cfg, group_id=group_id, ungrouped=ungrouped)
    if papers is None:
        papers = get_papers(user_id=user_id, group_id=group_id, ungrouped=ungrouped)
    group_label = _resolve_export_group_label(papers, user_id=user_id, group_id=group_id, ungrouped=ungrouped)

    wb = Workbook()
    ws = wb.active
    ws.title = "Literature Review"

    group_label_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    group_value_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    group_label_font = Font(name="Calibri", size=11, bold=True, color="1E293B")
    group_value_font = Font(name="Calibri", size=11, bold=True, color="0F172A")

    header_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    data_font = Font(name="Calibri", size=10)
    border_thin = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    ws.cell(row=1, column=1, value="Topic Group")
    ws.cell(row=1, column=2, value=group_label)
    ws.merge_cells(start_row=1, start_column=2, end_row=1, end_column=len(TABLE_COLUMNS))
    ws.cell(row=1, column=1).fill = group_label_fill
    ws.cell(row=1, column=1).font = group_label_font
    ws.cell(row=1, column=1).alignment = Alignment(horizontal="left", vertical="center")
    ws.cell(row=1, column=1).border = border_thin
    for col_num in range(2, len(TABLE_COLUMNS) + 1):
        c = ws.cell(row=1, column=col_num)
        c.fill = group_value_fill
        c.font = group_value_font
        c.alignment = Alignment(horizontal="left", vertical="center")
        c.border = border_thin
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 8

    header_row = 3
    for col_num, col_name in enumerate(TABLE_COLUMNS, start=1):
        cell = ws.cell(row=header_row, column=col_num, value=col_name)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border_thin
    ws.row_dimensions[header_row].height = 26

    for row_idx, p in enumerate(reversed(papers), start=header_row + 1):
        row_data = [
            p.get("title", ""),
            p.get("author", ""),
            p.get("journal", ""),
            p.get("year", ""),
            p.get("doi", ""),
            p.get("methodology", ""),
            p.get("result", ""),
            p.get("limitations", ""),
            p.get("relevance", ""),
        ]
        for col_num, val in enumerate(row_data, start=1):
            cell = ws.cell(row=row_idx, column=col_num, value=val)
            cell.font = data_font
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = border_thin

    column_widths = {
        "A": 32, "B": 22, "C": 24, "D": 10, "E": 22,
        "F": 35, "G": 35, "H": 30, "I": 30,
    }
    for col_letter, width in column_widths.items():
        ws.column_dimensions[col_letter].width = width

    wb.save(target_path)
    return str(target_path)


def export_to_markdown(
    user_id: Optional[int] = None,
    group_id: Optional[int] = None,
    ungrouped: bool = False,
) -> str:
    papers = get_papers(user_id=user_id, group_id=group_id, ungrouped=ungrouped)
    group_label = _resolve_export_group_label(papers, user_id=user_id, group_id=group_id, ungrouped=ungrouped)
    lines = [
        f"**Topic Group:** {group_label}",
        "",
        "| Title | Author | Journal | Year | Doi | Methodology | Result | Limitations | Relevance |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for p in reversed(papers):
        title = (p.get("title") or "").replace("|", "-").replace("\n", " ")
        author = (p.get("author") or "").replace("|", "-").replace("\n", " ")
        journal = (p.get("journal") or "").replace("|", "-").replace("\n", " ")
        year = str(p.get("year") or "").replace("|", "-")
        doi = (p.get("doi") or "").replace("|", "-")
        methodology = (p.get("methodology") or "").replace("|", "-").replace("\n", " ")
        result = (p.get("result") or "").replace("|", "-").replace("\n", " ")
        limitations = (p.get("limitations") or "").replace("|", "-").replace("\n", " ")
        relevance = (p.get("relevance") or "").replace("|", "-").replace("\n", " ")
        lines.append(
            f"| {title} | {author} | {journal} | {year} | {doi} | {methodology} | {result} | {limitations} | {relevance} |"
        )
    return "\n".join(lines)


def sync_exports(user_id: Optional[int] = None):
    cfg = load_config()
    need_csv = bool(cfg.get("auto_export_csv", True))
    need_xlsx = bool(cfg.get("auto_export_excel", True))
    if not need_csv and not need_xlsx:
        return
    papers = get_papers(user_id=user_id)
    if need_csv:
        export_to_csv(user_id=user_id, papers=papers, cfg=cfg)
    if need_xlsx:
        export_to_excel(user_id=user_id, papers=papers, cfg=cfg)


DEFAULT_PLAN_CATALOG = {
    "free": {
        "id": "free",
        "name": "Free",
        "price_inr": 0,
        "currency": "INR",
        "billing_interval": "monthly",
        "limits": {
            "max_projects": 3,
            "max_papers": 25,
            "max_extractions_per_month": 10,
            "max_analyses_per_month": 0,
            "allow_comparison": False,
            "allow_gap_identification": False,
            "allow_advanced_filters": False,
            "allow_exports": True,
            "priority_processing": False,
        },
        "features": [
            "Public research directory access",
            "Standard paper discovery & venue credibility check",
            "Up to 3 personal research projects",
            "Up to 25 saved papers in your literature matrix",
            "10 automated extractions / month",
        ],
    },
    "student": {
        "id": "student",
        "name": "Student",
        "price_inr": 199,
        "currency": "INR",
        "billing_interval": "monthly",
        "limits": {
            "max_projects": 15,
            "max_papers": 200,
            "max_extractions_per_month": 75,
            "max_analyses_per_month": 25,
            "allow_comparison": True,
            "allow_gap_identification": False,
            "allow_advanced_filters": True,
            "allow_exports": True,
            "priority_processing": False,
        },
        "features": [
            "Everything in Free",
            "Up to 15 personal research projects & 200 saved papers",
            "75 automated methodology & results extractions / month",
            "Side-by-side research paper comparison",
            "CSV, Excel & Markdown matrix exports",
            "Advanced filtering & tags within projects",
        ],
    },
    "researcher": {
        "id": "researcher",
        "name": "Researcher",
        "price_inr": 499,
        "currency": "INR",
        "billing_interval": "monthly",
        "limits": {
            "max_projects": None,
            "max_papers": None,
            "max_extractions_per_month": 400,
            "max_analyses_per_month": 150,
            "allow_comparison": True,
            "allow_gap_identification": True,
            "allow_advanced_filters": True,
            "allow_exports": True,
            "priority_processing": True,
        },
        "features": [
            "Everything in Student",
            "Unlimited research projects & paper storage",
            "400 automated extractions & 150 deep analyses / month",
            "Advanced multi-paper comparison",
            "Evidence-supported research gap identification",
            "Dataset & sample-size synthesis + priority processing",
        ],
    },
}


def seed_default_plans_if_missing():
    conn = _raw_db_connection()
    try:
        for plan_id, spec in DEFAULT_PLAN_CATALOG.items():
            existing = _fetchone(conn, "SELECT id FROM subscription_plans WHERE id = ?", (plan_id,))
            if not existing:
                conn.execute(
                    _sql("""
                        INSERT INTO subscription_plans
                        (id, name, price_inr, currency, billing_interval, limits_json, features_json, is_active)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                    """),
                    (
                        spec["id"],
                        spec["name"],
                        spec["price_inr"],
                        spec["currency"],
                        spec["billing_interval"],
                        json.dumps(spec["limits"]),
                        json.dumps(spec["features"]),
                    ),
                )
        conn.commit()
    finally:
        conn.close()


def get_cached_public_paper(doi: str = "", slug: str = "") -> Optional[dict]:
    now = time.time()
    conn = get_db_connection()
    row = None
    if doi:
        row = _fetchone(
            conn,
            "SELECT * FROM public_papers_cache WHERE LOWER(doi) = LOWER(?)",
            (doi.strip(),),
        )
    elif slug:
        row = _fetchone(
            conn,
            "SELECT * FROM public_papers_cache WHERE slug = ?",
            (slug.strip(),),
        )
    conn.close()
    if not row:
        return None
    if now - float(row.get("cached_at") or 0) > float(row.get("ttl_seconds") or 86400):
        return None
    try:
        return json.loads(row["metadata_json"])
    except Exception:
        return None


def set_cached_public_paper(paper: dict, ttl_seconds: int = 86400):
    doi = (paper.get("doi") or "").strip()
    slug = (paper.get("slug") or "").strip()
    title = (paper.get("title") or "").strip()
    if not title:
        return
    canon_key = compute_canonical_paper_key(doi=doi, title=title, year=str(paper.get("year") or ""))
    if not canon_key:
        return
    conn = get_db_connection()
    conn.execute(
        _sql("""
            INSERT INTO public_papers_cache
            (canonical_key, slug, doi, title, topic_slug, collection_slug, metadata_json, cached_at, ttl_seconds)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (canonical_key) DO UPDATE SET
                slug = excluded.slug,
                doi = excluded.doi,
                title = excluded.title,
                topic_slug = excluded.topic_slug,
                collection_slug = excluded.collection_slug,
                metadata_json = excluded.metadata_json,
                cached_at = excluded.cached_at,
                ttl_seconds = excluded.ttl_seconds
        """),
        (
            canon_key,
            slug,
            doi,
            title,
            (paper.get("topic_slug") or paper.get("category_slug") or "").strip(),
            (paper.get("collection_slug") or "").strip(),
            json.dumps(paper),
            time.time(),
            ttl_seconds,
        ),
    )
    conn.commit()
    conn.close()


def get_cached_extraction(content_hash: str) -> Optional[dict]:
    if not content_hash:
        return None
    conn = get_db_connection()
    row = _fetchone(
        conn,
        "SELECT result_json FROM extraction_cache WHERE content_hash = ?",
        (content_hash,),
    )
    conn.close()
    if not row:
        return None
    try:
        return json.loads(row["result_json"])
    except Exception:
        return None


def set_cached_extraction(content_hash: str, extractor_mode: str, result: dict):
    if not content_hash or not isinstance(result, dict):
        return
    conn = get_db_connection()
    conn.execute(
        _sql("""
            INSERT INTO extraction_cache (content_hash, extractor_mode, result_json, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (content_hash) DO UPDATE SET
                extractor_mode = excluded.extractor_mode,
                result_json = excluded.result_json,
                created_at = excluded.created_at
        """),
        (content_hash, extractor_mode, json.dumps(result), time.time()),
    )
    conn.commit()
    conn.close()


def check_sliding_window_rate_limit(rate_key: str, max_requests: int, window_seconds: int = 60) -> tuple[bool, int]:
    """Records an attempt and returns (allowed, remaining) under a DB-backed sliding window."""
    now = time.time()
    cutoff = now - float(window_seconds)
    conn = get_db_connection()
    conn.execute(_sql("DELETE FROM rate_limit_events WHERE created_at < ?"), (cutoff,))
    row = _fetchone(
        conn,
        "SELECT COUNT(*) AS c FROM rate_limit_events WHERE rate_key = ? AND created_at >= ?",
        (rate_key, cutoff),
    )
    current = int(row["c"]) if row else 0
    if current >= max_requests:
        conn.commit()
        conn.close()
        return False, 0
    conn.execute(
        _sql("INSERT INTO rate_limit_events (rate_key, created_at) VALUES (?, ?)"),
        (rate_key, now),
    )
    conn.commit()
    conn.close()
    return True, max(0, max_requests - current - 1)
