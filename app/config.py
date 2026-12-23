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
    cfg = DEFAULT_CONFIG.copy()
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                for k, v in data.items():
                    if v or k not in ("gemini_api_key", "elsevier_api_key", "openalex_api_key"):
                        cfg[k] = v
        except Exception:
            pass
    try:
        from .database import get_meta_value, is_postgres

        if is_postgres():
            raw = get_meta_value("config_json")
            if raw:
                for k, v in json.loads(raw).items():
                    if v or k not in ("gemini_api_key", "elsevier_api_key", "openalex_api_key"):
                        cfg[k] = v
    except Exception:
        pass
    return cfg


def save_config(updates: dict) -> dict:
    cfg = load_config()
    cfg.update(updates)
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    try:
        from .database import is_postgres, set_meta_value

        if is_postgres():
            set_meta_value("config_json", json.dumps(cfg))
    except Exception:
        pass
    return cfg
