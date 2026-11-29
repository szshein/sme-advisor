"""資料可信度分數與規則式合理性檢查（第 4.8 節）。規則式警示不依賴 LLM，確保一定會出現。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.common import DEFAULTS

Warning = Dict[str, str]


def credibility_score(field_sources: Dict[str, str], field_labels: Dict[str, str],
                      key_fields: List[str], extra_default_labels: Optional[List[str]] = None,
                      industry_placeholder: bool = False) -> Dict[str, Any]:
    """可信度分數：100 起算，每個 default 來源的關鍵欄位 −10、llm 來源 −5，最低 20。

    extra_default_labels：不在題庫中、但同樣屬於預設／推估的關鍵數字（例如以區間中位數估計的年營收）。
    """
    defaults = [field_labels.get(f, f) for f in key_fields if field_sources.get(f) == "default"]
    llm = [field_labels.get(f, f) for f in key_fields if field_sources.get(f) == "llm"]
    defaults += list(extra_default_labels or [])
    score = max(20, 100 - 10 * len(defaults) - 5 * len(llm))
    level = "高" if score >= 75 else ("中" if score >= 50 else "低")

    notes: List[str] = []
    if defaults:
        tip = "、".join(defaults[:3])
        notes.append(f"您有 {len(defaults)} 項數字使用系統預設值，建議補上「{tip}」以提高準確度。")
    if llm:
        notes.append(f"有 {len(llm)} 項數字是系統從您的補充說明推斷，建議再確認：{'、'.join(llm)}。")
    if industry_placeholder:
        notes.append("產業參考值（毛利率、淨利率、成長率）目前為示意數據，正式版將以財政部同業利潤標準等公開資料更新。")
    if not notes:
        notes.append("您提供的關鍵數字相當完整，分析結果的參考價值較高。")
    return {"score": score, "level": level, "default_fields": defaults, "llm_fields": llm, "notes": notes}


def _fmt_ratio(x: float) -> str:
    return f"{x * 100:.0f}%"


def rule_warnings(kind: str, result: Dict[str, Any], params: Any, company: Any,
                  industry: Any) -> List[Warning]:
    """依計算結果產生規則式警示。每則含 severity（high/medium/low）、title、explanation。"""
    warnings: List[Warning] = []
    base = result["base"]
    pess = result["scenarios"]["pessimistic"]
    revenue = company.annual_revenue

    # 1. 營收年增率 > 產業參考成長率 2 倍
    if kind == "investment":
        increment = params.delta_revenue
    elif kind == "hiring":
        increment = base["details"]["annual_increment_revenue"]
    else:
        increment = params.delta_revenue
    if revenue > 0 and increment > 0:
        growth = increment / revenue
        ref = industry.revenue_growth_ref
        if growth > ref * 2:
            warnings.append({
                "severity": "medium",
                "title": "成長假設偏樂觀",
                "explanation": f"您預估營收增加約 {_fmt_ratio(growth)}，高於產業參考成長率（{_fmt_ratio(ref)}）的 2 倍，建議確認是否已有訂單或客戶支撐。",
            })

    # 2. 回收期 > 設備耐用年限
    if kind == "investment":
        payback = base["metrics"]["payback"]
        if payback is None or payback > params.life_years:
            warnings.append({
                "severity": "high",
                "title": "設備報廢前可能無法回收",
                "explanation": f"以目前假設，投資在 {params.life_years:.0f} 年耐用年限內" + ("無法回收成本。" if payback is None else f"需約 {payback:.1f} 年才能回收。"),
            })

    # 3. 悲觀情境 DSCR < 1
    pess_dscr = pess["metrics"].get("dscr")
    if pess_dscr is not None and pess_dscr < DEFAULTS["dscr_yellow"]:
        warnings.append({
            "severity": "high",
            "title": "若營收不如預期，可能無法如期還款",
            "explanation": f"悲觀情境下償債能力（DSCR）約 {pess_dscr:.2f}，低於 1 代表賺的錢不夠付當年的貸款本息。",
        })

    # 4. 最低現金水位 < 安全水位
    cash = base["cash"]
    if cash["first_below_month"] is not None:
        month = cash["first_below_month"]
        when = "一開始" if month == 0 else f"第 {month} 個月"
        warnings.append({
            "severity": "high" if cash["min_cash"] < 0 else "medium",
            "title": f"現金可能在{when}吃緊",
            "explanation": "基準情境下，現金水位會低於安全水位（3 個月固定支出），建議預留週轉額度或調整付款時程。",
        })
    else:
        pess_cash = pess["cash"]
        if pess_cash["first_below_month"] is not None:
            warnings.append({
                "severity": "low",
                "title": f"悲觀情境下現金可能在第 {pess_cash['first_below_month']} 個月吃緊",
                "explanation": "若營收不如預期，現金會低於安全水位，建議事先準備備用額度。",
            })

    # 5. 借款金額 > 年營收 50%
    loan = 0.0
    if kind == "investment":
        loan = params.loan_amount
    elif kind == "financing":
        loan = params.amount
    if revenue > 0 and loan > revenue * 0.5:
        warnings.append({
            "severity": "medium",
            "title": "借款規模相對營收偏高",
            "explanation": f"本次借款約為年營收的 {_fmt_ratio(loan / revenue)}，超過 50%，銀行審核時會特別留意還款來源。",
        })

    # 6. 增聘後損益兩平營收 > 現有每人平均產值 1.5 倍
    if kind == "hiring":
        breakeven = base["metrics"]["breakeven_revenue"]
        avg = base["details"]["avg_output_per_person"]
        if breakeven is not None and avg > 0 and breakeven > avg * 1.5:
            warnings.append({
                "severity": "medium",
                "title": "新人的業績目標可能過高",
                "explanation": "新人每月需要帶來的營收，超過公司目前每人平均產值的 1.5 倍。",
            })

    order = {"high": 0, "medium": 1, "low": 2}
    warnings.sort(key=lambda w: order[w["severity"]])
    return warnings


# ---------------------------------------------------------------------------
# 燈號
# ---------------------------------------------------------------------------
def metric_light(kind: str, metric_id: str, value: Optional[float], result: Dict[str, Any], params: Any) -> str:
    """單一指標的燈號：green / yellow / red / neutral。"""
    base = result["base"]
    if metric_id == "dscr":
        if value is None:
            return "green" if not base["details"].get("has_debt") else "neutral"
        if value >= DEFAULTS["dscr_green"]:
            return "green"
        return "yellow" if value >= DEFAULTS["dscr_yellow"] else "red"
    if metric_id == "npv":
        return "green" if value is not None and value > 0 else "red"
    if metric_id == "irr":
        if value is None:
            return "red"
        rate = DEFAULTS["discount_rate"]
        return "green" if value >= rate + 0.02 else ("yellow" if value >= rate else "red")
    if metric_id == "payback":
        if value is None:
            return "red"
        life = params.life_years
        return "green" if value <= life * 0.6 else ("yellow" if value <= life else "red")
    if metric_id == "min_cash":
        safety = base["cash"]["safety_level"]
        if value is None:
            return "neutral"
        return "green" if value >= safety else ("yellow" if value >= 0 else "red")
    if metric_id == "monthly_cost":
        monthly_ocf = base["details"]["existing_ocf"] / 12
        if monthly_ocf <= 0:
            return "red"
        ratio = (value or 0) / monthly_ocf
        return "green" if ratio < 0.5 else ("yellow" if ratio < 1.0 else "red")
    if metric_id == "breakeven_revenue" and kind == "hiring":
        expected = base["details"]["expected_revenue_per_person"]
        if value is None:
            return "red"
        return "green" if expected >= value * 1.2 else ("yellow" if expected >= value else "red")
    if metric_id == "runway_months":
        if value is None:
            return "green"
        return "yellow" if value >= 6 else "red"
    if metric_id == "one_year_net":
        cost = base["metrics"]["monthly_cost"]
        if value is None:
            return "neutral"
        return "green" if value >= 0 else ("yellow" if value >= -3 * cost else "red")
    return "neutral"


def overall_light(kind: str, result: Dict[str, Any]) -> str:
    """整體燈號。"""
    base = result["base"]["metrics"]
    pess = result["scenarios"]["pessimistic"]["metrics"]
    cash = result["base"]["cash"]
    pess_cash = result["scenarios"]["pessimistic"]["cash"]
    base_dscr, pess_dscr = base.get("dscr"), pess.get("dscr")
    cash_tight = cash["first_below_month"] is not None

    if kind == "investment":
        if base["npv"] <= 0 or (base_dscr is not None and base_dscr < 1.0) or cash["min_cash"] < 0:
            return "red"
        if (pess_dscr is not None and pess_dscr < DEFAULTS["dscr_green"]) or cash_tight:
            return "yellow"
        return "green"
    if kind == "hiring":
        steady = result["base"]["details"]["steady_monthly_net"]
        if steady < 0 or cash["min_cash"] < 0:
            return "red"
        if base["one_year_net"] < 0 or cash_tight or pess_cash["first_below_month"] is not None:
            return "yellow"
        return "green"
    # financing
    if (base_dscr is not None and base_dscr < 1.0) or cash["min_cash"] < 0:
        return "red"
    if (base_dscr is not None and base_dscr < DEFAULTS["dscr_green"]) or cash_tight or \
            (pess_dscr is not None and pess_dscr < 1.0):
        return "yellow"
    return "green"
