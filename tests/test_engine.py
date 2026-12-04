"""計算引擎單元測試。每個案例都附上可以手算驗證的數字。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content.formatting import fmt_metric  # noqa: E402
from engine.common import (  # noqa: E402
    amortization_schedule, annual_ramp, annuity_payment, cash_summary, discounted_payback, dscr, dscr_light,
    irr, npv, payback_period,
)
from engine.credibility import credibility_score  # noqa: E402
from engine.builder import analyze  # noqa: E402
from engine.financing import analyze_loan, compare_short_long  # noqa: E402
from engine.hiring import analyze_hiring  # noqa: E402
from engine.investment import analyze_investment  # noqa: E402
from models.schemas import (  # noqa: E402
    AssumptionItem, Assumptions, BaseContext, CompanyProfile, FinancingParams, HiringParams, IndustryRef,
    InvestmentParams,
)


# ---------------------------------------------------------------------------
# 年金還款
# ---------------------------------------------------------------------------
def test_annuity_payment_hand_calc():
    # 100 萬、年利率 12%、1 年月繳：r = 1%，n = 12
    # PMT = 1,000,000 × 0.01 / (1 − 1.01^−12) = 88,848.79
    assert annuity_payment(1_000_000, 0.12, 1) == pytest.approx(88_848.79, abs=0.01)


def test_annuity_payment_zero_rate():
    assert annuity_payment(1_200_000, 0.0, 1) == pytest.approx(100_000)


def test_amortization_schedule_balances_to_zero():
    rows = amortization_schedule(4_800_000, 0.035, 5)
    assert len(rows) == 60
    assert rows[-1]["balance"] == pytest.approx(0, abs=1e-6)
    assert sum(r["principal"] for r in rows) == pytest.approx(4_800_000)
    # 第 1 期利息 = 4,800,000 × 3.5% / 12 = 14,000
    assert rows[0]["interest"] == pytest.approx(14_000)


# ---------------------------------------------------------------------------
# NPV／IRR／回收期
# ---------------------------------------------------------------------------
def test_npv_known_case():
    # −100 + 60/1.1 + 60/1.21 = 4.1322
    assert npv(0.10, [-100, 60, 60]) == pytest.approx(4.1322, abs=1e-4)


def test_irr_known_cases():
    assert irr([-100, 110]) == pytest.approx(0.10)
    # −100 + 60/(1+r) + 60/(1+r)² = 0 → r = 13.07%
    assert irr([-100, 60, 60]) == pytest.approx(0.1307, abs=1e-4)


def test_irr_no_solution_returns_none():
    assert irr([-100, -10, -10]) is None
    assert irr([100, 10]) is None


def test_payback_interpolated():
    assert payback_period([-100, 40, 40, 40]) == pytest.approx(2.5)
    assert payback_period([-100, 50, 50, 50]) == pytest.approx(2.0)


def test_payback_never_recovers():
    assert payback_period([-100, 30, 30, 30]) is None
    assert discounted_payback(0.08, [-100, 50, 50]) is None  # 折現後 46.3 + 42.9 < 100


def test_discounted_payback_longer_than_simple():
    cfs = [-100, 40, 40, 40, 40]
    assert discounted_payback(0.08, cfs) > payback_period(cfs)


# ---------------------------------------------------------------------------
# DSCR 邊界值
# ---------------------------------------------------------------------------
def test_dscr_value_and_no_debt():
    assert dscr(125, 100) == pytest.approx(1.25)
    assert dscr(100, 0) is None


@pytest.mark.parametrize("value,light", [
    (1.25, "green"), (1.2499, "yellow"), (1.0, "yellow"), (0.9999, "red"), (None, "green"),
])
def test_dscr_light_boundaries(value, light):
    assert dscr_light(value) == light


# ---------------------------------------------------------------------------
# 爬坡、現金
# ---------------------------------------------------------------------------
def test_ramp():
    assert annual_ramp(1) == pytest.approx(0.6)
    assert annual_ramp(2) == pytest.approx(1.0)
    # 延後 6 個月：第 1 年 6 個月 × 60% / 12 = 0.3；第 2 年 (6 × 0.6 + 6 × 1) / 12 = 0.8
    assert annual_ramp(1, delay_months=6) == pytest.approx(0.3)
    assert annual_ramp(2, delay_months=6) == pytest.approx(0.8)


def test_cash_summary():
    s = cash_summary(100, [90, 70, 80], safety_level=75)
    assert s["min_cash"] == 70 and s["min_month"] == 2 and s["first_below_month"] == 2


# ---------------------------------------------------------------------------
# 投資案
# ---------------------------------------------------------------------------
def _ctx(**kw):
    base = dict(annual_revenue=40_000_000, net_margin=0.07, monthly_fixed_cost=1_500_000, cash=6_000_000,
                existing_monthly_payment=100_000)
    base.update(kw)
    return BaseContext(**base)


def test_investment_hand_calc_no_loan():
    # capex 100 萬、ΔR 100 萬、毛利 50%、ΔF 10 萬、耐用 5 年、5 年期、稅 20%
    # D = 20 萬；第 1 年 EBIT = 60×0.5 − 10 − 20 = 0 → OCF = 20；第 2–5 年 EBIT = 50 − 30 = 20 → OCF = 16 + 20 = 36（萬）
    p = InvestmentParams(ctx=_ctx(existing_monthly_payment=0), capex=1_000_000, delta_revenue=1_000_000,
                         gross_margin=0.5, delta_fixed=100_000, life_years=5, horizon_years=5, loan_amount=0)
    r = analyze_investment(p)
    assert r["details"]["cashflows"] == pytest.approx([-1_000_000, 200_000, 360_000, 360_000, 360_000, 360_000])
    assert r["metrics"]["npv"] == pytest.approx(npv(0.08, [-1_000_000, 200_000] + [360_000] * 4))
    # 損益兩平增量營收 = (10 + 20) / 50% = 60 萬
    assert r["metrics"]["breakeven_revenue"] == pytest.approx(600_000)
    # 累積：−100, −80, −44, −8, +28 → 回收期 = 3 + 8/36
    assert r["metrics"]["payback"] == pytest.approx(3 + 80_000 / 360_000)
    assert r["metrics"]["dscr"] is None  # 無任何貸款


def test_investment_dscr_formula():
    p = InvestmentParams(ctx=_ctx(), capex=6_000_000, delta_revenue=12_000_000, gross_margin=0.25,
                         delta_fixed=500_000, life_years=5, horizon_years=5, loan_amount=4_800_000,
                         loan_rate=0.035, loan_years=5)
    r = analyze_investment(p)
    existing_ocf = 40_000_000 * 0.07
    ebitda_y1 = 12_000_000 * 0.6 * 0.25 - 500_000
    ds = 100_000 * 12 + annuity_payment(4_800_000, 0.035, 5) * 12
    assert r["metrics"]["dscr_year1"] == pytest.approx((existing_ocf + ebitda_y1) / ds, rel=1e-6)
    # 期初現金 = 600 萬 − 自備款 120 萬
    assert r["cash"]["start"] == pytest.approx(4_800_000)


# ---------------------------------------------------------------------------
# 增聘
# ---------------------------------------------------------------------------
def test_hiring_hand_calc():
    ctx = BaseContext(annual_revenue=3_000_000, net_margin=0.15, monthly_fixed_cost=120_000, cash=800_000)
    p = HiringParams(ctx=ctx, headcount=1, monthly_salary=42_000, revenue_per_person=100_000,
                     ramp_months=3, gross_margin=0.55)
    r = analyze_hiring(p)
    assert r["metrics"]["monthly_cost"] == pytest.approx(50_400)          # 42,000 × 1.2
    assert r["metrics"]["breakeven_revenue"] == pytest.approx(50_400 / 0.55)
    # 一年淨效益 = 9 個月 × 55,000 − 12 × 50,400 = −109,800
    assert r["metrics"]["one_year_net"] == pytest.approx(-109_800)
    assert r["metrics"]["runway_months"] is None                           # 24 個月內不跌破安全水位


def test_hiring_runway_when_cash_burns():
    ctx = BaseContext(annual_revenue=1_200_000, net_margin=0.0, monthly_fixed_cost=100_000, cash=500_000)
    p = HiringParams(ctx=ctx, headcount=1, monthly_salary=50_000, revenue_per_person=0, ramp_months=3,
                     gross_margin=0.5)
    r = analyze_hiring(p)
    # 每月燒 60,000；安全水位 300,000 → 500k − 60k×n < 300k → n = 4 → 可撐 3 個月
    assert r["metrics"]["runway_months"] == 3


# ---------------------------------------------------------------------------
# 融資
# ---------------------------------------------------------------------------
def test_loan_hand_calc():
    ctx = BaseContext(annual_revenue=18_000_000, net_margin=0.08, monthly_fixed_cost=700_000, cash=2_500_000)
    p = FinancingParams(ctx=ctx, amount=2_000_000, purpose="週轉", years=1, rate=0.03)
    r = analyze_loan(p)
    pmt = annuity_payment(2_000_000, 0.03, 1)
    assert r["metrics"]["monthly_payment"] == pytest.approx(pmt)
    assert r["metrics"]["total_interest"] == pytest.approx(pmt * 12 - 2_000_000)
    assert r["metrics"]["dscr"] == pytest.approx(18_000_000 * 0.08 / (pmt * 12))


def test_compare_short_long_rule():
    ctx = BaseContext(annual_revenue=18_000_000, net_margin=0.08, monthly_fixed_cost=700_000, cash=2_500_000)
    asset = FinancingParams(ctx=ctx, amount=2_000_000, purpose="購置資產", years=5, rate=0.035)
    assert compare_short_long(asset)["recommend"] == "long"
    wc = FinancingParams(ctx=ctx, amount=2_000_000, purpose="週轉", years=1, rate=0.03, delta_revenue=2_000_000,
                         gross_margin=0.6)
    assert compare_short_long(wc)["recommend"] == "short"


# ---------------------------------------------------------------------------
# 可信度
# ---------------------------------------------------------------------------
def test_credibility_score():
    sources = {"a": "default", "b": "llm", "c": "user"}
    r = credibility_score(sources, {}, ["a", "b", "c"])
    assert r["score"] == 85 and r["level"] == "高"
    many = {f"f{i}": "default" for i in range(10)}
    assert credibility_score(many, {}, list(many))["score"] == 20  # 最低 20


# ---------------------------------------------------------------------------
# 三個 demo 案例都能跑出完整結果
# ---------------------------------------------------------------------------
def _personas():
    with open(ROOT / "data" / "demo_personas.json", encoding="utf-8") as f:
        return json.load(f)["personas"]


@pytest.mark.parametrize("persona", _personas(), ids=lambda p: p["id"])
def test_demo_personas_run(persona):
    with open(ROOT / "data" / "industry_defaults.json", encoding="utf-8") as f:
        industries = json.load(f)["industries"]
    company = CompanyProfile(**persona["company"], is_customer=persona["is_customer"])
    items = {k: AssumptionItem(value=v, source="user") for k, v in persona["answers"].items()}
    result = analyze(persona["category"], company, IndustryRef(**industries[company.industry]),
                     Assumptions(category=persona["category"], items=items))
    assert set(result["scenarios"]) == {"optimistic", "base", "pessimistic"}
    assert result["overall_light"] in ("green", "yellow", "red")
    assert result["products"][-1] == "advisor_booking"
    assert len(result["base"]["cash"]["balances"]) == 24


def test_bistro_hiring_cash_runway_and_products_after_cash_update():
    persona = next(p for p in _personas() if p["id"] == "bistro_hiring")
    with open(ROOT / "data" / "industry_defaults.json", encoding="utf-8") as f:
        industries = json.load(f)["industries"]
    company = CompanyProfile(**persona["company"], is_customer=persona["is_customer"])
    items = {k: AssumptionItem(value=v, source="user") for k, v in persona["answers"].items()}
    result = analyze(persona["category"], company, IndustryRef(**industries[company.industry]),
                     Assumptions(category=persona["category"], items=items))

    for scenario in ("optimistic", "base", "pessimistic"):
        analyzed = result["scenarios"][scenario]
        assert analyzed["metrics"]["runway_months"] is None
        assert analyzed["cash"]["first_below_month"] is None
        assert analyzed["cash"]["min_cash"] >= analyzed["cash"]["safety_level"]
    assert fmt_metric("runway_months", result["base"]["metrics"]["runway_months"]) == "超過 24 個月"
    assert "payroll_service" in result["products"]
    assert "short_term_working_capital" not in result["products"]
    assert result["products"] == ["payroll_service", "advisor_booking"]


def test_main_persona_story():
    """主案例：NPV 為正，但悲觀情境 DSCR 接近 1。"""
    persona = _personas()[0]
    with open(ROOT / "data" / "industry_defaults.json", encoding="utf-8") as f:
        industries = json.load(f)["industries"]
    company = CompanyProfile(**persona["company"], is_customer=True)
    items = {k: AssumptionItem(value=v, source="user") for k, v in persona["answers"].items()}
    r = analyze(persona["category"], company, IndustryRef(**industries[company.industry]),
                Assumptions(category=persona["category"], items=items))
    assert r["base"]["metrics"]["npv"] > 0
    assert 0.9 <= r["scenarios"]["pessimistic"]["metrics"]["dscr"] <= 1.1
