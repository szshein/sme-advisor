"""畫面流程測試（Streamlit AppTest）：五步驟流程、必填檢查、利率參考值、推算欄位、報告區塊。"""
import builtins
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

from content import field_spec as spec  # noqa: E402

APP = str(ROOT / "app.py")
FIN = {"revenue_exact", "monthly_fixed_cost", "cash", "has_loan", "loan_principal", "loan_monthly_payment", "loan_rate"}


def run(step, category, **state):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    ss = at.session_state
    ss.step, ss.category, ss.entry = step, category, "guest"
    for k, v in state.items():
        ss[k] = v
    at.run()
    if ss.step == 4:
        at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def button(at, label):
    return next(b for b in at.button if b.label == label)


def text(at):
    return " ".join(m.value for m in at.markdown if not m.value.startswith("<style>"))


def filled(category, answers, extra):
    """財務數據頁：公司財務已確認、其餘沒提供的必填新增欄位勾「不確定」。"""
    v = {"category": category, "industry": "零售", **answers, **extra}
    unsure = {f["id"] for f in spec.step_fields(category, "ask", v)
              if f["requirement"] == spec.REQUIRED and f["id"] not in extra and f.get("unsure") is not None}
    return dict(answers=answers, extra=extra, unsure=unsure, confirmed=FIN,
                profile={"name": "", "industry": "零售", "company_type": "其他", "employees": 5,
                         "revenue_band": "500 萬–3,000 萬", "revenue_exact": 20_000_000, "years_operating": 5,
                         "monthly_fixed_cost": 500_000, "has_loan": False, "loan_principal": 0, "loan_rate": 0.03,
                         "loan_monthly_payment": 0, "cash": 2_000_000})


def generic_profile():
    """非製造業的公司資料。Phase 3 起，製造業（預設產業）＋融資／貸款會改用製造業融資決策模組，
    以下測試驗證的是一般流程（what-if、進階分析解鎖卡），因此明確指定非製造業產業；斷言內容不變。
    製造業路徑的對應驗收見 tests/test_phase3_flow.py。"""
    return filled("貸款", {}, {})["profile"]


def test_stepper_has_five_steps():
    at = run(2, "貸款")
    # UI/UX 改版：步驟條改為官網式選單列（ui.step_nav_html），每一步是 <div class="it …">
    bar = next(m.value for m in at.markdown if 'class="hn-nav"' in m.value)
    nav = bar.split('<nav class="hn-nav"', 1)[1].split("</nav>", 1)[0]
    items = [x.split(">", 1)[1].split("</div>", 1)[0] for x in nav.split('<div class="it')[1:]]
    labels = [re.sub(r"^\d+", "", re.sub(r"<[^>]+>", "", x)) for x in items]  # 去掉圖示／步驟編號
    assert labels == ["開始", "諮詢項目", "公司背景", "財務數據", "建議報告"]


def test_company_page_has_no_financial_fields():
    at = run(2, "貸款")
    labels = " ".join(x.label for x in list(at.number_input) + list(at.selectbox))
    assert "現金" not in labels and "固定支出" not in labels and not at.get("file_uploader")


def test_financials_blank_and_blocked_until_required_filled():
    at = run(3, "貸款")
    assert all(n.value is None for n in at.number_input)  # 全部空白開始，不預填建議值
    assert button(at, "產生分析報告 →").disabled
    assert "還有必填資料沒填" in at.warning[0].value


def test_no_need_fields_hidden():
    at = run(3, "增聘人員")
    labels = " ".join(x.label for x in list(at.number_input) + list(at.selectbox))
    for fid in ("investment_amount", "current_capacity", "monthly_lease_payment", "collateral_type"):
        q = spec.FIELDS[fid].get("q")
        assert not q or q not in labels


def test_required_fields_have_no_skip_box_except_rate_reference_choice():
    at = run(3, "購買設備")
    unsure_keys = {c.key for c in at.checkbox}
    assert "w_u_q_capex" not in unsure_keys and "w_u_q_delta_revenue" not in unsure_keys
    assert "w_u_q_gross_margin" not in unsure_keys

    financing = run(3, "長短期融資")
    choices = {c.key: c.label for c in financing.checkbox}
    assert choices["w_u_x_short_term_rate"] == "我目前沒有預期利率，使用華南銀行融資試算參考利率"
    assert choices["w_u_x_long_term_rate"] == "我目前沒有預期利率，使用華南銀行融資試算參考利率"


def test_rate_reference_choice_uses_disclosed_defaults():
    extra = {"capex": 0, "permanent_wc": 500_000, "temporary_wc": 1_000_000, "recovery_months": 6,
             "repayment_preference": "本息平均攤還"}
    state = filled("長短期融資", {"purpose": "週轉"}, extra)
    state["unsure"] = {"short_term_rate", "long_term_rate"}
    at = run(3, "長短期融資", **state)
    assert at.checkbox(key="w_u_x_short_term_rate").value is True
    assert at.checkbox(key="w_u_x_long_term_rate").value is True
    button(at, "產生分析報告 →").click().run()
    if at.session_state.step == 4:
        at.run()
    assert at.session_state.step == 5
    assert at.session_state.result["comparison"]["short"]["rate"] == pytest.approx(0.03)
    assert at.session_state.result["comparison"]["long"]["rate"] == pytest.approx(0.035)


def test_financing_amount_is_sum_of_uses_and_user_rate_used():
    extra = {"capex": 0, "permanent_wc": 500_000, "temporary_wc": 1_000_000, "recovery_months": 6,
             "short_term_rate": 0.04, "repayment_preference": "本息平均攤還"}
    at = run(3, "長短期融資", **filled("長短期融資", {"purpose": "週轉"}, extra))
    assert not any(n.label.startswith("需要借多少錢") for n in at.number_input)
    button(at, "產生分析報告 →").click().run()
    if at.session_state.step == 4:
        at.run()
    r = at.session_state.result
    assert r["params"]["amount"] == 1_500_000 and r["comparison"]["short"]["rate"] == 0.04
    assert any(s.key == "cap_cf" for s in at.slider)  # 借款負擔能力拉桿


def test_loan_capacity_mode_derives_amount():
    extra = {"loan_mode": spec.LOAN_MODES[1], "repayment_preference": "本息平均攤還", "collateral_type": "無"}
    at = run(3, "貸款", **filled("貸款", {"purpose": "購置資產", "years": 5, "rate": 0.03}, extra))
    button(at, "產生分析報告 →").click().run()
    if at.session_state.step == 4:
        at.run()
    a = at.session_state.result["assumptions"]["amount"]
    assert a["source"] == "default" and a["value"] > 0 and "反推" in a["evidence"]


def test_equipment_report_has_acquisition_comparison():
    answers = {"capex": 3_000_000, "delta_revenue": 2_000_000, "loan_amount": 2_400_000, "loan_years": 5,
               "gross_margin": 0.3, "delta_fixed": 100_000, "life_years": 5, "loan_rate": 0.035}
    extra = {"financing_option": ["現金購買", "貸款購買", "租賃"], "monthly_lease_payment": 55_000,
             "lease_term_months": 60, "lease_deposit": 100_000, "lease_maintenance_cost": 0,
             "repayment_preference": "本息平均攤還", "annual_cost_savings": 0, "incremental_nwc_schedule": 0}
    at = run(4, "購買設備", **filled("購買設備", answers, extra))
    t = text(at)
    assert at.session_state.step == 5
    assert "設備取得方式比較" in t and "現金購買" in t and "租賃" in t and "折現後總成本" in t


def test_report_keeps_downloads_and_actions_and_advanced_entry():
    at = run(4, "貸款", answers={"amount": 1_000_000, "purpose": "週轉", "years": 2, "rate": 0.03}, profile=generic_profile())
    t = text(at)
    assert len(at.get("download_button")) == 2 and "接下來，讓我們幫您" in t
    assert "想取得更深入的財務建議嗎" in t and "建議的財務策略" in t
    assert any(getattr(c, "key", None) == "unlock_overlay" for c in at.main.children.values()) or "unlock-title" in t
    at.button(key="adv_no").click().run()
    assert "已保留目前的分析結果" in " ".join(c.value for c in at.caption)


def test_advanced_manual_input_shows_health():
    at = run(4, "貸款", answers={"amount": 1_000_000, "purpose": "週轉", "years": 2, "rate": 0.03}, profile=generic_profile())
    at.button(key="adv_yes").click().run()
    for k, v in {"l3_operating_income": 3_000_000, "l3_interest_expense": 500_000}.items():
        at.number_input(key=k).set_value(v)
    button(at, "儲存進階資料").click().run()
    assert not at.exception
    assert "6.00 倍" in text(at) and any("開發中" in i.value for i in at.info)


@pytest.mark.parametrize("index", [0, 1, 2])
def test_demo_personas_still_use_cache(index, tmp_path):
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    nav = src.index("# 客戶端與理專後台兩個頁面")
    harness = tmp_path / "harness.py"
    harness.write_text("from __future__ import annotations\n" + f"import sys\nsys.path.insert(0, {str(ROOT)!r})\n" + src[:nav].replace(
        "from __future__ import annotations\n", "").replace(
        "Path(__file__).parent", f"Path({str(ROOT)!r})") + f"""
import builtins
if not getattr(builtins, "_persona_loaded", False):
    builtins._persona_loaded = True
    load_persona(load_personas()[{index}], 4)
""" + src[nav:].replace('"pages/', f'"{ROOT}/pages/'), encoding="utf-8")
    builtins._persona_loaded = False
    at = AppTest.from_file(str(harness), default_timeout=120)
    at.run()
    for _ in range(3):
        if at.session_state.step == 4:
            at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state.step == 5 and at.session_state.persona_id
    assert at.session_state.llm_sources.get("report") == "cache"


def test_equipment_advanced_only_shows_its_metrics():
    answers = {"capex": 3_000_000, "delta_revenue": 2_000_000, "loan_amount": 0, "gross_margin": 0.3,
               "delta_fixed": 100_000, "life_years": 5}
    at = run(4, "購買設備", **filled("購買設備", answers, {"annual_cost_savings": 0, "incremental_nwc_schedule": 0}))
    t = text(at)
    assert "補充 3 項財務報表資料" in t and "0 項" not in t
    assert "利息保障倍數" in t and "流動比率" not in t and "營運資金缺口" not in t  # 模糊預覽也只放算得出的指標
    at.button(key="adv_yes").click().run()
    for k, v in {"l3_operating_income": 3_000_000, "l3_interest_expense": 500_000}.items():
        at.number_input(key=k).set_value(v)
    button(at, "儲存進階資料").click().run()
    t = text(at)
    assert "6.00 倍" in t and "流動比率" not in t and "負債比" not in t
    assert not any("開發中" in i.value for i in at.info)


@pytest.mark.parametrize("category,answers,slider", [
    ("貸款", {"amount": 1_000_000, "purpose": "週轉", "years": 2, "rate": 0.03}, "還款年限（年）"),
    ("增聘人員", {"headcount": 1, "monthly_salary": 40_000, "revenue_per_person": 90_000, "gross_margin": 0.5}, "增聘人數（人）"),
])
def test_whatif_sliders_recalculate(category, answers, slider):
    at = run(4, category, answers=answers, profile=generic_profile())
    assert "如果情況變了會怎樣？" in text(at)
    assert not any("貸款試算" in m.value for m in at.markdown)  # 已併入互動試算
    s = next(x for x in at.slider if x.label == slider)
    before = next(m.value for m in at.markdown if "原本規劃" in m.value)
    s.set_value(s.value + 2).run()
    assert not at.exception
    after = next(m.value for m in at.markdown if "原本規劃" in m.value)
    assert after != before and "安全邊際" in text(at)


def test_bistro_demo_uses_updated_cash_and_products():
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.button(key="demo_report_4").click().run()
    for _ in range(4):
        if at.session_state.step == 4:
            at.run()
    rendered = text(at) + " " + " ".join(c.value for c in at.caption)
    assert not at.exception and at.session_state.step == 5
    assert at.session_state.profile["cash"] == 1_600_000
    assert at.session_state.result["products"] == ["payroll_service", "advisor_booking"]
    assert "現金可撐 0 個月" not in rendered
    assert "329,583" not in rendered and "329583" not in rendered
