"""擴廠／產線、購買設備（第 4.3 節）。"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from engine.common import (
    DEFAULTS, amortization_schedule, annual_debt_service, annual_ramp, cash_summary,
    discounted_payback, dscr, existing_operating_cash_flow, irr, monthly_payment_at,
    npv, payback_period, ramp_factor, safety_level, simulate_cash,
)
from models.schemas import InvestmentParams


def analyze_investment(p: InvestmentParams) -> Dict[str, Any]:
    """計算投資案的 NPV、IRR、回收期、損益兩平營收、DSCR 與 24 個月現金水位。

    公式：
      D = capex / 耐用年限
      EBIT_t = ΔR_t × m − ΔF − D
      OCF_t = EBIT_t × (1 − 稅率) + D
      CF_0 = −capex，CF_t = OCF_t
      損益兩平增量營收 = (ΔF + D) / m
      DSCR_t = (現有營業現金流 + EBITDA 增量_t) / (現有年還款 + 新貸款年還款_t)
    """
    a = p.adjust
    m = a.margin(p.gross_margin)
    delta_r = p.delta_revenue * a.revenue_factor
    delta_f = p.delta_fixed * a.cost_factor
    rate = p.loan_rate + a.rate_add
    dep = p.capex / p.life_years
    tax = p.tax_rate

    # ---- 年度現金流 ----
    cashflows: List[float] = [-p.capex]
    yearly: List[Dict[str, float]] = []
    for year in range(1, p.horizon_years + 1):
        ramp = annual_ramp(year, a.ramp_delay_months)
        d_t = dep if year <= p.life_years else 0.0
        rev_t = delta_r * ramp
        ebitda_t = rev_t * m - delta_f
        ebit_t = ebitda_t - d_t
        ocf_t = ebit_t * (1 - tax) + d_t
        cashflows.append(ocf_t)
        yearly.append({"year": year, "revenue": rev_t, "ebitda": ebitda_t, "ebit": ebit_t, "ocf": ocf_t})

    npv_value = npv(p.discount_rate, cashflows)
    irr_value = irr(cashflows)
    payback = payback_period(cashflows)
    d_payback = discounted_payback(p.discount_rate, cashflows)
    breakeven_revenue = (delta_f + dep) / m if m > 0 else None

    # ---- 償債能力 ----
    ctx = p.ctx
    existing_ocf = existing_operating_cash_flow(ctx.annual_revenue * a.revenue_factor, ctx.net_margin)
    existing_ds = ctx.existing_monthly_payment * 12
    schedule = amortization_schedule(p.loan_amount, rate, p.loan_years) if p.loan_amount > 0 else []
    dscr_by_year: List[Optional[float]] = []
    loan_years_in_horizon = min(math.ceil(p.loan_years), p.horizon_years)
    for row in yearly:
        year = int(row["year"])
        new_ds = annual_debt_service(schedule, year) if schedule else 0.0
        if year <= max(loan_years_in_horizon, 1):
            dscr_by_year.append(dscr(existing_ocf + row["ebitda"], existing_ds + new_ds))
    valid = [v for v in dscr_by_year if v is not None]
    dscr_min = min(valid) if valid else None
    has_debt = bool(schedule) or existing_ds > 0

    # ---- 24 個月現金水位 ----
    months = int(DEFAULTS["sim_months"])
    start_cash = ctx.cash - (p.capex - p.loan_amount)
    flows: List[float] = []
    for month in range(1, months + 1):
        rev_m = delta_r * ramp_factor(month, a.ramp_delay_months) / 12
        d_m = dep / 12 if month <= p.life_years * 12 else 0.0
        ebit_m = rev_m * m - delta_f / 12 - d_m
        incr_ocf_m = ebit_m * (1 - tax) + d_m
        flow = existing_ocf / 12 - ctx.existing_monthly_payment + incr_ocf_m - monthly_payment_at(schedule, month)
        flows.append(flow)
    balances = simulate_cash(start_cash, flows)
    safety = safety_level(ctx.monthly_fixed_cost)
    summary = cash_summary(start_cash, balances, safety)

    return {
        "metrics": {
            "npv": npv_value,
            "irr": irr_value,
            "payback": payback,
            "discounted_payback": d_payback,
            "breakeven_revenue": breakeven_revenue,
            "dscr": dscr_min if has_debt else None,
            "dscr_year1": dscr_by_year[0] if dscr_by_year else None,
            "min_cash": summary["min_cash"],
        },
        "details": {
            "cashflows": cashflows,
            "yearly": yearly,
            "dscr_by_year": dscr_by_year,
            "depreciation": dep,
            "effective_margin": m,
            "loan_rate": rate,
            "monthly_payment": monthly_payment_at(schedule, 1),
            "total_interest": sum(r["interest"] for r in schedule),
            "existing_ocf": existing_ocf,
            "existing_debt_service": existing_ds,
            "equity_outlay": p.capex - p.loan_amount,
            "has_debt": has_debt,
        },
        "cash": {
            "start": start_cash,
            "balances": balances,
            "safety_level": safety,
            **summary,
        },
    }
