"""預約名單（data/leads.json）的讀寫，以及理專後台使用的規則式優先度與需求標籤。

注意：Streamlit Community Cloud 的檔案系統在重新部署或休眠後會重置，名單會清空（demo 可接受）。
"""
from __future__ import annotations

import json
import os
import random
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

try:  # macOS／Linux（Streamlit Cloud）有 fcntl；Windows 沒有就不加鎖
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

DATA = Path(__file__).resolve().parent.parent / "data"
LEADS_FILE = DATA / "leads.json"
LOCK_FILE = DATA / ".leads.lock"

BOOKING_TYPES = ["預約中小企業顧問", "預約開戶／薪轉洽談", "預約理專或真人客服"]
TIME_SLOTS = ["平日上午（9:00–12:00）", "平日下午（13:30–17:00）", "平日傍晚（17:00–19:00）", "都可以"]


@contextmanager
def _locked() -> Iterator[None]:
    DATA.mkdir(parents=True, exist_ok=True)
    with open(LOCK_FILE, "w") as lock:
        if fcntl is not None:
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(lock, fcntl.LOCK_UN)


def load_leads() -> List[Dict[str, Any]]:
    """讀取全部預約（最新在前）。檔案不存在或損壞時回傳空清單。"""
    try:
        with open(LEADS_FILE, encoding="utf-8") as f:
            leads = json.load(f)
        if not isinstance(leads, list):
            return []
    except Exception:
        return []
    return sorted(leads, key=lambda x: x.get("created_at", ""), reverse=True)


def _write(leads: List[Dict[str, Any]]) -> None:
    fd, tmp = tempfile.mkstemp(dir=DATA, suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(leads, f, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o644)
    os.replace(tmp, LEADS_FILE)  # 原子性替換，避免讀到寫一半的檔案


def add_lead(lead: Dict[str, Any]) -> Dict[str, Any]:
    with _locked():
        try:
            with open(LEADS_FILE, encoding="utf-8") as f:
                leads = json.load(f)
            if not isinstance(leads, list):
                leads = []
        except Exception:
            leads = []
        leads.append(lead)
        _write(leads)
    return lead


def clear_leads() -> None:
    with _locked():
        _write([])


def new_booking_id(now: Optional[datetime] = None) -> str:
    now = now or datetime.now()
    return f"HN{now:%m%d}-{random.randint(0, 9999):04d}"


# ---------------------------------------------------------------------------
# 規則式優先度與標籤
# ---------------------------------------------------------------------------
def deal_amount(result: Dict[str, Any]) -> float:
    """這筆需求的金額規模：投資金額／借款金額／一年新增人事成本。"""
    p = result["params"]
    if result["kind"] == "investment":
        return float(p["capex"])
    if result["kind"] == "financing":
        return float(p["amount"])
    return float(result["base"]["metrics"]["monthly_cost"]) * 12


def priority(result: Dict[str, Any]) -> str:
    """依金額與 DSCR 判定潛力：高（≥500 萬且 DSCR 健康）／中（≥100 萬且付得起）／低。"""
    amount = deal_amount(result)
    dscr = result["base"]["metrics"].get("dscr")
    healthy = dscr is None or dscr >= 1.25
    payable = dscr is None or dscr >= 1.0
    if amount >= 5_000_000 and healthy:
        return "high"
    if amount >= 1_000_000 and payable:
        return "medium"
    return "low"


def tags(result: Dict[str, Any], is_customer: bool, authorized: bool) -> List[str]:
    out = [result["category"]]
    if result["base"]["cash"]["first_below_month"] is not None or \
            result["scenarios"]["pessimistic"]["cash"]["first_below_month"] is not None:
        out.append("現金需關注")
    pess = result["scenarios"]["pessimistic"]["metrics"].get("dscr")
    if pess is not None and pess < 1.0:
        out.append("悲觀情境 DSCR < 1")
    if "credit_guarantee_loan" in result["products"]:
        out.append("可搭配信保")
    if not is_customer:
        out.append("新客戶")
    elif authorized:
        out.append("已授權帳戶資料")
    return out
