"""Phase 3 畫面整合（Streamlit AppTest）：製造業融資、資料解鎖、同業比較、一人公司四方案、金融服務、Demo、下載內容。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

from content import advisory  # noqa: E402
from content import advisory_chat, advisory_explain  # noqa: E402
from content.formatting import fmt_money  # noqa: E402
from content.report_export import to_markdown  # noqa: E402
from engine import services as hn_services  # noqa: E402
from ui import advisory_ui  # noqa: E402

APP = str(ROOT / "app.py")
MFG = {"name": "", "industry": "金屬製品／機械零件製造", "company_type": "製造工廠", "employees": 15,
       "revenue_band": "3,000 萬–1 億", "revenue_exact": 40_000_000, "years_operating": 12,
       "monthly_fixed_cost": 1_500_000, "has_loan": True, "loan_principal": 3_000_000, "loan_rate": 0.03,
       "loan_monthly_payment": 100_000, "cash": 6_000_000}
SOLO = {"name": "", "industry": "設計與行銷服務", "company_type": "一人公司", "employees": 1, "revenue_band": "500 萬以下",
        "revenue_exact": 3_000_000, "years_operating": 4, "monthly_fixed_cost": 120_000, "has_loan": False,
        "loan_principal": 0, "loan_rate": 0.03, "loan_monthly_payment": 0, "cash": 800_000}
FIN_ANS = {"purpose": "購置資產", "years": 5, "rate": 0.035, "delta_revenue": 12_000_000, "gross_margin": 0.25,
           "amount": 10_000_000}
FIN_EXTRA = {"capex": 7_000_000, "permanent_wc": 0, "temporary_wc": 3_000_000, "short_term_rate": 0.03,
             "long_term_rate": 0.035, "long_term_months": 60, "incremental_fixed_cost": 500_000}
EQUIP_ANS = {"capex": 300_000, "delta_revenue": 300_000, "loan_amount": 240_000, "loan_years": 3, "gross_margin": 0.95,
             "delta_fixed": 60_000, "life_years": 3, "loan_rate": 0.035}
EQUIP_EXTRA = {"salvage_value": 60_000, "maintenance_cost": 0, "monthly_lease_payment": 8000, "lease_term_months": 36,
               "lease_deposit": 16_000, "lease_maintenance_cost": 0}


def report(category, profile, answers, extra=None, l3=None):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    ss = at.session_state
    ss.step, ss.category, ss.entry = 4, category, "guest"
    ss.profile, ss.answers, ss.extra = dict(profile), dict(answers), dict(extra or {})
    ss.l3 = dict(l3 or {})
    at.run()
    for _ in range(3):
        if ss.step == 4:
            at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert ss.step == 5
    return at


def text(at):
    return " ".join(m.value for m in at.markdown if not m.value.startswith("<style>"))


def captions(at):
    return " ".join(c.value for c in at.caption)


# ---------------------------------------------------------------- 製造業融資
def test_manufacturing_finance_shows_new_modules_in_order_without_duplicates():
    at = report("長短期融資", MFG, FIN_ANS, FIN_EXTRA)
    t = text(at)
    order = ["華南金融服務匹配", "接下來，讓我們幫您", "推薦資金配置", "融資方案比較", "互動融資敏感度", "目前可提供的分析",
             "補充資料後可解鎖的進階分析", "同業比較（合成示意資料）"]
    pos = [t.find(x) for x in order]
    assert all(p >= 0 for p in pos) and pos == sorted(pos), dict(zip(order, pos))
    assert "如果情況變了會怎樣？" not in t and "企業借款負擔能力" not in t      # 不重複顯示相同指標
    assert "想取得更深入的財務建議嗎" not in t                                       # 改為逐項資料解鎖
    assert len(at.get("download_button")) == 2
    assert "合成示意資料，非華南銀行內部資料" in t + captions(at)


def test_unsafe_own_funds_plan_is_not_recommended():
    at = report("長短期融資", MFG, FIN_ANS, {**FIN_EXTRA, "own_funds": 2_000_000, "recovery_months": 6})
    t = text(at)
    assert "第 0 個月現金低於安全水位" in t                       # 自有資金 200 萬會讓現金跌破安全水位，如實呈現
    res = at.session_state.result
    best = advisory.financing_advice(res, at.session_state.extra, at.session_state.l3)["recommended"]
    assert best["own"] < 2_000_000 and best["feasible"]


def test_service_cards_match_recommended_plan():
    at = report("長短期融資", MFG, FIN_ANS, {**FIN_EXTRA, "own_funds": 2_000_000, "recovery_months": 6})
    best = advisory.financing_advice(at.session_state.result, at.session_state.extra, at.session_state.l3)["recommended"]
    t = text(at)
    assert "週轉金貸款" in t and "中長期融資－購置機器設備貸款" in t
    assert fmt_money(best["short"]) in t and fmt_money(best["long"]) in t
    assert "card.hncb.com.tw" in t


def test_decline_keeps_report_and_supplement_unlocks_health():
    at = report("長短期融資", MFG, FIN_ANS, FIN_EXTRA)
    at.button(key="p3_decline_ccc").click().run()
    assert "您已選擇暫時不提供" in captions(at) and at.session_state.step == 5
    at.button(key="p3_open_health").click().run()
    for fid, v in {"current_assets": 18_000_000, "current_liabilities": 8_000_000, "total_assets": 32_000_000,
                   "total_liabilities": 14_000_000, "total_equity": 18_000_000}.items():
        at.number_input(key=f"p3_in_health_{fid}").set_value(v)
    next(b for b in at.button if b.label == "儲存並重新計算").click().run()
    assert not at.exception
    assert at.session_state.l3["current_assets"] == 18_000_000
    assert "流動比率：2.25 倍" in text(at)


def test_supplement_changing_base_inputs_reruns_analysis():
    at = report("長短期融資", MFG, FIN_ANS, {**FIN_EXTRA, "short_term_rate": None})
    fp0 = at.session_state.result["input_fp"]
    at.button(key="p3_open_mix").click().run()
    at.number_input(key="p3_in_mix_short_term_rate").set_value(4.0)
    next(b for b in at.button if b.label == "儲存並重新計算").click().run()
    for _ in range(3):
        if at.session_state.step == 4:
            at.run()
    assert not at.exception and at.session_state.step == 5
    res = at.session_state.result
    assert res["input_fp"] != fp0 and res["comparison"]["short"]["rate"] == pytest.approx(0.04)


def test_trend_and_benchmark_unlock_with_history():
    at = report("長短期融資", MFG, FIN_ANS, FIN_EXTRA, {"fs_history_3y": {"2023": 34_000_000, "2024": 37_000_000}})
    t = text(at)
    assert "原始百分位" in t and "2028 年預期改善" in t


def test_manufacturing_without_financing_does_not_trigger():
    at = report("增聘人員", MFG, {"headcount": 1, "monthly_salary": 40_000, "revenue_per_person": 90_000, "gross_margin": 0.5})
    t = text(at)
    assert "推薦資金配置" not in t and "如果情況變了會怎樣？" in t


def test_manufacturing_equipment_triggers_only_with_loan():
    ans = {"capex": 3_000_000, "delta_revenue": 2_000_000, "gross_margin": 0.3, "delta_fixed": 100_000, "life_years": 5}
    no_loan = report("購買設備", MFG, {**ans, "loan_amount": 0})
    assert "推薦資金配置" not in text(no_loan)
    with_loan = report("購買設備", MFG, {**ans, "loan_amount": 2_400_000, "loan_years": 5, "loan_rate": 0.035})
    assert "推薦資金配置" in text(with_loan)


# ---------------------------------------------------------------- 一人公司
def test_one_person_sees_four_options_and_recommendation():
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    t = text(at)
    for x in ("現金購買", "貸款購買", "租賃", "暫緩投資", "推薦決策", "租購敏感度與成本交叉點", "華南金融服務匹配"):
        assert x in t, x
    assert "設備取得方式比較" not in t                        # 不與原本的三方案比較重複
    assert "租購成本交叉點" in t


def test_one_person_lease_placeholder_when_no_lease_data():
    at = report("購買設備", SOLO, EQUIP_ANS, {"salvage_value": 60_000, "maintenance_cost": 0})
    assert "補充租金及租期後可比較" in text(at)


def test_one_person_defer_when_unprofitable_and_no_loan_card():
    at = report("購買設備", SOLO, {**EQUIP_ANS, "delta_revenue": 12_000}, EQUIP_EXTRA)
    t = text(at)
    assert "建議：暫緩投資" in t and "目前不建議申請新增融資" in t
    assert not any(b.key and b.key.startswith("p3_book_hn_") for b in at.button)


def test_service_comparison_defaults_to_the_system_recommendation():
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    d = advisory.acquisition_advice(at.session_state.result, at.session_state.extra)
    matched = hn_services.match_acquisition(d)
    recommended, alternative = matched["plans"]
    rendered = text(at) + " " + captions(at)

    assert alternative["available"]
    assert "系統建議" in rendered and "替代方案" in rendered
    assert f"目前查看：{recommended['label']}" in rendered
    assert recommended["service_name"] in rendered
    assert any(b.key == f"p3_svc_select_{alternative['key']}" for b in at.button)


def test_selecting_alternative_switches_detail_and_booking_not_recommendation():
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    d = advisory.acquisition_advice(at.session_state.result, at.session_state.extra)
    matched = hn_services.match_acquisition(d)
    recommended, alternative = matched["plans"]

    at.button(key=f"p3_svc_select_{alternative['key']}").click().run()
    rendered = text(at) + " " + captions(at)
    assert not at.exception
    assert f"目前查看：{alternative['label']}" in rendered and alternative["service_name"] in rendered
    assert "系統建議" in rendered and recommended["is_system_recommendation"]
    assert not alternative["is_system_recommendation"]

    at.button(key=f"p3_book_{alternative['product_id']}").click().run()
    assert alternative["label"] in at.session_state.booking_request["context"]
    assert alternative["service_name"] in at.session_state.booking_request["context"]


def test_no_second_feasible_service_has_no_fake_values_or_action():
    at = report("購買設備", {**SOLO, "cash": 380_000}, EQUIP_ANS, EQUIP_EXTRA)
    rendered = text(at) + " " + captions(at)
    assert "目前沒有其他可行方案" in rendered and "會讓現金低於安全水位" in rendered
    assert not any(b.key == "p3_svc_select_no_alternative" for b in at.button)
    assert not any(b.key == "p3_book_None" for b in at.button)


def test_service_export_keeps_original_recommendation_and_alternative_labels():
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    d = advisory.acquisition_advice(at.session_state.result, at.session_state.extra)
    matched = hn_services.match_acquisition(d)
    recommended, alternative = matched["plans"]
    lines = advisory_ui.service_export_lines(matched)
    at.button(key=f"p3_svc_select_{alternative['key']}").click().run()
    d_after = advisory.acquisition_advice(at.session_state.result, at.session_state.extra)
    lines_after_switch = advisory_ui.service_export_lines(hn_services.match_acquisition(d_after))
    assert lines_after_switch == lines
    import json
    products = {p["id"]: p for p in json.loads((ROOT / "data" / "hnb_products.json").read_text(encoding="utf-8"))}
    md = to_markdown(at.session_state.result, at.session_state.report, products,
                     [{"title": "華南金融服務匹配", "lines": lines, "replaces_products": True}])
    assert f"系統建議方案：{recommended['label']}" in md
    assert f"替代方案：{alternative['label']}" in md


def test_service_summary_layout_is_two_columns_and_stacks_on_mobile():
    css = (ROOT / "ui" / "style.css").read_text(encoding="utf-8")
    assert 'st-key-p3_svc_summaries' in css and 'stHorizontalBlock' in css
    mobile = css[css.index("@media (max-width: 640px)"):]
    assert "flex-direction: column" in mobile and "width: 100%" in mobile


@pytest.mark.parametrize("category,profile,answers,extra,kind", [
    ("長短期融資", MFG, FIN_ANS, FIN_EXTRA, "financing"),
    ("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA, "acquisition"),
])
def test_ai_explanation_is_user_triggered_with_rule_fallback(monkeypatch, category, profile, answers, extra, kind):
    monkeypatch.setattr(advisory_explain.llm_client, "is_configured", lambda: False)
    at = report(category, profile, answers, extra)
    assert "只有按下按鈕時才會呼叫 AI" in captions(at)
    assert not any(b.key and b.key.startswith("p3_chat_expand_") for b in at.button)
    button = next(b for b in at.button if b.key and b.key.startswith(f"p3_ai_run_{kind}_"))
    button.click().run()
    assert not at.exception and "目前顯示規則式說明（未設定 AI）" in captions(at)
    assert "AI 個人化解釋" in text(at)
    assert any(b.key and b.key.startswith("p3_chat_expand_") for b in at.button)


def test_report_chat_opens_answers_and_clears_without_using_global_assistant(monkeypatch):
    monkeypatch.setattr(advisory_explain.llm_client, "is_configured", lambda: False)
    monkeypatch.setattr(advisory_chat.llm_client, "is_configured", lambda: False)
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    next(b for b in at.button if b.key and b.key.startswith("p3_ai_run_acquisition_")).click().run()
    next(b for b in at.button if b.key and b.key.startswith("p3_chat_expand_")).click().run()

    rendered = text(at) + " " + captions(at)
    assert advisory_chat.WELCOME in rendered and advisory_chat.PRIVACY_NOTICE in rendered
    assert not any(b.key and b.key.startswith("p3_chat_quick_") for b in at.button)
    box = next(t for t in at.text_input if t.label == "輸入針對這份報告的問題")
    assert box.max_chars == 300

    box.set_value("最大的風險是什麼？")
    next(b for b in at.button if b.label == "送出").click().run()
    clear_button = next(b for b in at.button if b.key and b.key.startswith("p3_chat_clear_"))
    fp = clear_button.key.removeprefix("p3_chat_clear_")
    messages_key = f"p3_chat_messages_{fp}"
    messages = at.session_state[messages_key]
    assert [m["role"] for m in messages] == ["assistant", "user", "assistant"]
    assert messages[-1]["source"] == "rule_no_key"
    assert "assist_msgs" not in at.session_state._state.filtered_state

    clear_button.click().run()
    assert at.session_state[messages_key] == [{"role": "assistant", "content": advisory_chat.WELCOME, "source": "welcome"}]


def test_whatif_slider_recalculates_acquisition():
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    before = text(at)
    rent = next(n for n in at.number_input if n.key and n.key.startswith("p3_aw_rent_"))
    rent.set_value(3000).run()
    assert not at.exception and text(at) != before


def test_premises_requires_data_then_shows_conditional():
    at = report("購買設備", SOLO, EQUIP_ANS, EQUIP_EXTRA)
    at.radio(key="p3_asset_type").set_value("營業場所／廠房").run()
    assert "補充「土地價格、建物價格、每月租金」後" in captions(at)
    at.number_input(key="p3_prem_land_price").set_value(6_000_000)
    at.number_input(key="p3_prem_building_price").set_value(4_000_000)
    at.number_input(key="p3_prem_monthly_rent").set_value(40_000)
    next(b for b in at.button if b.label == "試算營業場所方案").click().run()
    assert not at.exception and "條件式試算" in text(at)


# ---------------------------------------------------------------- 下載、Demo
def test_export_replaces_products_with_services_section():
    at = report("長短期融資", MFG, FIN_ANS, FIN_EXTRA)
    res, rep = at.session_state.result, at.session_state.report
    import json
    products = {p["id"]: p for p in json.loads((ROOT / "data" / "hnb_products.json").read_text(encoding="utf-8"))}
    md = to_markdown(res, rep, products, [{"title": "華南金融服務匹配", "lines": ["x"], "replaces_products": True},
                                         {"title": "推薦資金配置", "head": ["a"], "rows": [["1"]]}])
    assert "## 華南金融服務匹配" in md and "## 適合您的華南服務" not in md and "| a |" in md


@pytest.mark.parametrize("key,expect", [(3, "推薦資金配置"), (4, "條件式建議"), (5, "暫緩投資")])
def test_new_demo_personas(key, expect):
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    at.button(key=f"demo_report_{key}").click().run()
    for _ in range(4):
        if at.session_state.step == 4:
            at.run()
    assert not at.exception and at.session_state.step == 5
    assert expect in text(at)


# ---------------------------------------------------------------- 前後一致性（同一頁不得出現兩種口徑）
def _analyzed(persona_id):
    import json
    from engine.builder import analyze
    from models.schemas import AssumptionItem, Assumptions, CompanyProfile, IndustryRef
    p = next(x for x in json.loads((ROOT / "data" / "demo_personas.json").read_text(encoding="utf-8"))["personas"]
             if x["id"] == persona_id)
    ind = json.loads((ROOT / "data" / "industry_defaults.json").read_text(encoding="utf-8"))["industries"][p["company"]["industry"]]
    items = {k: AssumptionItem(value=v, source="user") for k, v in p["answers"].items()}
    res = analyze(p["category"], CompanyProfile(**p["company"]), IndustryRef(**ind), Assumptions(category=p["category"], items=items))
    return res, p


def test_debt_card_uses_same_dscr_as_recommended_plan():
    res, p = _analyzed("precision_mix_full")
    adv = advisory.financing_advice(res, p["extra"], p["l3"])
    card = next(c for c in advisory.disclosure_cards(res, p["extra"], p["l3"], adv) if c["id"] == "debt")["result"]
    assert card["dscr"] == pytest.approx(adv["recommended"]["dscr_by_year"][0])


def test_sensitivity_starts_from_recommended_plan():
    res, p = _analyzed("precision_mix_full")
    rec = advisory.financing_advice(res, p["extra"], p["l3"])["recommended"]
    plan = advisory.custom_plan(res, p["extra"], p["l3"], own=rec["own"], short_share=rec["short"] / (rec["short"] + rec["long"]),
                                overrides={"long_years": rec["long_years"], "short_months": rec["short_months"]})["plan"]
    assert plan["monthly_payment_first"] == pytest.approx(rec["monthly_payment_first"])
    assert plan["dscr"] == pytest.approx(rec["dscr"])
