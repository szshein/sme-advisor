"""Phase 3 C4：新決策模組的按需 AI 解釋、數字驗證與備援。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content import advisory_chat as chat  # noqa: E402
from content import advisory_explain as explain  # noqa: E402


FIN = {
    "status": "ok",
    "inputs": {"need": 10_000_000, "capex": 7_000_000, "permanent_wc": 0,
               "temporary_wc": 3_000_000, "safety": 4_500_000},
    "recommended": {"key": "recommended", "label": "推薦配置", "own": 380_000, "short": 3_000_000,
                    "long": 6_620_000, "short_months": 6, "long_years": 5, "short_repayment": "到期還本",
                    "long_repayment": "本息平均攤還", "monthly_payment_first": 128_750,
                    "total_interest": 1_249_994, "dscr": 2.01, "min_cash": 5_620_000, "min_month": 6,
                    "safety": 4_500_000, "feasible": True, "not_ok_reasons": [], "reasons": [],
                    "pessimistic": {"feasible": True}},
    "plans": [], "direction": [], "assumptions": [], "missing": [],
}

ACQ = {
    "recommend": "loan", "reason": "取得成本最低且現金仍足夠。", "months": 36, "discount_rate": 0.08,
    "safety_level": 360_000, "best_cost": "loan", "best_liquidity": "lease", "assumed": [],
    "options": [
        {"key": "loan", "label": "貸款購買", "complete": True, "upfront": 60_000,
         "monthly_payment": 7_031, "pv_cost": 237_715, "cumulative_cost": 253_116,
         "project_npv": 239_070, "equity_npv": 245_000, "min_cash": 740_000, "min_month": 0,
         "payback_month": 13, "breakeven_monthly_revenue": 12_000, "opportunity_cost": None,
         "cost_vs_best": 0, "ownership": "期末持有", "suits": "現金足夠", "risk": "需固定還款", "notes": []},
        {"key": "defer", "label": "暫緩投資", "complete": True, "upfront": 0, "monthly_payment": 0,
         "pv_cost": 0, "cumulative_cost": 0, "project_npv": 0, "equity_npv": 0, "min_cash": 800_000,
         "min_month": 0, "payback_month": None, "breakeven_monthly_revenue": None,
         "opportunity_cost": 239_070, "cost_vs_best": None, "ownership": "不取得", "suits": "保留現金",
         "risk": "錯失效益", "notes": []},
    ],
    "lease_vs_buy": {"crossover_month": 25, "max_monthly_rent": 7_773, "curve": [{"month": 1}]},
    "pessimistic": {"loan": {"below_safety": False, "min_cash": 710_000}},
}


def test_payloads_exclude_monthly_paths_and_curves():
    fp = explain.financing_payload(FIN)
    ap = explain.acquisition_payload(ACQ)
    assert "balances" not in repr(fp) and "cash_path" not in repr(ap) and "curve" not in repr(ap)
    assert fp["recommended"]["dscr"] == 2.01 and ap["lease_vs_buy"]["crossover_month"] == 25


def test_no_key_uses_rule_fallback(monkeypatch):
    monkeypatch.setattr(explain.llm_client, "is_configured", lambda: False)
    text, source = explain.explain("financing", explain.financing_payload(FIN), "完全不懂")
    assert source == "rule_no_key" and "自有資金" in text and "662 萬元" in text


def test_verified_ai_text_is_kept(monkeypatch):
    monkeypatch.setattr(explain.llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(explain.llm_client, "call_text",
                        lambda *a, **k: iter(["建議採貸款購買，取得成本現值 237,715 元。"]))
    text, source = explain.explain("acquisition", explain.acquisition_payload(ACQ), "略懂")
    assert source == "ai" and "237,715" in text


def test_unverified_ai_number_falls_back(monkeypatch):
    monkeypatch.setattr(explain.llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(explain.llm_client, "call_text", lambda *a, **k: iter(["建議借款 9,999,999 元。"]))
    text, source = explain.explain("financing", explain.financing_payload(FIN), "熟悉")
    assert source == "rule_unverified" and "9,999,999" not in text and "DSCR 2.01" in text


def test_prompt_uses_literacy_and_only_engine_payload():
    payload = explain.acquisition_payload(ACQ)
    text = explain.prompt("acquisition", payload, "完全不懂")
    assert "不要用術語" in text and "引擎結果" in text and "curve" not in text


def test_typed_questions_get_different_rule_answers(monkeypatch):
    monkeypatch.setattr(chat.llm_client, "is_configured", lambda: False)
    questions = ["為什麼推薦這個方案？", "最大的風險是什麼？", "為什麼沒有推薦另一個方案？",
                 "下一步要準備什麼？", "每月要付多少？"]
    for kind, payload in (("financing", explain.financing_payload(FIN)),
                          ("acquisition", explain.acquisition_payload(ACQ))):
        answers = [chat.answer(kind, payload, "略懂", [], q)[0] for q in questions]
        assert len(set(answers)) == len(questions), (kind, answers)


def test_report_chat_no_key_uses_report_rule_answer(monkeypatch):
    monkeypatch.setattr(chat.llm_client, "is_configured", lambda: False)
    payload = explain.acquisition_payload(ACQ)
    text, source = chat.answer("acquisition", payload, "略懂", [], "最大的風險是什麼？")
    assert source == "rule_no_key" and "需固定還款" in text


def test_report_chat_verified_ai_answer_is_kept(monkeypatch):
    monkeypatch.setattr(chat.llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(chat.llm_client, "call_text",
                        lambda *a, **k: iter(["建議貸款購買，取得成本現值為 237,715 元。"]))
    text, source = chat.answer("acquisition", explain.acquisition_payload(ACQ), "略懂", [], "為什麼推薦？")
    assert source == "ai" and "237,715" in text


def test_report_chat_unverified_number_uses_rule_answer(monkeypatch):
    monkeypatch.setattr(chat.llm_client, "is_configured", lambda: True)
    monkeypatch.setattr(chat.llm_client, "call_text", lambda *a, **k: iter(["建議準備 9,999,999 元。"]))
    text, source = chat.answer("financing", explain.financing_payload(FIN), "熟悉", [], "下一步要準備什麼？")
    assert source == "rule_unverified" and "9,999,999" not in text


def test_report_chat_prompt_limits_history_and_rejects_recalculation(monkeypatch):
    history = [{"role": "user" if i % 2 else "assistant", "content": f"訊息 {i}", "private": "不應傳送"}
               for i in range(12)]
    payload = explain.financing_payload(FIN)
    prompt = chat.prompt("financing", payload, "完全不懂", history, "為什麼？")
    assert "訊息 3" not in prompt and "訊息 4" in prompt and "訊息 11" in prompt
    assert "private" not in prompt and "不要用術語" in prompt

    monkeypatch.setattr(chat.llm_client, "is_configured", lambda: False)
    text, source = chat.answer("financing", payload, "略懂", history, "請把利率改成 8% 幫我重算")
    assert source == "rule_no_key" and "不能重新計算" in text and "互動試算" in text


def test_report_chat_rejects_questions_over_limit():
    text, source = chat.answer("financing", explain.financing_payload(FIN), "略懂", [], "問" * 301)
    assert source == "rule_error" and "300 字" in text
