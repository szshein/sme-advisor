"""共用財務函式與預設值。

本模組只做確定性計算，不得呼叫 LLM。所有預設值集中在 DEFAULTS，方便團隊調整。
金額單位一律為新台幣「元」，利率與比例一律為小數（0.035 = 3.5%）。
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

import numpy_financial as npf

# ---------------------------------------------------------------------------
# 預設值（第 4.1 節）
# ---------------------------------------------------------------------------
DEFAULTS: Dict[str, float] = {
    "horizon_years": 5,            # 分析期間（年）
    "horizon_years_expansion": 7,  # 擴廠／產線的分析期間（年）
    "discount_rate": 0.08,         # 折現率：中小企業資金成本概估
    "tax_rate": 0.20,              # 營利事業所得稅率
    "life_equipment": 5,           # 設備耐用年限（直線法、無殘值）
    "life_plant": 10,              # 廠房／產線耐用年限
    "ramp_first_year": 0.60,       # 營收爬坡：第 1 年達成預期增量的 60%
    "labor_overhead": 1.20,        # 雇主人事附加成本倍數（勞健保、勞退概估）
    "safety_months": 3,            # 現金安全水位 = 幾個月固定支出
    "dscr_green": 1.25,            # DSCR ≥ 1.25 綠燈
    "dscr_yellow": 1.00,           # 1.0 ≤ DSCR < 1.25 黃燈；< 1.0 紅燈
    "rate_short": 0.030,           # 短期週轉利率（示意值，需依華南實際產品更新）
    "rate_long": 0.035,            # 長期貸款利率（示意值，需依華南實際產品更新）
    "hiring_ramp_months": 3,       # 新人到職後幾個月開始貢獻
    "sim_months": 24,              # 現金水位模擬月數
}


# ---------------------------------------------------------------------------
# 折現與報酬
# ---------------------------------------------------------------------------
def npv(rate: float, cashflows: Sequence[float]) -> float:
    """淨現值。cashflows[0] 為第 0 期（不折現），之後每期折現一次。"""
    return float(sum(cf / (1.0 + rate) ** t for t, cf in enumerate(cashflows)))


def irr(cashflows: Sequence[float]) -> Optional[float]:
    """內部報酬率。現金流沒有正負號變化或無解時回傳 None。"""
    has_pos = any(cf > 0 for cf in cashflows)
    has_neg = any(cf < 0 for cf in cashflows)
    if not (has_pos and has_neg):
        return None
    value = npf.irr(list(cashflows))
    if value is None or not math.isfinite(value):
        return None
    return float(value)


def _payback(cashflows: Sequence[float]) -> Optional[float]:
    cumulative = 0.0
    for t, cf in enumerate(cashflows):
        previous = cumulative
        cumulative += cf
        if t > 0 and cumulative >= 0 and previous < 0:
            # 在第 t 期內線性內插
            return (t - 1) + (-previous / cf)
        if t == 0 and cumulative >= 0:
            return 0.0
    return None


def payback_period(cashflows: Sequence[float]) -> Optional[float]:
    """一般回收期（年，可為小數）。分析期間內無法回收回傳 None。"""
    return _payback(cashflows)


def discounted_payback(rate: float, cashflows: Sequence[float]) -> Optional[float]:
    """折現回收期（年，可為小數）。分析期間內無法回收回傳 None。"""
    discounted = [cf / (1.0 + rate) ** t for t, cf in enumerate(cashflows)]
    return _payback(discounted)


# ---------------------------------------------------------------------------
# 貸款
# ---------------------------------------------------------------------------
def annuity_payment(principal: float, annual_rate: float, years: float,
                    periods_per_year: int = 12) -> float:
    """本息平均攤還的每期還款額。"""
    n = int(round(years * periods_per_year))
    if principal <= 0 or n <= 0:
        return 0.0
    r = annual_rate / periods_per_year
    if r == 0:
        return principal / n
    return principal * r / (1.0 - (1.0 + r) ** (-n))


def amortization_schedule(principal: float, annual_rate: float, years: float,
                          periods_per_year: int = 12) -> List[Dict[str, float]]:
    """還款表：每期的還款額、利息、本金與期末餘額。"""
    n = int(round(years * periods_per_year))
    payment = annuity_payment(principal, annual_rate, years, periods_per_year)
    r = annual_rate / periods_per_year
    balance = principal
    rows: List[Dict[str, float]] = []
    for period in range(1, n + 1):
        interest = balance * r
        principal_part = payment - interest
        if period == n:  # 最後一期把尾差清掉
            principal_part = balance
            payment_this = principal_part + interest
        else:
            payment_this = payment
        balance = balance - principal_part
        rows.append({
            "period": period,
            "payment": payment_this,
            "interest": interest,
            "principal": principal_part,
            "balance": max(balance, 0.0),
        })
    return rows


def annual_debt_service(schedule: List[Dict[str, float]], year: int) -> float:
    """還款表中第 year 年（1 起算、每年 12 期）的還本付息合計。"""
    start, end = (year - 1) * 12, year * 12
    return float(sum(row["payment"] for row in schedule[start:end]))


def monthly_payment_at(schedule: List[Dict[str, float]], month: int) -> float:
    """第 month 個月（1 起算）的還款額；已還清回傳 0。"""
    if 1 <= month <= len(schedule):
        return schedule[month - 1]["payment"]
    return 0.0


# ---------------------------------------------------------------------------
# 現金流與償債能力
# ---------------------------------------------------------------------------
def existing_operating_cash_flow(annual_revenue: float, industry_net_margin: float) -> float:
    """現有年度營業現金流概估 = 年營收 × 產業淨利率（推估值）。"""
    return annual_revenue * industry_net_margin


def dscr(cash_available: float, debt_service: float) -> Optional[float]:
    """償債保障倍數 = 可用於還款的現金流 / 當年還本付息。沒有任何還款時回傳 None（代表無償債壓力）。"""
    if debt_service <= 0:
        return None
    return cash_available / debt_service


def dscr_light(value: Optional[float]) -> str:
    """DSCR 燈號：≥1.25 綠、1.0–1.25 黃、<1.0 紅；無還款視為綠。"""
    if value is None:
        return "green"
    if value >= DEFAULTS["dscr_green"]:
        return "green"
    if value >= DEFAULTS["dscr_yellow"]:
        return "yellow"
    return "red"


def ramp_factor(month: int, delay_months: int = 0,
                first_year_ratio: float = DEFAULTS["ramp_first_year"]) -> float:
    """第 month 個月（1 起算）的營收達成率：延後期間 0，之後 12 個月為爬坡比例，再之後 100%。"""
    if month <= delay_months:
        return 0.0
    if month <= delay_months + 12:
        return first_year_ratio
    return 1.0


def annual_ramp(year: int, delay_months: int = 0,
                first_year_ratio: float = DEFAULTS["ramp_first_year"]) -> float:
    """第 year 年的平均營收達成率（由每月達成率平均而來）。"""
    months = range((year - 1) * 12 + 1, year * 12 + 1)
    return sum(ramp_factor(m, delay_months, first_year_ratio) for m in months) / 12.0


def simulate_cash(start_cash: float, monthly_flows: Sequence[float]) -> List[float]:
    """從期初現金開始，逐月加上淨現金流，回傳每月期末現金。"""
    balances: List[float] = []
    cash = start_cash
    for flow in monthly_flows:
        cash += flow
        balances.append(cash)
    return balances


def cash_summary(start_cash: float, balances: Sequence[float], safety_level: float) -> Dict[str, Optional[float]]:
    """現金走勢摘要：最低點、最低點月份、第一次跌破安全水位的月份（從未跌破為 None）。"""
    all_points = [start_cash] + list(balances)
    min_cash = min(all_points)
    min_month = all_points.index(min_cash)
    first_below = None
    for month, value in enumerate(all_points):
        if value < safety_level:
            first_below = month
            break
    return {"min_cash": min_cash, "min_month": min_month, "first_below_month": first_below}


def safety_level(monthly_fixed_cost: float) -> float:
    """現金安全水位 = 固定支出 × 安全月數。"""
    return monthly_fixed_cost * DEFAULTS["safety_months"]
