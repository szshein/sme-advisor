"""Demo 模式：判斷目前輸入是否等於某個 demo 案例，並讀寫 data/demo_cache/<persona_id>.json。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA = Path(__file__).resolve().parent.parent / "data"
CACHE_DIR = DATA / "demo_cache"


def load_personas() -> List[Dict[str, Any]]:
    with open(DATA / "demo_personas.json", encoding="utf-8") as f:
        return json.load(f)["personas"]


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(float(a) - float(b)) <= 1e-6 * max(1.0, abs(float(b)))
    return a == b


def match_persona(profile: Dict[str, Any], category: Optional[str], literacy: str,
                  answers: Optional[Dict[str, Any]] = None, free_text: Optional[str] = None) -> Optional[str]:
    """公司資料、諮詢項目、熟悉程度相同即視為同一案例；有提供 answers／free_text 時也必須相同。"""
    for p in load_personas():
        if category != p["category"] or literacy != p["literacy_level"]:
            continue
        if not all(_same(profile.get(k), v) for k, v in p["company"].items()):
            continue
        if answers is not None:  # 比對最終採用的數值（使用者輸入＋系統預設）
            if not all(_same(answers.get(k), v) for k, v in p["answers"].items()):
                continue
        if free_text is not None and free_text.strip() != p.get("free_text", "").strip():
            continue
        return p["id"]
    return None


def load_cache(persona_id: Optional[str]) -> Dict[str, Any]:
    if not persona_id:
        return {}
    path = CACHE_DIR / f"{persona_id}.json"
    if not path.exists():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cache(persona_id: str, data: Dict[str, Any]) -> Path:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{persona_id}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return path
