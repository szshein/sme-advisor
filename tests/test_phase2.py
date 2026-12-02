"""Phase 1 欄位規格與 Phase 2 新增計算（借款負擔能力、財務健康度、設備取得方式比較）的測試。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content import field_spec as fs  # noqa: E402
from content.question_bank import QUESTION_BANK, get_questions  # noqa: E402
from engine.acquisition import LEASE_END, acquisition_comparison, monthly_discount_rate  # noqa: E402
from engine.capacity import (  # noqa: E402
    affordable_payment, applicable_metrics, borrowing_capacity, capacity_assessment, financial_health,
    max_amount_passing,
)


# ---------------------------------------------------------------------------
# 欄位規格（Excel 工作表 4）
# ---------------------------------------------------------------------------
def test_every_excel_field_has_collection_rule():
    missing = [f for f in fs.matrix() if f not in fs.FIELDS]
    assert len(fs.matrix()) >= 100 and missing == []


@pytest.mark.parametrize("category", list(fs.CATEGORY_COLUMNS))
def test_no_need_fields_are_never_collected(category):
    for collect in ("ask", "l3"):
        for f in fs.step_fields(category, collect, {"category": category, "industry": "餐飲", "loan_amount": 1,
                                                    "financing_option": ["租賃"], "temporary_wc": 1,
                                                    "repayment_preference": "有本金寬限期"}):
            assert fs.requirement(f["id"], category) != fs.NO_NEED


def test_question_requirements_follow_excel():
    for category in QUESTION_BANK:
        for q in get_questions(category):
            assert q["required"] == (fs.requirement(q["spec"], category) == fs.REQUIRED)
    loan = {q["id"]: q["required"] for q in get_questions("貸款")}
    assert loan["amount"] and loan["years"] and loan["rate"] and not loan["delta_revenue"]


def test_conditional_fields():
    base = {"category": "購買設備", "industry": "零售", "loan_amount": 0}
    ids = {f["id"] for f in fs.step_fields("購買設備", "ask", base)}
    assert "monthly_lease_payment" not in ids and "repayment_preference" not in ids  # 不租賃、不借款就不問
    ids = {f["id"] for f in fs.step_fields("購買設備", "ask", {**base, "loan_amount": 1, "financing_option": ["租賃"]})}
    assert {"monthly_lease_payment", "lease_term_months", "repayment_preference"} <= ids
    fnb = {f["id"] for f in fs.step_fields("增聘人員", "ask", {"category": "增聘人員", "industry": "餐飲"})}
    other = {f["id"] for f in fs.step_fields("增聘人員", "ask", {"category": "增聘人員", "industry": "零售"})}
    assert "avg_ticket" in fnb and "avg_ticket" not in other


def test_inventory_required_only_for_manufacturing_expansion():
    def req(industry):
        rows = fs.step_fields("擴廠或新增產線", "l3", {"category": "擴廠或新增產線", "industry": industry})
        return next(f["requirement"] for f in rows if f["id"] == "inventory")
    assert req("食品製造") == fs.REQUIRED and req("零售") == fs.OPTIONAL


def test_l3_fields_only_in_advanced_section():
    for category in fs.CATEGORY_COLUMNS:
        for f in fs.step_fields(category, "ask"):
            assert fs.granularity(f["id"]) != "L3", f["id"]


# ---------------------------------------------------------------------------
# 借款負擔能力（文件範例：年度可供償債現金流 240 萬、既有本息 60 萬、目標 DSCR 1.5、利率 3%）
# ---------------------------------------------------------------------------
def test_affordable_payment_and_capacity_match_document():
    pmt = affordable_payment(2_400_000, 600_000, 1.5)
    assert pmt == pytest.approx(83_333.33, abs=0.01)
    caps = [borrowing_capacity(pmt, 0.03, n) / 10_000 for n in (36, 60, 84, 120)]
    assert [round(c, 1) for c in caps] == [286.6, 463.8, 630.7, 863.0]


def test_zero_rate_capacity():
    assert borrowing_capacity(10_000, 0.0, 60) == pytest.approx(600_000)


def test_negative_cash_flow_gives_zero():
    assert affordable_payment(-500_000, 0, 1.25) == 0
    assert borrowing_capacity(0, 0.03, 60) == 0


def test_invalid_inputs():
    with pytest.raises(ValueError):
        affordable_payment(1, 0, 0)
    with pytest.raises(ValueError):
        borrowing_capacity(1, 0.03, 0)


def test_cash_check_lowers_amount_and_stress_is_lower():
    out = capacity_assessment(2_400_000, 600_000, 1.5, 0.03, cash_check=lambda a, n, r: a <= 2_000_000)
    row = out["rows"][0]
    assert row["cash_ok"] is False and row["cash_safe_amount"] == pytest.approx(2_000_000, rel=1e-6)
    assert all(r["stress"] < r["theory"] for r in out["rows"])


def test_max_amount_passing():
    assert max_amount_passing(lambda a: a <= 300, 1000) == pytest.approx(300, rel=1e-6)
    assert max_amount_passing(lambda a: True, 1000) == 1000


# ---------------------------------------------------------------------------
# 財務健康度
# ---------------------------------------------------------------------------
def test_financial_health_normal():
    h = financial_health({"operating_income": 3_000_000, "interest_expense": 500_000, "depreciation": 500_000,
                          "current_assets": 6_000_000, "current_liabilities": 4_000_000, "inventory": 1_000_000,
                          "prepaid_expenses": 200_000, "total_assets": 20_000_000, "total_equity": 8_000_000},
                         existing_annual_debt_service=1_400_000)
    assert h["interest_coverage"]["value"] == pytest.approx(6.0)
    assert h["current_ratio"]["value"] == pytest.approx(1.5)
    assert h["quick_ratio"]["value"] == pytest.approx(1.2)
    assert h["debt_ratio"]["value"] == pytest.approx(0.6)  # 總負債由總資產 − 權益推算
    assert h["debt_to_equity"]["value"] == pytest.approx(1.5)
    assert h["dscr"]["value"] == pytest.approx(2.5)


def test_financial_health_missing_is_not_zero():
    h = financial_health({"current_assets": 1_000_000, "current_liabilities": 500_000})
    assert h["interest_coverage"]["status"] == "missing" and h["interest_coverage"]["value"] is None
    assert h["current_ratio"]["value"] == pytest.approx(2.0)
    assert h["quick_ratio"]["status"] == "missing"  # 速動項目缺漏只顯示流動比率


def test_financial_health_not_applicable():
    h = financial_health({"operating_income": 1, "interest_expense": 0, "current_assets": 1, "current_liabilities": 0,
                          "total_assets": 100, "total_liabilities": 120, "total_equity": -20,
                          "depreciation": 0}, existing_annual_debt_service=0)
    assert h["interest_coverage"]["status"] == "na"
    assert h["current_ratio"]["status"] == "na"
    assert h["debt_to_equity"]["status"] == "na"  # 淨值為負
    assert h["dscr"]["status"] == "na"


# ---------------------------------------------------------------------------
# 設備取得方式比較（文件範例：設備 300 萬、5 年、折現率 8%）
# ---------------------------------------------------------------------------
LEASE = {"monthly": 55_000, "months": 60, "deposit": 100_000, "maintenance_annual": 0}


def _compare(**kw):
    args = dict(price=3_000_000, life_years=5, discount_rate=0.08, maintenance_annual=150_000, loan_amount=2_400_000,
                loan_rate=0.035, loan_years=5, lease=LEASE, start_cash=4_000_000, monthly_base_flow=50_000,
                safety_level=1_500_000)
    args.update(kw)
    return {o["key"]: o for o in acquisition_comparison(**args)["options"]}, acquisition_comparison(**args)


def test_acquisition_upfront_and_monthly_match_document():
    o, _ = _compare()
    assert o["cash"]["upfront"] == 3_000_000 and o["cash"]["monthly_payment"] == 0
    assert o["loan"]["upfront"] == 600_000 and round(o["loan"]["monthly_payment"] / 10_000, 1) == 4.4
    assert o["lease"]["upfront"] == 100_000 and o["lease"]["monthly_payment"] == 55_000
    assert o["lease"]["ownership"] == "無"


def test_loan_purchase_does_not_double_count_price():
    o, _ = _compare(loan_amount=0, maintenance_annual=0, lease=None)
    assert o["loan"]["pv_cost"] == pytest.approx(o["cash"]["pv_cost"])  # 沒借錢時等於現金購買


def test_monthly_discount_rate():
    assert (1 + monthly_discount_rate(0.08)) ** 12 == pytest.approx(1.08)


def test_liquidity_warning_when_cheapest_breaks_safety():
    o, r = _compare(start_cash=3_500_000, lease=None, loan_rate=0.0)
    assert o["cash"]["below_safety"] and not o["loan"]["below_safety"]
    assert r["recommend"] == "loan" and "安全水位" in r["advice"]


def test_short_lease_needs_end_strategy():
    short = {**LEASE, "months": 36}
    o, _ = _compare(lease={**short, "end": LEASE_END[2]})
    assert o["lease"]["complete"] is False and o["lease"]["pv_cost"] is None
    o, _ = _compare(lease={**short, "end": LEASE_END[1]})
    assert o["lease"]["complete"] is False  # 買斷但沒有買斷價
    o, _ = _compare(lease={**short, "end": LEASE_END[1], "buyout": 300_000})
    assert o["lease"]["complete"] and o["lease"]["ownership"] == "買斷後有"
    o, _ = _compare(lease={**short, "end": LEASE_END[0]})
    assert o["lease"]["complete"] and "續租" in o["lease"]["notes"][-1]


def test_invalid_price():
    with pytest.raises(ValueError):
        acquisition_comparison(0, 5, 0.08)


@pytest.mark.parametrize("category,expected", [
    ("購買設備", ["interest_coverage", "dscr"]),
    ("擴廠或新增產線", ["interest_coverage", "dscr"]),
    ("增聘人員", []),
    ("長短期融資", ["interest_coverage", "current_ratio", "quick_ratio", "debt_ratio", "debt_to_equity", "dscr"]),
    ("貸款", ["interest_coverage", "current_ratio", "quick_ratio", "debt_ratio", "debt_to_equity", "dscr"]),
])
def test_health_metrics_follow_each_category_fields(category, expected):
    ids = [f["id"] for f in fs.step_fields(category, "l3", {"category": category, "industry": "零售"})]
    assert applicable_metrics(ids) == expected


# ---------------------------------------------------------------------------
# 互動試算（如果情況變了 × 您可以怎麼做）
# ---------------------------------------------------------------------------
def _result(category, answers):
    import json
    from engine.builder import analyze
    from models.schemas import AssumptionItem, Assumptions, CompanyProfile, IndustryRef
    ind = json.load(open(ROOT / "data" / "industry_defaults.json", encoding="utf-8"))["industries"]["零售"]
    company = CompanyProfile(industry="零售", revenue_exact=20_000_000, monthly_fixed_cost=800_000, cash=3_000_000)
    items = {k: AssumptionItem(value=v, source="user") for k, v in answers.items()}
    return analyze(category, company, IndustryRef(**ind), Assumptions(category=category, items=items))


WHATIF_CASES = {
    "investment": ("購買設備", {"capex": 3_000_000, "delta_revenue": 2_000_000, "loan_amount": 2_400_000, "loan_years": 3,
                               "gross_margin": 0.3, "delta_fixed": 100_000, "life_years": 5, "loan_rate": 0.035}),
    "hiring": ("增聘人員", {"headcount": 2, "monthly_salary": 45_000, "revenue_per_person": 90_000, "gross_margin": 0.5}),
    "financing": ("貸款", {"amount": 5_000_000, "purpose": "購置資產", "years": 2, "rate": 0.03}),
}


@pytest.mark.parametrize("kind", list(WHATIF_CASES))
def test_whatif_without_changes_matches_report(kind):
    from engine import whatif
    r = _result(*WHATIF_CASES[kind])
    e = whatif.evaluate(kind, whatif.apply(kind, whatif.to_params(kind, r["params"]), {}, {}))
    for m in r["main_metrics"]:
        a, b = r["base"]["metrics"].get(m), e["metrics"].get(m)
        assert (a is None and b is None) or b == pytest.approx(a)


def test_whatif_worse_revenue_and_longer_term():
    from engine import whatif
    r = _result(*WHATIF_CASES["financing"])
    base = whatif.to_params("financing", r["params"])
    d0 = whatif.evaluate("financing", whatif.apply("financing", base, {}, {}))["metrics"]["dscr"]
    d_bad = whatif.evaluate("financing", whatif.apply("financing", base, {"revenue": -0.2}, {}))["metrics"]["dscr"]
    d_long = whatif.evaluate("financing", whatif.apply("financing", base, {}, {"years": 7}))["metrics"]["dscr"]
    assert d_bad < d0 < d_long


def test_whatif_suggestions_are_computed():
    from engine import whatif
    r = _result(*WHATIF_CASES["financing"])
    base = whatif.to_params("financing", r["params"])
    tips = whatif.suggestions("financing", base, {}, {})
    years = int(tips[0].split("拉長到 ")[1].split(" 年")[0])
    d = whatif.evaluate("financing", whatif.apply("financing", base, {}, {"years": years}))["metrics"]["dscr"]
    assert d >= whatif.TARGET_DSCR  # 建議的年限真的能讓 DSCR 回到 1.25
    hiring = _result(*WHATIF_CASES["hiring"])
    assert "增聘才不會虧損" in whatif.suggestions("hiring", whatif.to_params("hiring", hiring["params"]), {}, {})[0]


def test_whatif_safety_margin_boundary():
    from engine import whatif
    r = _result("購買設備", {**WHATIF_CASES["investment"][1], "delta_revenue": 4_000_000, "loan_years": 5})
    base = whatif.to_params("investment", r["params"])
    m = whatif.safety_margins("investment", base, {}, {})["revenue"]
    assert m["status"] == "limit"
    just_ok = whatif.apply("investment", base, {"revenue": -m["value"] + 0.001}, {})
    too_bad = whatif.apply("investment", base, {"revenue": -m["value"] - 0.01}, {})
    from engine.scenarios import _analyze
    assert whatif.is_ok("investment", _analyze("investment", just_ok))
    assert not whatif.is_ok("investment", _analyze("investment", too_bad))
