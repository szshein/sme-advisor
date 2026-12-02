"""貸款、長短期融資（第 4.5 節）。"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from engine.common import (
    DEFAULTS, amortization_schedule, annual_debt_service, cash_summary, dscr,
    existing_operating_cash_flow, monthly_payment_at, safety_level, simulate_cash,
)
from models.schemas import FinancingParams

PURPOSES = ["週轉", "購置資產", "償還其他債務"]


def analyze_loan(p: FinancingParams) -> Dict[str, Any]:
    """計算單一貸款方案的月付額、總利息、DSCR 與 24 個月現金水位。

    假設：
      - 週轉：借款入帳後即用於備料／墊付（現金流出），之後 12 個月隨銷售平均回收；增量營收（若有）只發生在第 1 年。
      - 購置資產：借款入帳後即用於購買資產（現金流出），增量營收每年持續。
      - 償還其他債務：借款入帳後即用於還款；原債務減少的還款金額未納入（保守估計）。
      DSCR_第1年 = (現有營業現金流 + 增量 EBITDA) / (現有年還款 + 新貸款第 1 年還本付息)
    """
    a = p.adjust
    ctx = p.ctx
    m = a.margin(p.gross_margin)
    rate = p.rate + a.rate_add
    schedule = amortization_schedule(p.amount, rate, p.years)
    payment = monthly_payment_at(schedule, 1)
    total_interest = sum(row["interest"] for row in schedule)

    existing_ocf = existing_operating_cash_flow(ctx.annual_revenue * a.revenue_factor, ctx.net_margin)
    existing_ds = ctx.existing_monthly_payment * 12
    delta_ebitda_annual = p.delta_revenue * a.revenue_factor * m
    one_off = p.purpose == "週轉"

    def incr_in_month(month: int) -> float:
        if month <= a.ramp_delay_months:
            return 0.0
        if one_off and month > 12:
            return 0.0
        return delta_ebitda_annual / 12

    years_to_check = max(1, math.ceil(p.years))
    dscr_by_year: List[Optional[float]] = []
    for year in range(1, years_to_check + 1):
        incr = sum(incr_in_month(mo) for mo in range((year - 1) * 12 + 1, year * 12 + 1))
        dscr_by_year.append(dscr(existing_ocf + incr, existing_ds + annual_debt_service(schedule, year)))
    dscr_year1 = dscr_by_year[0]
    valid = [v for v in dscr_by_year if v is not None]
    dscr_min = min(valid) if valid else None

    months = int(DEFAULTS["sim_months"])
    start_cash = ctx.cash  # 借款入帳後即用於備料／購置資產／還款
    recovery = p.amount / 12 if one_off else 0.0  # 週轉資金隨銷售在 12 個月內回收
    flows = [
        existing_ocf / 12 - ctx.existing_monthly_payment + incr_in_month(mo) - monthly_payment_at(schedule, mo)
        + (recovery if mo <= 12 else 0.0)
        for mo in range(1, months + 1)
    ]
    balances = simulate_cash(start_cash, flows)
    safety = safety_level(ctx.monthly_fixed_cost)
    summary = cash_summary(start_cash, balances, safety)

    return {
        "metrics": {
            "monthly_payment": payment,
            "total_interest": total_interest,
            "dscr": dscr_min,
            "dscr_year1": dscr_year1,
            "min_cash": summary["min_cash"],
        },
        "details": {
            "rate": rate,
            "years": p.years,
            "amount": p.amount,
            "purpose": p.purpose,
            "dscr_by_year": dscr_by_year,
            "existing_ocf": existing_ocf,
            "existing_debt_service": existing_ds,
            "delta_ebitda_annual": delta_ebitda_annual,
            "has_debt": True,
            "schedule_preview": schedule[:12],
        },
        "cash": {
            "start": start_cash,
            "balances": balances,
            "safety_level": safety,
            **summary,
        },
    }


def compare_short_long(p: FinancingParams, long_years: Optional[float] = None, short_rate: Optional[float] = None,
                       long_rate: Optional[float] = None) -> Dict[str, Any]:
    """同金額下比較「短期週轉（1 年）」與「長期貸款（5–7 年）」，並依期限配合原則給出規則式建議。
    short_rate／long_rate 沒有提供時使用示意利率（DEFAULTS）。"""
    if long_years is None:
        long_years = p.years if p.years >= 3 else 5
    short_rate = DEFAULTS["rate_short"] if short_rate is None else short_rate
    long_rate = DEFAULTS["rate_long"] if long_rate is None else long_rate
    short = analyze_loan(p.model_copy(update={"years": 1, "rate": short_rate}))
    long_ = analyze_loan(p.model_copy(update={"years": long_years, "rate": long_rate}))

    safety = short["cash"]["safety_level"]
    short_dscr = short["metrics"]["dscr"]
    short_ok = (short_dscr is None or short_dscr >= DEFAULTS["dscr_yellow"]) and short["metrics"]["min_cash"] >= safety

    if p.purpose == "週轉":
        if short_ok:
            choice = "short"
            reason = "資金用途是短期週轉，依「短期週轉配短期資金」原則，建議以短期週轉金支應，利息成本較低，旺季收款後即可還清。"
        else:
            choice = "long"
            reason = "雖然用途是短期週轉，但 1 年內還清會讓償債能力或現金水位過緊，建議拉長期限或分段動用，降低每月還款壓力。"
    else:
        choice = "long"
        reason = "資金用於長期用途，依「長期資產配長期資金」原則，建議選擇中長期貸款，讓還款期間與資產效益期間相符。"

    return {
        "short": {"years": 1, "rate": short_rate, **short["metrics"]},
        "long": {"years": long_years, "rate": long_rate, **long_["metrics"]},
        "recommend": choice,
        "reason": reason,
    }
