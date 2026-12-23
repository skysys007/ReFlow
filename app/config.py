import os
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = BASE_DIR / "config.json"

DEFAULT_CONFIG = {
    "gemini_api_key": os.getenv("GEMINI_API_KEY", ""),
    "elsevier_api_key": os.getenv("ELSEVIER_API_KEY", ""),
    "openalex_api_key": os.getenv("OPENALEX_API_KEY", ""),
    "auto_export_excel": True,
    "auto_export_csv": True,
    "export_csv_path": str(BASE_DIR / "literature_review.csv"),
    "export_xlsx_path": str(BASE_DIR / "literature_review.xlsx"),
    "port": 8000,
    "host": "127.0.0.1",
}


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                cfg = DEFAULT_CONFIG.copy()
                cfg.update(data)
                return cfg
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()


def save_config(updates: dict) -> dict:
    cfg = load_config()
    cfg.update(updates)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return cfg
