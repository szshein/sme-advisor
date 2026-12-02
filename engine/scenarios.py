"""三情境、敏感度分析與統一的分析入口（第 4.6、4.7 節）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Union

from engine.financing import analyze_loan, compare_short_long
from engine.hiring import analyze_hiring
from engine.investment import analyze_investment
from models.schemas import FinancingParams, HiringParams, InvestmentParams, ScenarioAdjust

Params = Union[InvestmentParams, HiringParams, FinancingParams]

SCENARIOS: Dict[str, ScenarioAdjust] = {
    "optimistic": ScenarioAdjust(revenue_factor=1.15, cost_factor=0.95),
    "base": ScenarioAdjust(),
    "pessimistic": ScenarioAdjust(revenue_factor=0.80, cost_factor=1.10, ramp_delay_months=6, rate_add=0.01),
}
SCENARIO_LABELS = {"optimistic": "樂觀", "base": "基準", "pessimistic": "悲觀"}

# 各類別在報告中呈現的主要指標（依序）
MAIN_METRICS: Dict[str, List[str]] = {
    "investment": ["npv", "irr", "payback", "dscr"],
    "hiring": ["monthly_cost", "breakeven_revenue", "runway_months", "one_year_net"],
    "financing": ["monthly_payment", "total_interest", "dscr", "min_cash"],
}
# 敏感度分析的目標指標
SENSITIVITY_TARGET = {"investment": "npv", "hiring": "one_year_net", "financing": "dscr"}


def engine_kind(category: str) -> str:
    """把諮詢項目對應到計算模組。"""
    if category in ("擴廠或新增產線", "購買設備"):
        return "investment"
    if category == "增聘人員":
        return "hiring"
    return "financing"


def _analyze(kind: str, params: Params) -> Dict[str, Any]:
    if kind == "investment":
        return analyze_investment(params)  # type: ignore[arg-type]
    if kind == "hiring":
        return analyze_hiring(params)  # type: ignore[arg-type]
    return analyze_loan(params)  # type: ignore[arg-type]


def run_scenarios(kind: str, params: Params) -> Dict[str, Dict[str, Any]]:
    """每個情境以調整係數重新跑完整計算，回傳同樣結構的結果。"""
    return {name: _analyze(kind, params.model_copy(update={"adjust": adj})) for name, adj in SCENARIOS.items()}


def _sensitivity_vars(kind: str, params: Params) -> List[Dict[str, Any]]:
    """回傳 [(顯示名稱, 修改函式)]：每個函式接收倍數、回傳新的參數。"""
    def upd(**kw):
        return params.model_copy(update=kw)

    def margin(f: float) -> float:
        return min(params.gross_margin * f, 0.95)  # type: ignore[union-attr]

    if kind == "investment":
        p: InvestmentParams = params  # type: ignore[assignment]
        return [
            {"name": "預期增量營收", "fn": lambda f: upd(delta_revenue=p.delta_revenue * f)},
            {"name": "毛利率", "fn": lambda f: upd(gross_margin=margin(f))},
            {"name": "投資金額", "fn": lambda f: upd(capex=p.capex * f, loan_amount=min(p.loan_amount, p.capex * f))},
            {"name": "貸款利率", "fn": lambda f: upd(loan_rate=p.loan_rate * f)},
        ]
    if kind == "hiring":
        h: HiringParams = params  # type: ignore[assignment]
        return [
            {"name": "每人帶來的營收", "fn": lambda f: upd(revenue_per_person=h.revenue_per_person * f)},
            {"name": "毛利率", "fn": lambda f: upd(gross_margin=margin(f))},
            {"name": "人事成本（月薪）", "fn": lambda f: upd(monthly_salary=h.monthly_salary * f)},
        ]
    fp: FinancingParams = params  # type: ignore[assignment]
    if fp.delta_revenue > 0:
        revenue_var = {"name": "增量營收", "fn": lambda f: upd(delta_revenue=fp.delta_revenue * f)}
    else:
        revenue_var = {"name": "公司營收",
                       "fn": lambda f: upd(ctx=fp.ctx.model_copy(update={"annual_revenue": fp.ctx.annual_revenue * f}))}
    return [
        revenue_var,
        {"name": "毛利率", "fn": lambda f: upd(gross_margin=margin(f))},
        {"name": "借款金額", "fn": lambda f: upd(amount=fp.amount * f)},
        {"name": "貸款利率", "fn": lambda f: upd(rate=fp.rate * f)},
    ]


def sensitivity(kind: str, params: Params, change: float = 0.20) -> Dict[str, Any]:
    """主要假設各變動 ±change，回傳龍捲風圖資料（依影響幅度由大到小排序）。"""
    target = SENSITIVITY_TARGET[kind]
    base_value = _analyze(kind, params)["metrics"].get(target)
    rows: List[Dict[str, Any]] = []
    if base_value is None:
        return {"target": target, "base": None, "rows": rows}
    for var in _sensitivity_vars(kind, params):
        low = _analyze(kind, var["fn"](1 - change))["metrics"].get(target)
        high = _analyze(kind, var["fn"](1 + change))["metrics"].get(target)
        low = base_value if low is None else low
        high = base_value if high is None else high
        rows.append({
            "variable": var["name"],
            "low_value": low, "high_value": high,
            "low_delta": low - base_value, "high_delta": high - base_value,
            "impact": max(abs(low - base_value), abs(high - base_value)),
        })
    rows.sort(key=lambda r: r["impact"], reverse=True)
    return {"target": target, "base": base_value, "change": change, "rows": rows}


def better_loan_term(kind: str, params: Params, target_dscr: float = 1.0,
                     max_years: int = 10) -> Optional[Dict[str, Any]]:
    """悲觀情境 DSCR 不足時，試算拉長貸款年限後的 DSCR；找到能達標的最短年限。"""
    if kind == "investment":
        years_field, current = "loan_years", params.loan_years  # type: ignore[union-attr]
        if params.loan_amount <= 0:  # type: ignore[union-attr]
            return None
    elif kind == "financing":
        years_field, current = "years", params.years  # type: ignore[union-attr]
    else:
        return None
    pess = SCENARIOS["pessimistic"]
    current_dscr = _analyze(kind, params.model_copy(update={"adjust": pess}))["metrics"]["dscr"]
    if current_dscr is None or current_dscr >= target_dscr:
        return None
    best = None
    for years in range(int(current) + 1, max_years + 1):
        trial = params.model_copy(update={years_field: years})
        pess_result = _analyze(kind, trial.model_copy(update={"adjust": pess}))
        base_result = _analyze(kind, trial)
        best = {
            "years": years,
            "dscr_pess": pess_result["metrics"]["dscr"],
            "dscr_base": base_result["metrics"]["dscr"],
            "monthly_payment": base_result["details"].get("monthly_payment",
                                                           base_result["metrics"].get("monthly_payment")),
            "current_years": current,
            "current_dscr_pess": current_dscr,
            "reaches_target": False,
        }
        if best["dscr_pess"] is not None and best["dscr_pess"] >= target_dscr:
            best["reaches_target"] = True
            break
    return best


def run_full_analysis(category: str, params: Params, compare: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Step 4 的完整計算：基準、三情境、敏感度、（融資）長短期比較、（有貸款）年限建議。"""
    kind = engine_kind(category)
    scenarios = run_scenarios(kind, params)
    result: Dict[str, Any] = {
        "category": category,
        "kind": kind,
        "main_metrics": MAIN_METRICS[kind],
        "base": scenarios["base"],
        "scenarios": scenarios,
        "sensitivity": sensitivity(kind, params),
        "loan_term_suggestion": better_loan_term(kind, params),
        "comparison": None,
    }
    if kind == "financing":
        result["comparison"] = compare_short_long(params, **(compare or {}))  # type: ignore[arg-type]
    return result


def loan_trial(kind: str, params: Dict[str, Any], base_result: Dict[str, Any],
               amount: float, years: float, rate: float) -> Dict[str, Any]:
    """Step 6 貸款試算：調整金額、年限、利率後，重新計算月付額、總利息與調整後 DSCR（基準情境）。"""
    from engine.common import amortization_schedule, annual_debt_service, dscr, existing_operating_cash_flow

    if kind == "investment":
        p = InvestmentParams(**params)
        trial = p.model_copy(update={"loan_amount": min(amount, p.capex), "loan_years": years, "loan_rate": rate,
                                     "adjust": ScenarioAdjust()})
        r = analyze_investment(trial)
        return {"monthly_payment": r["details"]["monthly_payment"], "total_interest": r["details"]["total_interest"],
                "dscr": r["metrics"]["dscr"], "capped_amount": trial.loan_amount}
    if kind == "financing":
        p = FinancingParams(**params)
        r = analyze_loan(p.model_copy(update={"amount": amount, "years": years, "rate": rate,
                                              "adjust": ScenarioAdjust()}))
        return {"monthly_payment": r["metrics"]["monthly_payment"], "total_interest": r["metrics"]["total_interest"],
                "dscr": r["metrics"]["dscr"], "capped_amount": amount}
    # 增聘：以週轉金支應人事成本的情境；可用現金流 = 現有營業現金流 + 第一年增聘淨效益
    h = HiringParams(**params)
    schedule = amortization_schedule(amount, rate, years)
    payment = schedule[0]["payment"] if schedule else 0.0
    existing_ocf = existing_operating_cash_flow(h.ctx.annual_revenue, h.ctx.net_margin)
    cash_available = existing_ocf + base_result["base"]["metrics"]["one_year_net"]
    ds = h.ctx.existing_monthly_payment * 12 + annual_debt_service(schedule, 1)
    return {"monthly_payment": payment, "total_interest": sum(x["interest"] for x in schedule),
            "dscr": dscr(cash_available, ds), "capped_amount": amount}


def default_trial_amount(result: Dict[str, Any]) -> float:
    """試算的預設借款金額：投資案用貸款金額、融資用借款金額、增聘用 6 個月新增人事成本。"""
    p = result["params"]
    if result["kind"] == "investment":
        return float(p["loan_amount"] or p["capex"] * 0.8)
    if result["kind"] == "financing":
        return float(p["amount"])
    return float(result["base"]["metrics"]["monthly_cost"]) * 6
