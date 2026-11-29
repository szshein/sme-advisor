"""LLM 層測試：不連網，以假的 LLM 回應驗證數字檢查、驗證規則與各種備援路徑。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content.report_templates import build_report  # noqa: E402
from engine.builder import analyze  # noqa: E402
from engine.products import load_products  # noqa: E402
from llm import client, tasks  # noqa: E402
from llm.client import LLMError  # noqa: E402
from llm.schemas import ExtractOut, QuestionsOut, ReportOut  # noqa: E402
from llm.verify import build_allowed, unverified_numbers  # noqa: E402
from models.schemas import AssumptionItem, Assumptions, CompanyProfile, IndustryRef  # noqa: E402


@pytest.fixture(scope="module")
def result():
    with open(ROOT / "data" / "demo_personas.json", encoding="utf-8") as f:
        p = json.load(f)["personas"][0]
    with open(ROOT / "data" / "industry_defaults.json", encoding="utf-8") as f:
        ind = json.load(f)["industries"]
    company = CompanyProfile(**p["company"], is_customer=True)
    items = {k: AssumptionItem(value=v, source="user") for k, v in p["answers"].items()}
    return analyze(p["category"], company, IndustryRef(**ind[company.industry]),
                   Assumptions(category=p["category"], items=items))


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """預設讓任何真的 API 呼叫都失敗，確保測試不連網。"""
    def boom(*a, **k):
        raise LLMError("測試中不呼叫 API")
    monkeypatch.setattr(tasks, "call_json", boom)
    monkeypatch.setattr(tasks, "load_cache", lambda pid: {})


# ---------------------------------------------------------------------------
# 數字檢查
# ---------------------------------------------------------------------------
def test_number_check_accepts_rounding_and_units(result):
    allowed = build_allowed(result)
    npv = result["base"]["metrics"]["npv"]           # 2,054,781.59
    irr = result["base"]["metrics"]["irr"]           # 0.193...
    text = f"淨現值約 {npv / 1e4:.0f} 萬元，也就是 {npv:,.0f} 元，內部報酬率 {irr * 100:.1f}%，第 3 個月。"
    assert unverified_numbers(text, allowed) == []


def test_number_check_rejects_made_up_numbers(result):
    allowed = build_allowed(result)
    assert unverified_numbers("淨現值約 312 萬元", allowed) == ["312"]
    assert unverified_numbers("報酬率 27.4%", allowed) == ["27.4"]


# ---------------------------------------------------------------------------
# 白話報告
# ---------------------------------------------------------------------------
def _fake_report(result, headline):
    return ReportOut(
        headline=headline,
        overall_light="green",  # 故意與計算結果不同，程式端應以計算結果為準
        metric_explanations=[{"metric_id": m, "plain_text": "這個指標看起來不錯。"} for m in result["main_metrics"]],
        scenario_notes={"optimistic": "賣得好時更好。", "base": "照計畫走。", "pessimistic": "賣不好時要小心。"},
        strategies=[{"title": "拉長貸款年限", "detail": "每月壓力會變小。"},
                    {"title": "保留現金", "detail": "至少保留 3 個月固定支出。"}],
        product_reasons=[{"product_id": pid, "reason": "很適合您。"} for pid in result["products"]],
    )


def test_report_replaces_paragraph_with_unverified_number(result, monkeypatch):
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: _fake_report(result, "這台設備一年可以多賺 999 萬元！"))
    products = load_products()
    report, source = tasks.write_report(result, "略懂", products, {}, None, False)
    template = build_report(result, "略懂", products)
    assert source == "llm"
    assert report["source"] == "mixed"
    assert report["headline"] == template["headline"]          # 編造數字的段落改用模板
    titles = [x["title"] for x in report["strategies"]]
    assert "拉長貸款年限" in titles                               # 其餘段落保留 LLM 文字
    assert report["overall_light"] == result["overall_light"]


def test_report_falls_back_to_template_when_llm_fails(result):
    products = load_products()
    report, source = tasks.write_report(result, "完全不懂", products, {}, None, False)
    assert source == "fallback"
    assert report == build_report(result, "完全不懂", products)


def test_report_must_mention_loan_term_suggestion(result, monkeypatch):
    """計算結果建議拉長到 6 年時，AI 的結論與策略漏掉年限就要補上。"""
    assert result["loan_term_suggestion"]["years"] == 6
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: _fake_report(result, "這台設備值得投資。"))
    report, _ = tasks.write_report(result, "略懂", load_products(), {}, None, False)
    assert "6 年" in report["headline"]
    assert "6 年" in report["strategies"][0]["title"]


def test_report_product_reason_cannot_mention_rates(result, monkeypatch):
    fake = _fake_report(result, "值得做，但要注意還款壓力。")
    fake.product_reasons[0].reason = "利率只要 2%，非常划算。"
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    report, _ = tasks.write_report(result, "略懂", load_products(), {}, None, False)
    assert "利率" not in report["product_reasons"][0]["reason"]


def test_demo_cache_used_without_calling_api(result, monkeypatch):
    raw = _fake_report(result, "這台設備值得買，但貸款建議拉長到 6 年。").model_dump()
    monkeypatch.setattr(tasks, "load_cache", lambda pid: {"report": raw} if pid == "demo" else {})
    report, source = tasks.write_report(result, "略懂", load_products(), {}, "demo", True)
    assert source == "cache" and report["headline"] == "這台設備值得買，但貸款建議拉長到 6 年。"


def test_cache_used_automatically_when_llm_fails(result, monkeypatch):
    raw = _fake_report(result, "這台設備值得買。").model_dump()
    monkeypatch.setattr(tasks, "load_cache", lambda pid: {"report": raw})
    _, source = tasks.write_report(result, "略懂", load_products(), {}, "demo", False)  # Demo 模式關閉
    assert source == "cache"


# ---------------------------------------------------------------------------
# 追問選題、假設抽取、分類、合理性檢查
# ---------------------------------------------------------------------------
def test_question_picks_are_validated(monkeypatch):
    fake = QuestionsOut(questions=[
        {"id": "capex", "rephrased_text": "這台機器大概多少錢？"},
        {"id": "made_up", "rephrased_text": "亂編的題目？"},
        {"id": "delta_revenue", "rephrased_text": "每年能多賺 300 萬嗎？"},   # 含數字 → 用原文
        {"id": "loan_amount", "rephrased_text": "要跟銀行借多少？"},
    ])
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    picks, source = tasks.select_questions("購買設備", {}, "完全不懂", {}, None, False)
    assert source == "llm"
    assert [p["id"] for p in picks] == ["capex", "delta_revenue", "loan_amount"]
    assert picks[0]["text"] == "這台機器大概多少錢？"
    assert "300" not in picks[1]["text"]


def test_question_fallback_is_first_four():
    picks, source = tasks.select_questions("增聘人員", {}, "略懂", {}, None, False)
    assert source == "fallback" and len(picks) == 4


def test_extraction_validates_quotes_numbers_and_units(monkeypatch):
    text = "設備大概 500 萬，打算貸款 7 年，毛利率三成左右"
    fake = ExtractOut(extracted=[
        {"field": "capex", "value": 500, "unit": "萬", "evidence_quote": "設備大概 500 萬"},
        {"field": "loan_years", "value": 7, "unit": "年", "evidence_quote": "打算貸款 7 年"},
        {"field": "delta_revenue", "value": 1000, "unit": "萬", "evidence_quote": "營收會翻倍"},   # 原文沒有
        {"field": "loan_amount", "value": 400, "unit": "萬", "evidence_quote": "設備大概 500 萬"},  # 推算的數字
        {"field": "not_a_field", "value": 1, "unit": "", "evidence_quote": "設備"},
    ])
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    items, source = tasks.extract_assumptions("購買設備", text, {}, {}, None, False)
    assert source == "llm"
    assert {i["field"]: i["value"] for i in items} == {"capex": 5_000_000, "loan_years": 7}


def test_extraction_skipped_without_text():
    assert tasks.extract_assumptions("購買設備", "  ", {}, {}, None, False) == ([], "skip")


def test_classify_falls_back_to_keywords():
    (cat, _, _), source = tasks.classify("想再開一家分店", {})
    assert source == "fallback" and cat == "擴廠或新增產線"


def test_sanity_dedupes_rule_warnings(result, monkeypatch):
    from llm.schemas import SanityOut
    rule_title = result["warnings"][0]["title"]
    fake = SanityOut(warnings=[
        {"severity": "high", "title": rule_title, "explanation": "重複的警示。"},
        {"severity": "medium", "title": "客戶集中風險", "explanation": "新增營收來自單一客戶，建議分散。"},
        {"severity": "low", "title": "維修成本", "explanation": "每年維修費可能高達 888 萬。"},   # 編造數字
    ])
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    warnings, _ = tasks.sanity_check(result, {}, None, False)
    assert [w["title"] for w in warnings] == ["客戶集中風險"]
    assert warnings[0]["by"] == "ai"


def test_memo_prevents_repeat_calls(monkeypatch):
    calls = []

    def fake(*a, **k):
        calls.append(1)
        return QuestionsOut(questions=[{"id": i, "rephrased_text": "題目？"}
                                       for i in ("headcount", "monthly_salary", "revenue_per_person")])
    monkeypatch.setattr(tasks, "call_json", fake)
    memo = {}
    tasks.select_questions("增聘人員", {"a": 1}, "略懂", memo, None, False)
    tasks.select_questions("增聘人員", {"a": 1}, "略懂", memo, None, False)
    assert len(calls) == 1


# ---------------------------------------------------------------------------
# 未設定金鑰
# ---------------------------------------------------------------------------
def test_client_without_key_raises_fast(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(client, "_secret", lambda name: None)
    assert client.status() == "no_key"
    with pytest.raises(LLMError):
        client.call_json("hi", QuestionsOut)


def test_error_log_clears_after_success(monkeypatch):
    """設定金鑰前的錯誤，在 AI 成功一次之後不應再顯示。"""
    tasks._errors.clear()
    tasks.select_questions("購買設備", {"x": 1}, "略懂", {}, None, False)   # 失敗（測試中不連網）
    assert tasks.recent_errors()
    fake = QuestionsOut(questions=[{"id": i, "rephrased_text": "題目？"} for i in ("capex", "delta_revenue", "loan_amount")])
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    tasks.select_questions("購買設備", {"x": 2}, "略懂", {}, None, False)   # 成功
    assert tasks.recent_errors() == []


def test_old_errors_expire(monkeypatch):
    tasks._errors.clear()
    tasks._errors.append((0.0, "很久以前的錯誤"))
    assert tasks.recent_errors() == []
