"""營運指標（經營目標）測試：數字可以手算驗證。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import targets  # noqa: E402

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest


def hiring(salary=50_000, headcount=1, rpp=150_000, margin=0.6):
    return {"headcount": headcount, "monthly_salary": salary, "revenue_per_person": rpp, "gross_margin": margin}


def test_restaurant_example_from_spec():
    # 每月人事成本 = 97,500 × 1.2 = 117,000；÷ 毛利率 0.6 = 195,000 元/月；÷ 26 天 = 7,500 元/日
    # 客單價 250、每日 100 位：維持客單價需多 30 位；維持客數需漲到 325 元；漲價 10% 需多 ceil(5,000/275)=19 位
    t = targets.operational_targets("hiring", hiring(salary=97_500), "餐飲",
                                    {"price": 250, "volume": 100, "days": 26})
    assert t["status"] == "ok"
    assert t["breakeven"] == pytest.approx(7_500)
    assert t["new_volume"] == 30 and t["growth"] == pytest.approx(0.30)
    s = {x["id"]: x for x in t["strategies"]}
    assert s["keep_price"]["new_volume"] == 30
    assert s["keep_volume"]["price"] == pytest.approx(325)
    assert s["price_up"]["new_volume"] == 19


def test_manufacturing_investment_targets_and_capacity():
    # (年新增固定 500,000 + 折舊 6,000,000/5) ÷ 0.25 ÷ 12 = 566,667 元/月 → 單價 20,000 → 29 單位
    params = {"capex": 6_000_000, "life_years": 5, "delta_fixed": 500_000, "gross_margin": 0.25,
              "delta_revenue": 12_000_000}
    t = targets.operational_targets("investment", params, "金屬製品／機械零件製造",
                                    {"price": 20_000, "volume": 165, "capacity": 60})
    assert t["breakeven"] == pytest.approx(566_666.67, abs=1)
    assert t["new_volume"] == 29
    assert t["utilization"] == pytest.approx(29 / 60)
    assert t["expected_volume"] == pytest.approx(50)
    assert t["feasibility"]["light"] == "green"


def test_over_capacity_is_red():
    params = {"capex": 6_000_000, "life_years": 5, "delta_fixed": 500_000, "gross_margin": 0.25,
              "delta_revenue": 12_000_000}
    t = targets.operational_targets("investment", params, "電子零組件", {"price": 20_000, "volume": 165, "capacity": 20})
    assert t["feasibility"]["light"] == "red"


def test_wholesale_new_customers_and_low_expectation():
    # 60,000 ÷ 0.5 = 120,000 元/月；訂單 20,000 → 6 筆；每位客戶每月 2 次 → 3 位新客戶；預期 100,000 < 門檻
    t = targets.operational_targets("hiring", hiring(salary=50_000, rpp=100_000, margin=0.5), "批發貿易",
                                    {"price": 20_000, "volume": 40, "frequency": 2})
    assert t["new_volume"] == 6 and t["new_customers"] == 3
    assert t["feasibility"]["light"] == "red"


def test_price_up_alone_can_break_even():
    t = targets.operational_targets("hiring", hiring(salary=10_000, margin=0.6), "資訊軟體服務",
                                    {"price": 1_000, "volume": 500})
    assert {x["id"]: x for x in t["strategies"]}["price_up"]["new_volume"] == 0


def test_missing_price_and_not_applicable():
    t = targets.operational_targets("hiring", hiring(), "零售", {"price": None, "volume": 100})
    assert t["status"] == "missing"
    assert targets.operational_targets("financing", {"gross_margin": 0.3}, "零售", {"price": 100}) is None
    assert not targets.applies("貸款", "零售") and targets.applies("增聘人員", "零售")
    assert not targets.applies("增聘人員", "不存在的產業")


def test_every_industry_has_two_or_three_questions():
    for industry in targets.INDUSTRY_GROUP:
        fields = targets.fields_for(industry)
        assert 2 <= len(fields) <= 3
        assert {"price", "volume"} <= {f["role"] for f in fields}


def test_report_shows_targets_section():
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    ss = at.session_state
    ss.step, ss.category, ss.entry = 4, "增聘人員", "guest"
    ss.answers = {"headcount": 1, "monthly_salary": 97_500, "revenue_per_person": 250_000, "ramp_months": 3,
                  "gross_margin": 0.6}
    ss.extra = {"avg_ticket": 250, "daily_customers_now": 100, "operating_days": 26}
    ss.profile = {"name": "", "industry": "餐飲", "company_type": "其他", "employees": 5,
                  "revenue_band": "500 萬–3,000 萬", "revenue_exact": 20_000_000, "years_operating": 5,
                  "monthly_fixed_cost": 500_000, "has_loan": False, "loan_principal": 0, "loan_rate": 0.03,
                  "loan_monthly_payment": 0, "cash": 2_000_000}
    at.run()
    for _ in range(2):
        if ss.step == 4:
            at.run()
    assert not at.exception, [e.value for e in at.exception]
    t = " ".join(m.value for m in at.markdown)
    assert "市場進入決策" in t and "推動這項決策後，需要達成哪些具體目標？" in t
    assert "325 元" in t and "每日需新增約 19 位客人" in t


def test_financials_page_asks_industry_questions_once():
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.run()
    ss = at.session_state
    ss.step, ss.category, ss.entry = 3, "購買設備", "guest"
    ss.profile = {**ss.profile, "industry": "零售"}
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [n.label for n in at.number_input]
    assert sum("客單價" in x for x in labels) == 1 and any("交易" in x for x in labels)


def test_every_group_has_its_own_example():
    examples = [g["example"] for g in targets.GROUPS.values()]
    assert len(set(examples)) == len(examples)
    assert "客人" not in targets.GROUPS["manufacturing"]["example"]
