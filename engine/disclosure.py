"""漸進式資料揭露（製造業融資報告）：七項進階分析各自的資料完整度、缺少欄位與計算結果。

規則：
- 欄位 id 沿用 content/field_spec.py（Excel 工作表 4）；不新增重複欄位。
- 未知資料是 None，不當成 0；資料不完整的分析只回傳「缺什麼」，不產生任何財務結果。
- 每個數值標示來源：known（使用者／財報提供）、estimated（由其他資料推估）、assumed（系統假設）、mock（示意資料）。
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional

from engine.capacity import financial_health

# analysis id → 名稱、需要的欄位（任一組完整即可）、補充資料的決策價值
ANALYSES: Dict[str, Dict[str, Any]] = {
    "mix": {
        "name": "最佳長短期融資配置",
        "needs": [["funding_uses", "recovery_months", "own_funds", "cash_balance", "monthly_debt_service"]],
        "optional": ["short_term_rate", "long_term_rate", "long_term_months"],
        "value": "決定自有資金、短期與長期借款各放多少，避免短借長用或現金被抽乾。",
    },
    "wc_gap": {
        "name": "營運資金缺口",
        "needs": [["accounts_receivable", "inventory", "accounts_payable"]],
        "optional": ["unused_credit"],
        "value": "看出平常被應收帳款與存貨卡住多少錢，判斷需要多少常態周轉金。",
    },
    "ccc": {
        "name": "現金轉換週期",
        "needs": [["receivable_days", "inventory_days", "payable_days"],
                  ["accounts_receivable", "inventory", "accounts_payable"]],
        "optional": ["annual_purchases", "annual_credit_sales"],
        "value": "從付錢給供應商到收到客戶貨款要幾天，天數越長越需要周轉金。",
    },
    "debt": {
        "name": "償債能力（依營業利益與折舊）",
        "needs": [["operating_income", "depreciation", "monthly_debt_service"]],
        "optional": ["interest_expense"],
        "value": "用實際營業利益取代「營收 × 產業淨利率」的估計，DSCR 會更接近銀行審核時的看法。",
    },
    "health": {
        "name": "財務健康度",
        "needs": [["current_assets", "current_liabilities", "total_assets", "total_liabilities", "total_equity"]],
        "optional": ["operating_income", "interest_expense", "inventory", "prepaid_expenses"],
        "value": "流動比率、負債比率等指標，是銀行判斷授信風險的基本資料。",
    },
    "expansion": {
        "name": "擴產效益",
        "needs": [["current_capacity", "utilization_rate", "added_capacity", "expected_orders",
                   "unit_selling_price", "unit_variable_cost"]],
        "optional": [],
        "value": "用產能與訂單推算新增營收，檢查您填的營收預估是否合理。",
    },
    "trend": {
        "name": "多年度財務趨勢與同業比較",
        "needs": [["fs_history_3y"]],
        "optional": ["total_assets", "total_equity", "operating_income"],
        "value": "看出營收趨勢，並和模擬同業比較相對位置（合成示意資料）。",
    },
}


def _known(v: Dict[str, Any], fid: str) -> bool:
    x = v.get(fid)
    if fid == "fs_history_3y":
        # 同業趨勢需要兩個有效基期；0、負數、NaN 或無限值都不能作為營收指數分母。
        return isinstance(x, dict) and all(
            isinstance(x.get(y), (int, float))
            and not isinstance(x.get(y), bool)
            and math.isfinite(float(x[y]))
            and float(x[y]) > 0
            for y in ("2023", "2024")
        )
    if fid == "funding_uses":
        return all(isinstance(v.get(k), (int, float)) for k in ("capex", "permanent_wc", "temporary_wc"))
    if fid == "recovery_months":  # 沒有暫時周轉金時不需要
        return (v.get("temporary_wc") or 0) <= 0 or isinstance(x, (int, float))
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def status(analysis_id: str, v: Dict[str, Any], declined: Optional[set] = None) -> Dict[str, Any]:
    """資料完整度：選擇最接近完成的一組需求欄位。"""
    a = ANALYSES[analysis_id]
    best = None
    for group in a["needs"]:
        have = [f for f in group if _known(v, f)]
        miss = [f for f in group if not _known(v, f)]
        if best is None or len(miss) < len(best["missing"]):
            best = {"group": group, "have": have, "missing": miss}
    total = len(best["group"])
    return {"id": analysis_id, "name": a["name"], "value": a["value"], "have": best["have"], "missing": best["missing"],
            "completeness": (total - len(best["missing"])) / total, "complete": not best["missing"],
            "declined": bool(declined and analysis_id in declined), "optional": a["optional"]}


# ---------------------------------------------------------------------------
# 各分析的計算（只在資料完整時呼叫）
# ---------------------------------------------------------------------------
def wc_gap(v: Dict[str, Any], cash: float, safety: float) -> Dict[str, Any]:
    """營運資金需求 = 應收帳款 + 存貨 − 應付帳款；缺口 = 需求 − 可用現金（扣安全水位）− 可動用短期額度（有填才扣）。"""
    need = v["accounts_receivable"] + v["inventory"] - v["accounts_payable"]
    spare = max(cash - safety, 0.0)
    credit = v.get("unused_credit")
    gap = need - spare - (credit or 0.0)
    return {"nwc": need, "spare_cash": spare, "unused_credit": credit, "gap": max(gap, 0.0),
            "sources": {"nwc": "known", "spare_cash": "known", "unused_credit": "known" if credit is not None else "missing"},
            "note": "未提供可動用短期額度，缺口未扣除額度。" if credit is None else ""}


def ccc(v: Dict[str, Any], revenue: float, gross_margin: Optional[float]) -> Dict[str, Any]:
    """CCC = DSO + DIO − DPO。有直接天數時用天數；否則由財報推導：
    DSO = 應收 ÷ 賒銷額（沒有時用營收）× 365；DIO = 存貨 ÷ 銷貨成本 × 365；DPO = 應付 ÷ 進貨額（沒有時用銷貨成本）× 365。"""
    if all(isinstance(v.get(k), (int, float)) for k in ("receivable_days", "inventory_days", "payable_days")):
        dso, dio, dpo = v["receivable_days"], v["inventory_days"], v["payable_days"]
        return {"dso": dso, "dio": dio, "dpo": dpo, "ccc": dso + dio - dpo, "method": "使用您填寫的天數", "proxies": []}
    proxies = []
    sales = v.get("annual_credit_sales")
    if not sales:
        sales = revenue
        proxies.append("賒銷額未提供，以全年營收代替（DSO 可能偏低）")
    cogs = revenue * (1 - gross_margin) if gross_margin is not None else None
    if cogs is None:
        return {"ccc": None, "method": "缺少毛利率，無法推算銷貨成本", "proxies": proxies}
    purchases = v.get("annual_purchases")
    if not purchases:
        purchases = cogs
        proxies.append("進貨額未提供，以銷貨成本代替")
    dso = v["accounts_receivable"] / sales * 365
    dio = v["inventory"] / cogs * 365
    dpo = v["accounts_payable"] / purchases * 365
    return {"dso": dso, "dio": dio, "dpo": dpo, "ccc": dso + dio - dpo, "method": "由財報科目推導", "proxies": proxies}


def debt(v: Dict[str, Any], new_annual_debt_service: float, incremental_ebitda: float = 0.0) -> Dict[str, Any]:
    """第 1 年 DSCR =（營業利益 + 折舊 + 新增營收帶來的 EBITDA）÷（既有年還款 + 新借款第 1 年還本付息）。
    新借款還本付息與融資配置引擎同一口徑（自償性短期借款的本金不計入）。"""
    base = v["operating_income"] + v["depreciation"]
    cfads = base + incremental_ebitda
    ds = v["monthly_debt_service"] * 12 + new_annual_debt_service
    return {"cfads": cfads, "existing_cfads": base, "incremental_ebitda": incremental_ebitda, "debt_service": ds,
            "dscr": cfads / ds if ds > 0 else None, "existing_debt_service": v["monthly_debt_service"] * 12,
            "new_debt_service": new_annual_debt_service}


def health(v: Dict[str, Any]) -> Dict[str, Any]:
    """沿用 engine.capacity.financial_health。"""
    ds = (v.get("monthly_debt_service") or 0) * 12
    return financial_health(v, ds)


def expansion(v: Dict[str, Any]) -> Dict[str, Any]:
    """新增產出 = min(新增產能, 預計新增訂單)；另檢查現有閒置產能是否已足以接單。"""
    spare_now = v["current_capacity"] * (1 - v["utilization_rate"])
    new_out = min(v["added_capacity"], v["expected_orders"])
    revenue = new_out * v["unit_selling_price"]
    contribution = new_out * (v["unit_selling_price"] - v["unit_variable_cost"])
    note = ""
    if spare_now >= v["expected_orders"]:
        note = "目前閒置產能已足以消化預計新增訂單，擴產的必要性需再評估。"
    elif v["expected_orders"] > v["added_capacity"] + spare_now:
        note = "預計訂單超過新增產能與現有閒置產能，部分訂單可能接不下。"
    return {"spare_capacity_now": spare_now, "new_output": new_out, "incremental_revenue": revenue,
            "contribution": contribution,
            "contribution_margin": (contribution / revenue) if revenue else None, "note": note}


def company_metrics(v: Dict[str, Any], revenue: float, gross_margin: Optional[float],
                    dscr_value: Optional[float]) -> Dict[str, Optional[float]]:
    """與 engine.benchmark.firm_metrics 同一套口徑；缺資料的指標為 None。"""
    h = v.get("fs_history_3y") or {}
    prev = h.get("2024")
    ni = v.get("net_income")
    ta, te, tl = v.get("total_assets"), v.get("total_equity"), v.get("total_liabilities")
    out = {
        "revenue_growth": (revenue / prev - 1) if isinstance(prev, (int, float)) and prev else None,
        "gross_margin": gross_margin,
        "operating_margin": (v["operating_income"] / revenue) if isinstance(v.get("operating_income"), (int, float)) and revenue else None,
        "roa": (ni / ta) if isinstance(ni, (int, float)) and ta else None,
        "roe": (ni / te) if isinstance(ni, (int, float)) and te and te > 0 else None,
        "dscr": dscr_value,
        "current_ratio": (v["current_assets"] / v["current_liabilities"]) if v.get("current_assets") and v.get("current_liabilities") else None,
        "debt_ratio": (tl / ta) if isinstance(tl, (int, float)) and ta else None,
        "capacity_utilization": v.get("utilization_rate"),
        "ccc_days": None,
    }
    if all(isinstance(v.get(k), (int, float)) for k in ("accounts_receivable", "inventory", "accounts_payable")):
        out["ccc_days"] = ccc(v, revenue, gross_margin)["ccc"]
    elif all(isinstance(v.get(k), (int, float)) for k in ("receivable_days", "inventory_days", "payable_days")):
        out["ccc_days"] = v["receivable_days"] + v["inventory_days"] - v["payable_days"]
    return out


def evaluate_all(v: Dict[str, Any], declined: Optional[set] = None,
                 compute: Optional[Dict[str, Callable[[], Any]]] = None) -> List[Dict[str, Any]]:
    """所有分析的狀態；資料完整且有提供計算函式時附上 result。"""
    out = []
    for aid in ANALYSES:
        st = status(aid, v, declined)
        if st["complete"] and compute and aid in compute:
            st["result"] = compute[aid]()
        out.append(st)
    return out
