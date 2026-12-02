"""把公司資料 + 假設組成各計算模組的參數，並整合 Step 4 的完整分析流程。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from content.question_bank import FIELD_LABELS, QUESTION_BANK, compute_defaults
from engine.common import DEFAULTS
from engine.credibility import credibility_score, metric_light, overall_light, rule_warnings
from engine.products import select_products
from engine.scenarios import engine_kind, run_full_analysis
from models.schemas import (
    Assumptions, AssumptionItem, BaseContext, CompanyProfile, FinancingParams, HiringParams,
    IndustryRef, InvestmentParams,
)


def build_context(company: CompanyProfile, industry: IndustryRef) -> BaseContext:
    return BaseContext(
        annual_revenue=company.annual_revenue,
        net_margin=industry.net_margin,
        monthly_fixed_cost=company.monthly_fixed_cost,
        cash=company.cash,
        existing_monthly_payment=company.existing_monthly_payment,
        years_operating=company.years_operating,
        employees=company.employees,
    )


def complete_assumptions(category: str, company: CompanyProfile, industry: IndustryRef,
                         assumptions: Assumptions) -> Assumptions:
    """題庫中沒有回答的欄位一律補上建議值，來源標記為 default。"""
    answers = {k: v.value for k, v in assumptions.items.items()}
    defaults = compute_defaults(category, company, industry, answers)
    items = dict(assumptions.items)
    for field, value in defaults.items():
        if field not in items:
            items[field] = AssumptionItem(value=value, source="default")
    return assumptions.model_copy(update={"items": items})


def build_params(category: str, company: CompanyProfile, industry: IndustryRef, assumptions: Assumptions):
    ctx = build_context(company, industry)
    g = assumptions.get
    kind = engine_kind(category)
    if kind == "investment":
        horizon = DEFAULTS["horizon_years_expansion"] if category == "擴廠或新增產線" else DEFAULTS["horizon_years"]
        capex = float(g("capex"))
        return InvestmentParams(
            ctx=ctx, capex=capex, delta_revenue=float(g("delta_revenue")),
            gross_margin=float(g("gross_margin")), delta_fixed=float(g("delta_fixed")),
            life_years=float(g("life_years")), horizon_years=int(horizon),
            loan_amount=min(float(g("loan_amount")), capex), loan_rate=float(g("loan_rate")),
            loan_years=float(g("loan_years")),
            discount_rate=DEFAULTS["discount_rate"], tax_rate=DEFAULTS["tax_rate"],
        )
    if kind == "hiring":
        return HiringParams(
            ctx=ctx, headcount=int(g("headcount")), monthly_salary=float(g("monthly_salary")),
            revenue_per_person=float(g("revenue_per_person")), ramp_months=int(g("ramp_months")),
            gross_margin=float(g("gross_margin")),
        )
    return FinancingParams(
        ctx=ctx, amount=float(g("amount")), purpose=str(g("purpose")), years=float(g("years")),
        rate=float(g("rate")), delta_revenue=float(g("delta_revenue")), gross_margin=float(g("gross_margin")),
    )


def analyze(category: str, company: CompanyProfile, industry: IndustryRef,
            assumptions: Assumptions, compare: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Step 4：組合假設 → 計算 → 規則檢查 → 可信度 → 燈號 → 產品對應。回傳可序列化的完整結果。"""
    assumptions = complete_assumptions(category, company, industry, assumptions)
    params = build_params(category, company, industry, assumptions)
    result = run_full_analysis(category, params, compare)
    kind = result["kind"]

    key_fields = [q["id"] for q in QUESTION_BANK[category] if q.get("key")]
    sources = {k: v.source for k, v in assumptions.items.items()}
    extra = ["年營收（以區間中位數估計）"] if company.revenue_is_estimated else []
    result["credibility"] = credibility_score(sources, FIELD_LABELS, key_fields, extra, industry.is_placeholder)
    if industry.source.startswith("財報"):
        result["credibility"]["notes"].append("毛利率與淨利率採用您上傳財報的實際數字；產業成長率仍為示意數據。")
    result["warnings"] = rule_warnings(kind, result, params, company, industry)
    result["metric_lights"] = {
        mid: metric_light(kind, mid, result["base"]["metrics"].get(mid), result, params)
        for mid in result["main_metrics"]
    }
    result["overall_light"] = overall_light(kind, result)
    result["products"] = select_products(category, result, params, company.years_operating, company.is_customer)
    result["assumptions"] = {
        k: {"value": v.value, "source": v.source, "label": FIELD_LABELS.get(k, k), "evidence": v.evidence}
        for k, v in assumptions.items.items()
    }
    result["params"] = params.model_dump()
    result["company"] = {**company.model_dump(), "annual_revenue": company.annual_revenue}
    result["industry"] = industry.model_dump()
    return result
