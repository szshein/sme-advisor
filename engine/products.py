"""華南產品對應規則（第 7 節）。規則式挑選，不交給 LLM 決定。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

DATA = Path(__file__).resolve().parent.parent / "data"


def load_products() -> Dict[str, Dict[str, Any]]:
    with open(DATA / "hnb_products.json", encoding="utf-8") as f:
        return {p["id"]: p for p in json.load(f)}


def select_products(category: str, result: Dict[str, Any], params: Any,
                    years_operating: float, is_customer: bool) -> List[str]:
    """回傳產品 id 清單：2–3 個對應產品，最後一張固定為「預約顧問／真人客服」。"""
    kind = result["kind"]
    picks: List[str] = []
    if kind == "investment":
        picks.append("equipment_loan")
        pess_dscr = result["scenarios"]["pessimistic"]["metrics"].get("dscr")
        base_dscr = result["base"]["metrics"].get("dscr")
        low_dscr = any(v is not None and v < 1.25 for v in (base_dscr, pess_dscr))
        if low_dscr or years_operating < 3:
            picks.append("credit_guarantee_loan")
    elif kind == "hiring":
        picks.append("payroll_service")
        runway = result["base"]["metrics"].get("runway_months")
        if runway is not None and runway < 6:
            picks.append("short_term_working_capital")
    else:
        if category == "長短期融資":
            choice = (result.get("comparison") or {}).get("recommend", "short")
            picks.append("short_term_working_capital" if choice == "short" else "mid_long_term_loan")
        else:  # 貸款
            picks.append("short_term_working_capital" if params.years <= 1 else "mid_long_term_loan")

    if not is_customer:
        picks.append("corporate_account")
    picks = picks[:3]
    picks.append("advisor_booking")
    return picks
