import sqlite3
import json
import csv
from pathlib import Path
from typing import Optional
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from .config import BASE_DIR, load_config

DB_PATH = BASE_DIR / "reflow.db"
EXPORTS_DIR = BASE_DIR / "exports"

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            title TEXT NOT NULL,
            author TEXT NOT NULL,
            journal TEXT NOT NULL,
            year TEXT NOT NULL,
            doi TEXT,
            methodology TEXT,
            result TEXT,
            limitations TEXT,
            relevance TEXT,
            scopus_status TEXT,
            scopus_citescore REAL,
            wos_status TEXT,
            wos_impact_factor REAL,
            scimago_quartile TEXT,
            scimago_h_index INTEGER,
            credibility_score TEXT,
            evaluation_report TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cols = {row["name"] for row in cursor.execute("PRAGMA table_info(papers)").fetchall()}
    if "user_id" not in cols:
        cursor.execute("ALTER TABLE papers ADD COLUMN user_id INTEGER")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_papers_user_id ON papers(user_id)")
    conn.commit()
    conn.close()


def create_user(email: str, name: str, password_hash: str) -> dict:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO users (email, name, password_hash) VALUES (?, ?, ?)",
        (email.strip().lower(), name.strip(), password_hash),
    )
    user_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return get_user_by_id(user_id)


def get_user_by_email(email: str) -> Optional[dict]:
    conn = get_db_connection()
    row = conn.execute(
        "SELECT id, email, name, password_hash, created_at FROM users WHERE email = ?",
        (email.strip().lower(),),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def get_user_by_id(user_id: int) -> Optional[dict]:
    conn = get_db_connection()
    row = conn.execute(
        "SELECT id, email, name, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None

def add_paper(paper: dict, user_id: Optional[int] = None) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO papers (
            user_id, title, author, journal, year, doi, methodology, result, limitations, relevance,
            scopus_status, scopus_citescore, wos_status, wos_impact_factor,
            scimago_quartile, scimago_h_index, credibility_score, evaluation_report
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        paper.get("title", "").strip(),
        paper.get("author", "").strip(),
        paper.get("journal", "").strip(),
        str(paper.get("year", "")).strip(),
        paper.get("doi", "").strip(),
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
        json.dumps(paper.get("evaluation_report", {})) if isinstance(paper.get("evaluation_report"), dict) else str(paper.get("evaluation_report", ""))
    ))
    paper_id = cursor.lastrowid
    conn.commit()
    conn.close()
    sync_exports(user_id=user_id)
    return paper_id

def get_papers(search: str = None, user_id: Optional[int] = None) -> list:
    conn = get_db_connection()
    cursor = conn.cursor()
    clauses = []
    params = []
    if user_id is not None:
        clauses.append("user_id = ?")
        params.append(user_id)
    if search:
        query = f"%{search}%"
        clauses.append("(title LIKE ? OR author LIKE ? OR journal LIKE ? OR methodology LIKE ? OR result LIKE ? OR relevance LIKE ?)")
        params.extend([query] * 6)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    cursor.execute(f"SELECT * FROM papers {where_sql} ORDER BY id DESC", params)
    rows = cursor.fetchall()
    conn.close()
    
    result = []
    for r in rows:
        item = dict(r)
        if item.get("evaluation_report"):
            try:
                item["evaluation_report"] = json.loads(item["evaluation_report"])
            except Exception:
                pass
        result.append(item)
    return result

def get_paper(paper_id: int, user_id: Optional[int] = None):
    conn = get_db_connection()
    cursor = conn.cursor()
    if user_id is not None:
        cursor.execute("SELECT * FROM papers WHERE id = ? AND user_id = ?", (paper_id, user_id))
    else:
        cursor.execute("SELECT * FROM papers WHERE id = ?", (paper_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    item = dict(row)
    if item.get("evaluation_report"):
        try:
            item["evaluation_report"] = json.loads(item["evaluation_report"])
        except Exception:
            pass
    return item

def update_paper(paper_id: int, updates: dict, user_id: Optional[int] = None) -> bool:
    allowed_fields = [
        "title", "author", "journal", "year", "doi",
        "methodology", "result", "limitations", "relevance",
        "scopus_status", "scopus_citescore", "wos_status", "wos_impact_factor",
        "scimago_quartile", "scimago_h_index", "credibility_score", "evaluation_report"
    ]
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
        return False
    values.append(paper_id)
    
    conn = get_db_connection()
    cursor = conn.cursor()
    if user_id is not None:
        values.append(user_id)
        cursor.execute(f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = ? AND user_id = ?", values)
    else:
        cursor.execute(f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = ?", values)
    changed = cursor.rowcount > 0
    conn.commit()
    conn.close()
    if changed:
        sync_exports(user_id=user_id)
    return changed

def delete_paper(paper_id: int, user_id: Optional[int] = None) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    if user_id is not None:
        cursor.execute("DELETE FROM papers WHERE id = ? AND user_id = ?", (paper_id, user_id))
    else:
        cursor.execute("DELETE FROM papers WHERE id = ?", (paper_id,))
    deleted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    if deleted:
        sync_exports(user_id=user_id)
    return deleted

TABLE_COLUMNS = [
    "Title", "Author", "Journal", "Year", "Doi",
    "Methodology", "Result", "Limitations", "Relevance"
]

def _user_export_path(fmt: str, user_id: Optional[int], cfg: dict) -> Path:
    if user_id is not None:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        return EXPORTS_DIR / f"user_{user_id}_literature_review.{fmt}"
    default_name = "literature_review.csv" if fmt == "csv" else "literature_review.xlsx"
    cfg_key = "export_csv_path" if fmt == "csv" else "export_xlsx_path"
    return Path(cfg.get(cfg_key, BASE_DIR / default_name))

def export_to_csv(filepath: str = None, user_id: Optional[int] = None) -> str:
    cfg = load_config()
    target_path = Path(filepath) if filepath else _user_export_path("csv", user_id, cfg)
    papers = get_papers(user_id=user_id)
    
    with open(target_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(TABLE_COLUMNS)
        for p in reversed(papers):  # chronological order
            writer.writerow([
                p.get("title", ""),
                p.get("author", ""),
                p.get("journal", ""),
                p.get("year", ""),
                p.get("doi", ""),
                p.get("methodology", ""),
                p.get("result", ""),
                p.get("limitations", ""),
                p.get("relevance", "")
            ])
    return str(target_path)

def export_to_excel(filepath: str = None, user_id: Optional[int] = None) -> str:
    cfg = load_config()
    target_path = Path(filepath) if filepath else _user_export_path("xlsx", user_id, cfg)
    papers = get_papers(user_id=user_id)
    
    wb = Workbook()
    ws = wb.active
    ws.title = "Literature Review"
    
    # Styling matching the user's spreadsheet template
    header_fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid") # slate-700
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    data_font = Font(name="Calibri", size=10)
    border_thin = Border(
        left=Side(style='thin', color='CBD5E1'),
        right=Side(style='thin', color='CBD5E1'),
        top=Side(style='thin', color='CBD5E1'),
        bottom=Side(style='thin', color='CBD5E1')
    )
    
    ws.append(TABLE_COLUMNS)
    for col_num in range(1, len(TABLE_COLUMNS) + 1):
        cell = ws.cell(row=1, column=col_num)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border_thin
    
    ws.row_dimensions[1].height = 26
    
    for row_idx, p in enumerate(reversed(papers), start=2):
        row_data = [
            p.get("title", ""),
            p.get("author", ""),
            p.get("journal", ""),
            p.get("year", ""),
            p.get("doi", ""),
            p.get("methodology", ""),
            p.get("result", ""),
            p.get("limitations", ""),
            p.get("relevance", "")
        ]
        ws.append(row_data)
        for col_num in range(1, len(row_data) + 1):
            cell = ws.cell(row=row_idx, column=col_num)
            cell.font = data_font
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = border_thin
    
    # Auto column widths
    column_widths = {
        'A': 32, # Title
        'B': 22, # Author
        'C': 24, # Journal
        'D': 10, # Year
        'E': 22, # Doi
        'F': 35, # Methodology
        'G': 35, # Result
        'H': 30, # Limitations
        'I': 30  # Relevance
    }
    for col_letter, width in column_widths.items():
        ws.column_dimensions[col_letter].width = width
        
    wb.save(target_path)
    return str(target_path)

def export_to_markdown(user_id: Optional[int] = None) -> str:
    papers = get_papers(user_id=user_id)
    lines = [
        "| Title | Author | Journal | Year | Doi | Methodology | Result | Limitations | Relevance |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |"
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
        lines.append(f"| {title} | {author} | {journal} | {year} | {doi} | {methodology} | {result} | {limitations} | {relevance} |")
    return "\n".join(lines)

def sync_exports(user_id: Optional[int] = None):
    cfg = load_config()
    if cfg.get("auto_export_csv", True):
        export_to_csv(user_id=user_id)
    if cfg.get("auto_export_excel", True):
        export_to_excel(user_id=user_id)

# Initialize DB when module loaded
init_db()
