#!/usr/bin/env python3
"""
Builds ReFlow's local Scopus/SCImago + CORE 2026 SQLite rankings database
from SCImago parquet (1999-2025) and CORE 2026 conference JSON.
"""
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import duckdb

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.rankings import extract_issns, normalize_title  # noqa: E402


def build_db(parquet_path: Path, core_json_path: Path, out_db_path: Path):
    out_db_path.parent.mkdir(parents=True, exist_ok=True)
    if out_db_path.exists():
        out_db_path.unlink()

    dcon = duckdb.connect()
    pq = str(parquet_path)

    # Compute total ranked entries per year so percentiles are exact
    year_totals = dict(
        dcon.execute(
            f"SELECT CAST(year AS INTEGER), COUNT(*) FROM read_parquet('{pq}') WHERE rank IS NOT NULL GROUP BY year"
        ).fetchall()
    )
    max_year = max(year_totals.keys())
    print(f"[*] Loaded SJR parquet up to year {max_year} ({year_totals[max_year]:,} ranked in {max_year})")

    # Build compact history JSON per sourceid for 2015..max_year
    history_map = defaultdict(dict)
    hist_rows = dcon.execute(
        f"""
        SELECT CAST(sourceid AS BIGINT), CAST(year AS INTEGER), sjr_best_quartile, sjr, CAST(rank AS INTEGER), citations_doc_2years
        FROM read_parquet('{pq}')
        WHERE year >= 2015 AND sourceid IS NOT NULL
        ORDER BY year ASC
        """
    ).fetchall()
    for sid, yr, q, sjr, rnk, cit2 in hist_rows:
        q_clean = q if q and q != "-" else None
        sjr_clean = round(float(sjr), 3) if sjr is not None else None
        cit2_clean = round(float(cit2), 2) if cit2 is not None else None
        history_map[int(sid)][str(int(yr))] = {
            "q": q_clean,
            "sjr": sjr_clean,
            "rank": int(rnk) if rnk is not None else None,
            "cit2": cit2_clean,
        }

    # Fetch latest record per sourceid
    latest_rows = dcon.execute(
        f"""
        WITH ranked AS (
            SELECT *,
                   ROW_NUMBER() OVER (PARTITION BY CAST(sourceid AS BIGINT) ORDER BY year DESC) AS rn
            FROM read_parquet('{pq}')
            WHERE sourceid IS NOT NULL
        )
        SELECT
            CAST(sourceid AS BIGINT) AS sourceid,
            title,
            type,
            issn,
            publisher,
            country,
            region,
            open_access,
            open_access_diamond,
            CAST(year AS INTEGER) AS latest_year,
            CAST(rank AS INTEGER) AS rank,
            sjr,
            sjr_best_quartile,
            CAST(h_index AS INTEGER) AS h_index,
            citations_doc_2years,
            CAST(total_docs_year AS BIGINT) AS total_docs_year,
            CAST(total_docs_3years AS BIGINT) AS total_docs_3years,
            CAST(total_citations_3years AS BIGINT) AS total_citations_3years,
            CAST(citable_docs_3years AS BIGINT) AS citable_docs_3years,
            ref_doc,
            CAST(overton AS BIGINT) AS overton,
            coverage,
            categories,
            areas
        FROM ranked
        WHERE rn = 1
        """
    ).fetchall()
    print(f"[*] Latest snapshots extracted for {len(latest_rows):,} unique Scopus/SCImago Source IDs")

    conn = sqlite3.connect(out_db_path)
    cur = conn.cursor()
    cur.execute("PRAGMA journal_mode = WAL")
    cur.execute("PRAGMA synchronous = OFF")

    cur.execute("""
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE sjr_sources (
            sourceid INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            title_norm TEXT NOT NULL,
            type TEXT,
            issn_raw TEXT,
            publisher TEXT,
            country TEXT,
            region TEXT,
            open_access INTEGER,
            open_access_diamond INTEGER,
            latest_year INTEGER,
            is_active_latest INTEGER,
            rank INTEGER,
            year_total_ranked INTEGER,
            percentile REAL,
            sjr REAL,
            sjr_best_quartile TEXT,
            h_index INTEGER,
            citations_doc_2years REAL,
            total_docs_year INTEGER,
            total_docs_3years INTEGER,
            total_citations_3years INTEGER,
            citable_docs_3years INTEGER,
            ref_doc REAL,
            overton INTEGER,
            coverage TEXT,
            categories TEXT,
            areas TEXT,
            history_json TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE sjr_issn (
            issn_norm TEXT NOT NULL,
            sourceid INTEGER NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE core_conferences (
            core_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            title_norm TEXT NOT NULL,
            acronym TEXT,
            acronym_norm TEXT,
            rank TEXT NOT NULL,
            for_code TEXT,
            source TEXT
        )
    """)

    source_inserts = []
    issn_inserts = []

    for row in latest_rows:
        (
            sid, title, vtype, issn_raw, publisher, country, region,
            oa, oa_diamond, latest_yr, rank, sjr, q, h_idx, cit2,
            tdy, td3, tc3, cd3, ref_doc, overton, coverage, categories, areas
        ) = row

        title_str = (title or "").strip()
        title_norm = normalize_title(title_str)
        is_active = 1 if latest_yr == max_year else 0
        yr_total = year_totals.get(latest_yr, year_totals[max_year])
        pct = round(100.0 * (1.0 - (rank - 1) / yr_total), 2) if (rank and yr_total) else None
        oa_flag = 1 if str(oa).strip().lower() == "yes" else 0
        oa_diamond_flag = 1 if str(oa_diamond).strip().lower() == "yes" else 0
        hist_str = json.dumps(history_map.get(sid, {}), separators=(",", ":"))

        source_inserts.append((
            sid, title_str, title_norm, vtype, issn_raw, publisher, country, region,
            oa_flag, oa_diamond_flag, latest_yr, is_active, rank, yr_total, pct,
            round(float(sjr), 3) if sjr is not None else None,
            q or "-", h_idx,
            round(float(cit2), 2) if cit2 is not None else None,
            tdy, td3, tc3, cd3,
            round(float(ref_doc), 2) if ref_doc is not None else None,
            overton, coverage, categories, areas, hist_str
        ))

        for issn_norm in extract_issns(issn_raw):
            issn_inserts.append((issn_norm, sid))

    cur.executemany(
        """
        INSERT INTO sjr_sources VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
        )
        """,
        source_inserts,
    )
    cur.executemany("INSERT INTO sjr_issn (issn_norm, sourceid) VALUES (?, ?)", issn_inserts)

    # Parse CORE 2026 JSON (note: headerless export where first row's values became keys)
    core_inserts = []
    if core_json_path and core_json_path.exists():
        with open(core_json_path, "r", encoding="utf-8") as f:
            core_raw = json.load(f)
        seen_core_ids = set()
        if core_raw:
            first_keys = list(core_raw[0].keys())
            # Include the synthetic header row itself if first item matches keys
            for item in core_raw:
                vals = list(item.values())
                if len(vals) < 6:
                    continue
                for_code = str(vals[0] or "").strip()
                cid = vals[1]
                title_c = str(vals[2] or "").strip()
                acronym = str(vals[3] or "").strip()
                source_c = str(vals[4] or "").strip()
                rank_c = str(vals[5] or "").strip()
                if not str(cid).isdigit() or not title_c:
                    continue
                cid_int = int(cid)
                if cid_int in seen_core_ids:
                    continue
                seen_core_ids.add(cid_int)
                core_inserts.append((
                    cid_int,
                    title_c,
                    normalize_title(title_c),
                    acronym,
                    normalize_title(acronym),
                    rank_c,
                    for_code,
                    source_c,
                ))
        cur.executemany("INSERT INTO core_conferences VALUES (?, ?, ?, ?, ?, ?, ?, ?)", core_inserts)
        print(f"[*] Loaded {len(core_inserts):,} CORE 2026 conferences")

    # Indexes & FTS5
    cur.execute("CREATE INDEX idx_sjr_issn ON sjr_issn(issn_norm)")
    cur.execute("CREATE INDEX idx_sjr_title_norm ON sjr_sources(title_norm)")
    cur.execute("CREATE INDEX idx_sjr_quartile ON sjr_sources(is_active_latest, sjr_best_quartile, sjr DESC)")
    cur.execute("CREATE INDEX idx_sjr_rank ON sjr_sources(is_active_latest, rank)")
    cur.execute("CREATE INDEX idx_core_title ON core_conferences(title_norm)")
    cur.execute("CREATE INDEX idx_core_acronym ON core_conferences(acronym_norm)")

    cur.execute("""
        CREATE VIRTUAL TABLE sjr_fts USING fts5(
            title, publisher, categories, areas,
            content='sjr_sources',
            content_rowid='sourceid'
        )
    """)
    cur.execute("INSERT INTO sjr_fts(sjr_fts) VALUES('rebuild')")

    meta_items = [
        ("latest_sjr_year", str(max_year)),
        ("total_ranked_latest", str(year_totals[max_year])),
        ("total_sources", str(len(source_inserts))),
        ("total_issn_mappings", str(len(issn_inserts))),
        ("total_core_conferences", str(len(core_inserts))),
        ("built_at", datetime.now(timezone.utc).isoformat()),
        ("source_attribution", f"SCImago Journal & Country Rank (1999-{max_year}) + CORE 2026 Conference Rankings"),
    ]
    cur.executemany("INSERT INTO meta VALUES (?, ?)", meta_items)

    conn.commit()
    cur.execute("PRAGMA journal_mode = DELETE")
    cur.execute("VACUUM")
    conn.close()
    size_mb = out_db_path.stat().st_size / (1024 * 1024)
    print(f"[*] Successfully built {out_db_path} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: build_rankings_db.py <sjr_parquet> <core_json> [out_db]")
        sys.exit(1)
    pq_path = Path(sys.argv[1])
    core_path = Path(sys.argv[2])
    out_path = Path(sys.argv[3]) if len(sys.argv) > 3 else (BASE_DIR / "data" / "rankings.db")
    build_db(pq_path, core_path, out_path)
