"""數字顯示格式：金額一律加千分位，100 萬以上顯示為「XXX 萬元」。"""
from __future__ import annotations

from typing import Optional


def fmt_money(value: Optional[float], unit: str = "元") -> str:
    if value is None:
        return "—"
    sign = "−" if value < 0 else ""
    v = abs(value)
    if v >= 1_000_000:
        wan = v / 10_000
        text = f"{wan:,.0f}" if wan >= 1000 else f"{wan:,.1f}".rstrip("0").rstrip(".")
        return f"{sign}{text} 萬{unit}"
    return f"{sign}{v:,.0f} {unit}"


def fmt_pct(value: Optional[float], digits: int = 1) -> str:
    if value is None:
        return "無法計算"
    return f"{value * 100:.{digits}f}%"


def fmt_ratio(value: Optional[float]) -> str:
    if value is None:
        return "無還款"
    return f"{value:.2f}"


def fmt_years(value: Optional[float]) -> str:
    if value is None:
        return "期間內無法回收"
    return f"{value:.1f} 年"


def fmt_months(value: Optional[float]) -> str:
    if value is None:
        return "超過 24 個月"
    return f"{value:.0f} 個月"


METRIC_META = {
    # metric_id: (名稱, 格式函式)
    "npv": ("淨現值 NPV", fmt_money),
    "irr": ("內部報酬率 IRR", fmt_pct),
    "payback": ("回收期", fmt_years),
    "dscr": ("償債能力 DSCR", fmt_ratio),
    "monthly_cost": ("每月新增人事成本", fmt_money),
    "breakeven_revenue": ("每人每月損益兩平營收", fmt_money),
    "runway_months": ("現金可撐月數", fmt_months),
    "one_year_net": ("第一年淨效益", fmt_money),
    "monthly_payment": ("每月還款", fmt_money),
    "total_interest": ("總利息", fmt_money),
    "min_cash": ("24 個月最低現金", fmt_money),
}


def metric_name(metric_id: str) -> str:
    return METRIC_META.get(metric_id, (metric_id, str))[0]


def fmt_metric(metric_id: str, value) -> str:
    return METRIC_META.get(metric_id, (metric_id, lambda v: f"{v}"))[1](value)
