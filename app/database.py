import sqlite3
import json
import csv
from pathlib import Path
from datetime import datetime
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from .config import BASE_DIR, load_config

DB_PATH = BASE_DIR / "reflow.db"

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS papers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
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
    conn.commit()
    conn.close()

def add_paper(paper: dict) -> int:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO papers (
            title, author, journal, year, doi, methodology, result, limitations, relevance,
            scopus_status, scopus_citescore, wos_status, wos_impact_factor,
            scimago_quartile, scimago_h_index, credibility_score, evaluation_report
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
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
    sync_exports()
    return paper_id

def get_papers(search: str = None) -> list:
    conn = get_db_connection()
    cursor = conn.cursor()
    if search:
        query = f"%{search}%"
        cursor.execute("""
            SELECT * FROM papers
            WHERE title LIKE ? OR author LIKE ? OR journal LIKE ? OR methodology LIKE ? OR result LIKE ? OR relevance LIKE ?
            ORDER BY id DESC
        """, (query, query, query, query, query, query))
    else:
        cursor.execute("SELECT * FROM papers ORDER BY id DESC")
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

def get_paper(paper_id: int):
    conn = get_db_connection()
    cursor = conn.cursor()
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

def update_paper(paper_id: int, updates: dict) -> bool:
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
    cursor.execute(f"UPDATE papers SET {', '.join(set_clauses)} WHERE id = ?", values)
    conn.commit()
    conn.close()
    sync_exports()
    return True

def delete_paper(paper_id: int) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM papers WHERE id = ?", (paper_id,))
    conn.commit()
    conn.close()
    sync_exports()
    return True

TABLE_COLUMNS = [
    "Title", "Author", "Journal", "Year", "Doi",
    "Methodology", "Result", "Limitations", "Relevance"
]

def export_to_csv(filepath: str = None) -> str:
    cfg = load_config()
    target_path = Path(filepath) if filepath else Path(cfg.get("export_csv_path", BASE_DIR / "literature_review.csv"))
    papers = get_papers()
    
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

def export_to_excel(filepath: str = None) -> str:
    cfg = load_config()
    target_path = Path(filepath) if filepath else Path(cfg.get("export_xlsx_path", BASE_DIR / "literature_review.xlsx"))
    papers = get_papers()
    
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

def export_to_markdown() -> str:
    papers = get_papers()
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

def sync_exports():
    cfg = load_config()
    if cfg.get("auto_export_csv", True):
        export_to_csv()
    if cfg.get("auto_export_excel", True):
        export_to_excel()

# Initialize DB when module loaded
init_db()
