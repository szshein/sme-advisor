"""營運指標服務：經營目標（Operational Targets）。

以「損益兩平增量營收」為基礎，依產業別反推最低要達成的經營目標（新增銷量、客數、訂單、客戶數……），
並和企業原本預期的表現比較，協助判斷目標是否可行。只做確定性計算，不呼叫 LLM。

適用諮詢項目：增聘人員、擴廠或新增產線、購買設備。

損益兩平增量營收（每月）：
  增聘：每月新增人事成本 ÷ 毛利率（與 engine/hiring.py 相同）
  擴廠／設備：(每年新增固定開銷 + 年折舊) ÷ 毛利率 ÷ 12（與 engine/investment.py 相同）
企業預期增量營收（每月）：
  增聘：人數 × 每位新人每月營收
  擴廠／設備：產能全開時的年新增營收 ÷ 12

經營策略（p＝目前單價、q＝目前每期量、R＝每期損益兩平增量營收）：
  維持目前單價：新增量 = R ÷ p
  維持目前量：單價需提高至 p + R ÷ q
  單價提高 10%：新增量 = (R − 0.1 × p × q) ÷ (1.1 × p)
  單價調整假設成本結構與毛利率不變（保守估計）。人數、筆數一律無條件進位。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from engine.common import DEFAULTS

CATEGORIES = ("增聘人員", "擴廠或新增產線", "購買設備")
DEFAULT_OPERATING_DAYS = 26
PRICE_UP = 0.10

# 產業別 → 產業群組
INDUSTRY_GROUP: Dict[str, str] = {
    "金屬製品／機械零件製造": "manufacturing",
    "電子零組件": "manufacturing",
    "食品製造": "manufacturing",
    "餐飲": "fnb",
    "零售": "retail",
    "批發貿易": "wholesale",
    "設計與行銷服務": "professional",
    "資訊軟體服務": "saas",
}

# 每個群組要額外蒐集的經營資訊（2–3 項）與呈現用語。
# price／volume 為必要；其他為選填。period：volume 的期間（day／month）。
GROUPS: Dict[str, Dict[str, Any]] = {
    "manufacturing": {
        "name": "製造業", "example": "每月要多賣幾個產品",
        "fields": [
            {"id": "unit_selling_price", "q": "目前產品平均單價？", "type": "money", "unit": "元/單位", "role": "price", "step": 10},
            {"id": "ops_volume", "q": "目前每月銷售量大約多少？", "type": "int", "unit": "單位/月", "role": "volume"},
            {"id": "ops_capacity", "q": "這次投資後，每月最多可以新增多少產能？", "type": "int", "unit": "單位/月",
             "role": "capacity", "help": "沒有新增產能（例如增聘）可留空。"},
        ],
        "price": "單價", "volume": "銷售量", "unit": "單位", "period": "month",
        "new_label": "最低新增銷售量", "growth_label": "所需銷量成長率",
    },
    "fnb": {
        "name": "餐飲業", "example": "每天要多幾位客人",
        "fields": [
            {"id": "avg_ticket", "q": "目前平均客單價？", "type": "money", "unit": "元", "role": "price", "step": 10},
            {"id": "daily_customers_now", "q": "目前每天平均有多少位客人？", "type": "int", "unit": "人/日", "role": "volume"},
            {"id": "operating_days", "q": "每月營業幾天？", "type": "int", "unit": "天", "role": "days",
             "help": f"沒填以每月 {DEFAULT_OPERATING_DAYS} 天計算。"},
        ],
        "price": "客單價", "volume": "客數", "unit": "位客人", "period": "day",
        "new_label": "每日所需新增客數", "growth_label": "客數成長率",
    },
    "retail": {
        "name": "零售業", "example": "每月要多幾筆交易",
        "fields": [
            {"id": "ops_price", "q": "目前平均客單價？", "type": "money", "unit": "元", "role": "price", "step": 10},
            {"id": "ops_volume", "q": "目前每月大約有多少筆交易？", "type": "int", "unit": "筆/月", "role": "volume"},
        ],
        "price": "客單價", "volume": "交易筆數", "unit": "筆交易", "period": "month",
        "new_label": "每月所需新增交易筆數", "growth_label": "交易量成長率",
    },
    "wholesale": {
        "name": "批發貿易業", "example": "每月要多接幾張訂單",
        "fields": [
            {"id": "ops_price", "q": "目前平均每張訂單金額？", "type": "money", "unit": "元/筆", "role": "price", "step": 1_000},
            {"id": "current_monthly_orders", "q": "目前每月大約有多少張訂單？", "type": "int", "unit": "筆/月", "role": "volume"},
            {"id": "orders_per_customer", "q": "每位客戶每月平均下單幾次？", "type": "float", "unit": "次/月", "role": "frequency",
             "help": "用來推算需要多少新客戶；沒填就不估算客戶數。"},
        ],
        "price": "訂單金額", "volume": "訂單量", "unit": "筆訂單", "period": "month",
        "new_label": "每月所需新增訂單量", "growth_label": "訂單成長率",
    },
    "professional": {
        "name": "專業服務業", "example": "每月要多接幾件案子",
        "fields": [
            {"id": "ops_price", "q": "目前平均每件案子的金額？", "type": "money", "unit": "元/件", "role": "price", "step": 1_000},
            {"id": "current_monthly_orders", "q": "目前每月大約接幾件案子？", "type": "int", "unit": "件/月", "role": "volume"},
        ],
        "price": "案件金額", "volume": "接案數", "unit": "件案子", "period": "month",
        "new_label": "每月所需新增接案數", "growth_label": "接案量成長率",
    },
    "saas": {
        "name": "資訊軟體服務業（訂閱制）", "example": "要多幾戶付費客戶",
        "fields": [
            {"id": "ops_price", "q": "目前平均每戶月費？", "type": "money", "unit": "元/月", "role": "price", "step": 10},
            {"id": "ops_volume", "q": "目前有多少付費客戶？", "type": "int", "unit": "戶", "role": "volume"},
        ],
        "price": "每戶月費", "volume": "付費客戶數", "unit": "戶付費客戶", "period": "month",
        "new_label": "所需淨新增付費客戶數", "growth_label": "付費客戶成長率",
    },
}


def group_of(industry: str) -> Optional[str]:
    return INDUSTRY_GROUP.get(industry)


def applies(category: Optional[str], industry: Optional[str]) -> bool:
    return category in CATEGORIES and group_of(industry or "") is not None


def fields_for(industry: str) -> List[Dict[str, Any]]:
    g = group_of(industry)
    return list(GROUPS[g]["fields"]) if g else []


def role_values(industry: str, values: Dict[str, Any]) -> Dict[str, Any]:
    """把使用者填的欄位（field id → 值）轉成計算用的角色（price、volume、days、capacity、frequency）。"""
    return {f["role"]: values.get(f["id"]) for f in fields_for(industry)}


def _num(values: Dict[str, Any], key: str) -> Optional[float]:
    x = values.get(key)
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def breakeven_and_expected(kind: str, params: Dict[str, Any]) -> Dict[str, Optional[float]]:
    """回傳每月損益兩平增量營收與企業預期的每月增量營收（元／月）。"""
    m = float(params.get("gross_margin") or 0)
    if kind == "hiring":
        monthly_cost = params["headcount"] * params["monthly_salary"] * DEFAULTS["labor_overhead"]
        be = monthly_cost / m if m > 0 else None
        expected = params["headcount"] * params["revenue_per_person"]
    elif kind == "investment":
        dep = params["capex"] / params["life_years"] if params.get("life_years") else 0.0
        be = (params["delta_fixed"] + dep) / m / 12 if m > 0 else None
        expected = params["delta_revenue"] / 12
    else:
        return {"breakeven": None, "expected": None}
    return {"breakeven": be, "expected": expected}


def _ceil(x: float) -> float:
    """人數、筆數無條件進位（浮點誤差先四捨五入到小數 6 位）。"""
    return float(math.ceil(round(x, 6)))


def _feasibility(ratio: Optional[float], utilization: Optional[float]) -> Dict[str, str]:
    if utilization is not None and utilization > 1:
        return {"light": "red", "text": "要打平需要的新增量超過新增產能，目前規劃很難達成，建議檢討投資規模或單價。"}
    if ratio is None:
        return {"light": "yellow", "text": "沒有預期營收可以比較，請確認上面的最低門檻是否做得到。"}
    if ratio >= 1.2:
        return {"light": "green", "text": "您原本預期的表現高於最低門檻，而且保有一定緩衝。"}
    if ratio >= 1.0:
        return {"light": "yellow", "text": "您原本預期的表現剛好超過最低門檻，緩衝不多，實際表現稍差就可能虧損。"}
    return {"light": "red", "text": "您原本預期的表現低於最低門檻，依目前規劃無法打平，建議調整規劃或提高單價。"}


def operational_targets(kind: str, params: Dict[str, Any], industry: str, values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """計算經營目標。values 為角色 → 值（見 role_values）。資料不足時回傳 {"status": "missing", ...}。"""
    g = group_of(industry)
    if g is None or kind not in ("hiring", "investment"):
        return None
    cfg = GROUPS[g]
    base = breakeven_and_expected(kind, params)
    be_month, exp_month = base["breakeven"], base["expected"]
    price, volume = _num(values, "price"), _num(values, "volume")
    out: Dict[str, Any] = {"group": g, "group_name": cfg["name"], "labels": {k: cfg[k] for k in
                           ("price", "volume", "unit", "period", "new_label", "growth_label")},
                           "breakeven_month": be_month, "expected_month": exp_month}
    if be_month is None:
        return {**out, "status": "na", "note": "毛利率為 0，無法計算損益兩平門檻。"}
    if not price or price <= 0:
        return {**out, "status": "missing", "note": f"請提供目前的{cfg['price']}，才能換算經營目標。"}

    days = _num(values, "days") or DEFAULT_OPERATING_DAYS
    per = days if cfg["period"] == "day" else 1.0  # 每月 → 每期（日或月）的換算
    be = be_month / per
    expected = exp_month / per if exp_month is not None else None

    new_volume = _ceil(be / price)
    growth = new_volume / volume if volume else None
    expected_volume = expected / price if expected is not None else None
    ratio = expected / be if (expected is not None and be > 0) else None

    capacity = _num(values, "capacity")
    utilization = new_volume / capacity if capacity else None
    frequency = _num(values, "frequency")
    new_customers = _ceil(new_volume / frequency) if frequency else None

    strategies: List[Dict[str, Any]] = [{"id": "keep_price", "label": f"維持目前{cfg['price']}",
                                         "new_volume": new_volume, "price": price}]
    if volume:
        strategies.append({"id": "keep_volume", "label": f"維持目前{cfg['volume']}",
                           "new_volume": 0.0, "price": price + be / volume})
        up = price * (1 + PRICE_UP)
        need = (be - PRICE_UP * price * volume) / up
        strategies.append({"id": "price_up", "label": f"{cfg['price']}提高 {PRICE_UP:.0%}",
                           "new_volume": max(_ceil(need), 0.0), "price": up})

    return {
        **out,
        "status": "ok",
        "days": days if cfg["period"] == "day" else None,
        "breakeven": be,
        "expected": expected,
        "price": price,
        "volume": volume,
        "new_volume": new_volume,
        "growth": growth,
        "expected_volume": expected_volume,
        "ratio": ratio,
        "capacity": capacity,
        "utilization": utilization,
        "frequency": frequency,
        "new_customers": new_customers,
        "strategies": strategies,
        "feasibility": _feasibility(ratio, utilization),
    }
