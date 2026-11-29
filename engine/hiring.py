"""增聘人員（第 4.4 節）。"""
from __future__ import annotations

from typing import Any, Dict, List

from engine.common import (
    DEFAULTS, cash_summary, dscr, existing_operating_cash_flow, safety_level, simulate_cash,
)
from models.schemas import HiringParams


def analyze_hiring(p: HiringParams) -> Dict[str, Any]:
    """計算增聘的每月新增成本、損益兩平營收、現金可撐月數與一年淨效益。

    公式：
      每人月成本 = 月薪 × 1.2（雇主附加成本）
      每月新增成本 = 人數 × 每人月成本
      損益兩平：每人每月需帶來的增量營收 = 每人月成本 / 毛利率
      每月淨現金流 = 現有月營業現金流 − 現有月還款 − 新增人事成本 + 新增毛利（到職滿 N 個月後）
      一年淨效益 = 12 個月增量毛利 − 12 個月新增人事成本
    """
    a = p.adjust
    ctx = p.ctx
    m = a.margin(p.gross_margin)
    cost_per_person = p.monthly_salary * DEFAULTS["labor_overhead"] * a.cost_factor
    monthly_cost = p.headcount * cost_per_person
    breakeven_per_person = cost_per_person / m if m > 0 else None
    revenue_pp = p.revenue_per_person * a.revenue_factor
    start_month = p.ramp_months + a.ramp_delay_months  # 這個月份之後才開始貢獻

    existing_ocf = existing_operating_cash_flow(ctx.annual_revenue * a.revenue_factor, ctx.net_margin)
    months = int(DEFAULTS["sim_months"])
    new_gp: List[float] = []
    flows: List[float] = []
    for month in range(1, months + 1):
        gp = p.headcount * revenue_pp * m if month > start_month else 0.0
        new_gp.append(gp)
        flows.append(existing_ocf / 12 - ctx.existing_monthly_payment - monthly_cost + gp)

    balances = simulate_cash(ctx.cash, flows)
    safety = safety_level(ctx.monthly_fixed_cost)
    summary = cash_summary(ctx.cash, balances, safety)
    first_below = summary["first_below_month"]
    # 現金可撐月數：跌破安全水位前的月數；24 個月內未跌破為 None（代表超過 24 個月）
    runway = None if first_below is None else max(first_below - 1, 0)

    one_year_net = sum(new_gp[:12]) - monthly_cost * 12
    steady_monthly_net = p.headcount * revenue_pp * m - monthly_cost
    avg_output_pp = ctx.annual_revenue / max(ctx.employees, 1) / 12

    existing_ds = ctx.existing_monthly_payment * 12
    dscr_value = dscr(existing_ocf - monthly_cost * 12 + sum(new_gp[:12]), existing_ds)

    return {
        "metrics": {
            "monthly_cost": monthly_cost,
            "breakeven_revenue": breakeven_per_person,
            "runway_months": runway,
            "one_year_net": one_year_net,
            "dscr": dscr_value,
            "min_cash": summary["min_cash"],
        },
        "details": {
            "cost_per_person": cost_per_person,
            "steady_monthly_net": steady_monthly_net,
            "avg_output_per_person": avg_output_pp,
            "expected_revenue_per_person": revenue_pp,
            "annual_increment_revenue": p.headcount * revenue_pp * 12,
            "effective_margin": m,
            "contribution_start_month": start_month + 1,
            "existing_ocf": existing_ocf,
            "has_debt": existing_ds > 0,
        },
        "cash": {
            "start": ctx.cash,
            "balances": balances,
            "safety_level": safety,
            **summary,
        },
    }
