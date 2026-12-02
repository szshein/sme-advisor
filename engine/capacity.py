"""企業財務健康度與可負擔借款金額（Phase 2：貸款反推）。

依 SME_Advisor_Agent_Coding_Spec 工作表 6 的 interest_coverage、liquidity_ratios、leverage、dscr、affordable_payment。
本模組只做確定性計算，不呼叫 LLM；結果是依償債能力反推的理論數字，不代表銀行核貸額度。

規則：
- 未知資料不當成 0：缺值時該指標回傳「無法計算」並說明缺什麼。
- 分母為 0 或指標不具經濟意義時標示「不適用」。
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

TERMS_MONTHS: List[int] = [36, 60, 84, 120]


def _known(values: Dict[str, Any], key: str) -> Optional[float]:
    x = values.get(key)
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _metric(value: Optional[float], status: str = "ok", note: str = "") -> Dict[str, Any]:
    return {"value": value, "status": status, "note": note}


# ---------------------------------------------------------------------------
# 財務健康度
# ---------------------------------------------------------------------------
def financial_health(values: Dict[str, Any], existing_annual_debt_service: Optional[float] = None) -> Dict[str, Dict[str, Any]]:
    """values 使用 Excel field_id。回傳 metric → {value, status: ok/na/missing, note}。"""
    oi = _known(values, "operating_income")
    interest = _known(values, "interest_expense")
    dep = _known(values, "depreciation")
    ca, cl = _known(values, "current_assets"), _known(values, "current_liabilities")
    inv, prepaid = _known(values, "inventory"), _known(values, "prepaid_expenses")
    ta, te = _known(values, "total_assets"), _known(values, "total_equity")
    tl = _known(values, "total_liabilities")
    tl_note = ""
    if tl is None and ta is not None and te is not None:
        tl, tl_note = ta - te, "總負債以總資產 − 股東權益推算（需為同一基準日）。"

    out: Dict[str, Dict[str, Any]] = {}
    if oi is None or interest is None:
        out["interest_coverage"] = _metric(None, "missing", "需要營業利益與利息費用。")
    elif interest <= 0:
        out["interest_coverage"] = _metric(None, "na", "沒有利息費用，不適用。")
    else:
        out["interest_coverage"] = _metric(oi / interest)

    if ca is None or cl is None:
        out["current_ratio"] = _metric(None, "missing", "需要流動資產與流動負債。")
        out["quick_ratio"] = _metric(None, "missing", "需要流動資產、流動負債、存貨與預付款項。")
    elif cl <= 0:
        out["current_ratio"] = _metric(None, "na", "流動負債為 0，不適用。")
        out["quick_ratio"] = _metric(None, "na", "流動負債為 0，不適用。")
    else:
        out["current_ratio"] = _metric(ca / cl)
        if inv is None or prepaid is None:
            out["quick_ratio"] = _metric(None, "missing", "速動項目（存貨、預付款項）不完整，只顯示流動比率。")
        else:
            out["quick_ratio"] = _metric((ca - inv - prepaid) / cl)

    if tl is None or ta is None:
        out["debt_ratio"] = _metric(None, "missing", "需要總負債（或股東權益）與總資產。")
    elif ta <= 0:
        out["debt_ratio"] = _metric(None, "na", "總資產小於或等於 0，不適用。")
    else:
        out["debt_ratio"] = _metric(tl / ta, note=tl_note)

    if tl is None or te is None:
        out["debt_to_equity"] = _metric(None, "missing", "需要總負債與股東權益。")
    elif te <= 0:
        out["debt_to_equity"] = _metric(None, "na", "股東權益小於或等於 0（淨值為負），不適用。")
    else:
        out["debt_to_equity"] = _metric(tl / te, note=tl_note)

    if oi is None or dep is None:
        out["dscr"] = _metric(None, "missing", "需要營業利益與折舊。")
    elif existing_annual_debt_service is None or existing_annual_debt_service <= 0:
        out["dscr"] = _metric(None, "na", "目前沒有借款本息支出，不適用。")
    else:
        out["dscr"] = _metric((oi + dep) / existing_annual_debt_service,
                              note="以「營業利益＋折舊」近似可供償債現金流。")
    return out


HEALTH_LABELS = {
    "interest_coverage": ("利息保障倍數", "營業利益 ÷ 利息費用", "倍"),
    "current_ratio": ("流動比率", "流動資產 ÷ 流動負債", "倍"),
    "quick_ratio": ("速動比率", "（流動資產 − 存貨 − 預付款項）÷ 流動負債", "倍"),
    "debt_ratio": ("負債比", "總負債 ÷ 總資產", "%"),
    "debt_to_equity": ("負債權益比", "總負債 ÷ 股東權益", "倍"),
    "dscr": ("DSCR（償債覆蓋率）", "可供償債現金流 ÷ 既有年度本息", "倍"),
}


# 每個指標需要的欄位：任一組湊齊即可計算（總負債可由總資產 − 股東權益推算）
METRIC_INPUTS: Dict[str, List[set]] = {
    "interest_coverage": [{"operating_income", "interest_expense"}],
    "current_ratio": [{"current_assets", "current_liabilities"}],
    "quick_ratio": [{"current_assets", "current_liabilities", "inventory", "prepaid_expenses"}],
    "debt_ratio": [{"total_assets", "total_liabilities"}, {"total_assets", "total_equity"}],
    "debt_to_equity": [{"total_equity", "total_liabilities"}, {"total_equity", "total_assets"}],
    "dscr": [{"operating_income", "depreciation"}],
}


def applicable_metrics(field_ids) -> List[str]:
    """某個諮詢項目會蒐集的進階欄位，能算出哪些健康度指標（依 HEALTH_LABELS 順序）。"""
    ids = set(field_ids)
    return [m for m, groups in METRIC_INPUTS.items() if any(g <= ids for g in groups)]


def health_light(metric: str, value: Optional[float]) -> str:
    """示意燈號（一般參考水準，不代表銀行授信標準）。"""
    if value is None:
        return "neutral"
    good, ok = {"interest_coverage": (3.0, 1.5), "current_ratio": (1.5, 1.0), "quick_ratio": (1.0, 0.7),
                "dscr": (1.25, 1.0)}.get(metric, (None, None))
    if good is not None:
        return "green" if value >= good else ("yellow" if value >= ok else "red")
    if metric == "debt_ratio":
        return "green" if value <= 0.5 else ("yellow" if value <= 0.7 else "red")
    if metric == "debt_to_equity":
        return "green" if value <= 1.0 else ("yellow" if value <= 2.0 else "red")
    return "neutral"


# ---------------------------------------------------------------------------
# 可負擔月付額與借款本金
# ---------------------------------------------------------------------------
def affordable_payment(annual_cfads: float, existing_annual_debt_service: float, target_dscr: float) -> float:
    """可負擔新增月付額 = max(0, (年度可供償債現金流 ÷ 目標 DSCR − 既有年度本息) ÷ 12)。"""
    if target_dscr <= 0:
        raise ValueError("目標 DSCR 必須大於 0")
    return max(0.0, (annual_cfads / target_dscr - existing_annual_debt_service) / 12)


def borrowing_capacity(monthly_payment: float, annual_rate: float, months: int) -> float:
    """本息平均攤還下，月付額可支撐的借款本金：P = PMT × (1 − (1 + r)^−n) ÷ r；零利率時 P = PMT × n。"""
    if months <= 0:
        raise ValueError("還款月數必須大於 0")
    if monthly_payment <= 0:
        return 0.0
    r = annual_rate / 12
    if r == 0:
        return monthly_payment * months
    return monthly_payment * (1 - (1 + r) ** (-months)) / r


def max_amount_passing(check: Callable[[float], bool], upper: float, iterations: int = 40) -> float:
    """在 [0, upper] 之間找出通過檢查的最大金額（檢查需隨金額單調變差）。"""
    if upper <= 0 or check(upper):
        return max(upper, 0.0)
    lo, hi = 0.0, upper
    for _ in range(iterations):
        mid = (lo + hi) / 2
        if check(mid):
            lo = mid
        else:
            hi = mid
    return lo


def capacity_assessment(annual_cfads: float, existing_annual_debt_service: float, target_dscr: float,
                        annual_rate: float, terms_months: Sequence[int] = TERMS_MONTHS,
                        cash_check: Optional[Callable[[float, int, float], bool]] = None,
                        stress_cfads_drop: float = 0.20, stress_rate_add: float = 0.01) -> Dict[str, Any]:
    """反推各期限的參考借款本金，並（有提供 cash_check 時）以逐月現金水位驗證。

    cash_check(amount, months, rate) → 借這筆錢後，24 個月內現金是否都不低於安全水位。
    壓力測試：可供償債現金流下降 stress_cfads_drop、利率上升 stress_rate_add。
    """
    pmt = affordable_payment(annual_cfads, existing_annual_debt_service, target_dscr)
    stress_pmt = affordable_payment(annual_cfads * (1 - stress_cfads_drop), existing_annual_debt_service, target_dscr)
    rows = []
    for n in terms_months:
        theory = borrowing_capacity(pmt, annual_rate, n)
        row: Dict[str, Any] = {"months": n, "theory": theory,
                               "stress": borrowing_capacity(stress_pmt, annual_rate + stress_rate_add, n)}
        if cash_check is not None and theory > 0:
            ok = cash_check(theory, n, annual_rate)
            row["cash_ok"] = ok
            row["cash_safe_amount"] = theory if ok else max_amount_passing(lambda a: cash_check(a, n, annual_rate), theory)
        else:
            row["cash_ok"], row["cash_safe_amount"] = None, theory
        rows.append(row)
    return {
        "monthly_payment": pmt,
        "stress_monthly_payment": stress_pmt,
        "annual_cfads": annual_cfads,
        "existing_annual_debt_service": existing_annual_debt_service,
        "target_dscr": target_dscr,
        "rate": annual_rate,
        "stress": {"cfads_drop": stress_cfads_drop, "rate_add": stress_rate_add},
        "rows": rows,
    }
