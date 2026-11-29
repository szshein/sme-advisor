"""第 3 輪：預約名單、優先度、貸款試算、報告下載、理專客戶摘要。"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content import leads_store  # noqa: E402
from content.report_export import to_html, to_markdown  # noqa: E402
from content.report_templates import build_report  # noqa: E402
from engine.builder import analyze  # noqa: E402
from engine.common import annuity_payment  # noqa: E402
from engine.products import load_products  # noqa: E402
from engine.scenarios import default_trial_amount, loan_trial  # noqa: E402
from llm import tasks  # noqa: E402
from llm.client import LLMError  # noqa: E402
from llm.schemas import LeadSummaryOut  # noqa: E402
from models.schemas import AssumptionItem, Assumptions, CompanyProfile, IndustryRef  # noqa: E402


def _results():
    with open(ROOT / "data" / "demo_personas.json", encoding="utf-8") as f:
        personas = json.load(f)["personas"]
    with open(ROOT / "data" / "industry_defaults.json", encoding="utf-8") as f:
        ind = json.load(f)["industries"]
    out = {}
    for p in personas:
        company = CompanyProfile(**p["company"], is_customer=p["is_customer"])
        items = {k: AssumptionItem(value=v, source="user") for k, v in p["answers"].items()}
        out[p["id"]] = analyze(p["category"], company, IndustryRef(**ind[company.industry]),
                               Assumptions(category=p["category"], items=items))
    return out


RESULTS = _results()


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(leads_store, "DATA", tmp_path)
    monkeypatch.setattr(leads_store, "LEADS_FILE", tmp_path / "leads.json")
    monkeypatch.setattr(leads_store, "LOCK_FILE", tmp_path / ".lock")
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: (_ for _ in ()).throw(LLMError("offline")))
    monkeypatch.setattr(tasks, "load_cache", lambda pid: {})


def test_leads_roundtrip_newest_first():
    assert leads_store.load_leads() == []
    leads_store.add_lead({"id": "A", "created_at": "2026-12-04T10:00:00"})
    leads_store.add_lead({"id": "B", "created_at": "2026-12-04T10:05:00"})
    assert [x["id"] for x in leads_store.load_leads()] == ["B", "A"]
    leads_store.clear_leads()
    assert leads_store.load_leads() == []


def test_corrupt_leads_file_is_ignored(tmp_path):
    (tmp_path / "leads.json").write_text("{not json", encoding="utf-8")
    assert leads_store.load_leads() == []
    leads_store.add_lead({"id": "A", "created_at": "x"})
    assert len(leads_store.load_leads()) == 1


def test_priority_rule():
    # 精準機械：600 萬、DSCR 1.82 → 高；小吃店：200 萬、DSCR 1.30 → 中；設計工作室：一年人事 60 萬 → 低
    assert leads_store.priority(RESULTS["precision_machinery"]) == "high"
    assert leads_store.priority(RESULTS["noodle_shop"]) == "medium"
    assert leads_store.priority(RESULTS["design_studio"]) == "low"


def test_booking_id_format():
    assert leads_store.new_booking_id().startswith("HN")


def test_loan_trial_matches_annuity_and_default():
    r = RESULTS["noodle_shop"]
    trial = loan_trial(r["kind"], r["params"], r, 2_000_000, 1, 0.03)
    assert trial["monthly_payment"] == pytest.approx(annuity_payment(2_000_000, 0.03, 1))
    assert trial["dscr"] == pytest.approx(r["base"]["metrics"]["dscr"])     # 與報告一致
    longer = loan_trial(r["kind"], r["params"], r, 2_000_000, 5, 0.035)
    assert longer["dscr"] > trial["dscr"]                                  # 拉長年限 DSCR 變好


def test_loan_trial_investment_caps_at_capex():
    r = RESULTS["precision_machinery"]
    assert default_trial_amount(r) == 4_800_000
    same = loan_trial(r["kind"], r["params"], r, 4_800_000, 5, 0.035)
    assert same["dscr"] == pytest.approx(r["base"]["metrics"]["dscr"])
    capped = loan_trial(r["kind"], r["params"], r, 9_000_000, 5, 0.035)
    assert capped["capped_amount"] == 6_000_000


def test_loan_trial_hiring():
    r = RESULTS["design_studio"]
    t = loan_trial(r["kind"], r["params"], r, 300_000, 1, 0.03)
    assert t["monthly_payment"] == pytest.approx(annuity_payment(300_000, 0.03, 1))
    assert t["dscr"] is not None


@pytest.mark.parametrize("pid", list(RESULTS))
def test_export_contains_key_content(pid):
    r = RESULTS[pid]
    products = load_products()
    report = build_report(r, "略懂", products)
    md, page = to_markdown(r, report, products), to_html(r, report, products)
    for text in (md, page):
        assert report["headline"] in text
        assert "僅供參考" in text
    assert page.startswith("<!doctype html>")


def test_lead_summary_fallback_when_offline():
    r = RESULTS["precision_machinery"]
    summary, source = tasks.lead_summary(r, "預約中小企業顧問", load_products(), {}, None, False)
    assert source == "fallback"
    assert "精準機械" in summary["summary"] and summary["opening_line"]


def test_lead_summary_rejects_made_up_numbers(monkeypatch):
    r = RESULTS["precision_machinery"]
    fake = LeadSummaryOut(summary="客戶年營收 9 億元，想買設備。", key_needs=["設備"], suggested_products=["equipment_loan", "xx"],
                          opening_line="您好！", priority="high")
    monkeypatch.setattr(tasks, "call_json", lambda *a, **k: fake)
    _, source = tasks.lead_summary(r, "預約中小企業顧問", load_products(), {}, None, False)
    assert source == "fallback"  # 9 億找不到依據 → 改用系統摘要

    fake.summary = "精準機械想購買 600 萬元的五軸 CNC，基準情境 DSCR 1.82。"
    summary, source = tasks.lead_summary(r, "預約理專或真人客服", load_products(), {}, None, False)
    assert source == "llm"
    assert summary["suggested_products"] == ["equipment_loan"]   # 不在推薦清單中的產品被移除
