"""產生 demo 快取：對三個 demo 案例實際呼叫一次 LLM，把結果存到 data/demo_cache/<persona_id>.json。

使用方式（在專案根目錄執行）：
    .venv/bin/python scripts/build_demo_cache.py                      # 三個案例全部
    .venv/bin/python scripts/build_demo_cache.py precision_machinery  # 只重跑一個（AI 忙碌失敗時）

需要先在 .streamlit/secrets.toml 設定 GEMINI_API_KEY（或設定同名環境變數）。
快取內容會在 app 中經過與 LLM 即時輸出相同的驗證，數字對不上的段落仍會改用模板文字。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from content.leads_store import BOOKING_TYPES  # noqa: E402
from content.report_templates import build_report  # noqa: E402
from engine.builder import analyze, complete_assumptions  # noqa: E402
from engine.products import load_products  # noqa: E402
from llm import client, tasks  # noqa: E402
from llm.demo import load_personas, save_cache  # noqa: E402
from models.schemas import AssumptionItem, Assumptions, CompanyProfile, IndustryRef  # noqa: E402


def with_retry(fn, label: str):
    """免費方案每分鐘有呼叫上限（429）或模型忙碌（503）時，等一下再試，最多 4 次。"""
    for attempt in range(4):
        try:
            return fn()
        except Exception as exc:
            msg = str(exc)
            if attempt < 3 and any(code in msg for code in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
                wait = 20 if "429" in msg or "RESOURCE_EXHAUSTED" in msg else 8
                print(f"  （{label}：AI 忙碌，{wait} 秒後重試）")
                client._state["down_until"] = 0
                time.sleep(wait)
                continue
            raise


def known_of(company: CompanyProfile) -> dict:
    """與 app.py Step 3 傳給 LLM 的公司資料相同。"""
    return {"產業": company.industry, "公司型態": company.company_type, "員工數": company.employees,
            "年營收（元）": company.annual_revenue, "營運年數": company.years_operating,
            "每月固定支出（元）": company.monthly_fixed_cost, "可動用現金（元）": company.cash,
            "現有借款": "有" if company.has_loan else "無"}


def build_one(persona: dict, industries: dict, products: dict) -> dict:
    category, literacy = persona["category"], persona["literacy_level"]
    company = CompanyProfile(**persona["company"], is_customer=persona["is_customer"])
    industry = IndustryRef(**industries[company.industry])
    out: dict = {"_model": client.settings()["model"], "_generated_at": time.strftime("%Y-%m-%d %H:%M")}

    print("  追問選題…")
    out["questions"] = with_retry(lambda: tasks.raw_questions(category, known_of(company), literacy), "追問選題")
    tasks.post_questions(category, out["questions"])  # 先驗證一次，不合格會直接報錯

    items = {k: AssumptionItem(value=v, source="user") for k, v in persona["answers"].items()}
    assumptions = Assumptions(category=category, items=items, free_text=persona.get("free_text", ""))
    if assumptions.free_text.strip():
        print("  假設抽取…")
        current = complete_assumptions(category, company, industry, assumptions)
        out["extract"] = with_retry(lambda: tasks.raw_extract(
            category, assumptions.free_text, {k: v.value for k, v in current.items.items()}), "假設抽取")
        for item in tasks.post_extract(category, assumptions.free_text, out["extract"]):
            if item["field"] not in persona["answers"]:
                assumptions.items[item["field"]] = AssumptionItem(value=item["value"], source="llm",
                                                                   evidence=item["evidence_quote"])

    result = analyze(category, company, industry, assumptions)
    print("  合理性檢查…")
    out["sanity"] = with_retry(lambda: tasks.raw_sanity(result), "合理性檢查")
    result["warnings"] = result["warnings"] + tasks.post_sanity(result, out["sanity"])

    print("  白話報告…")
    out["report"] = with_retry(lambda: tasks.raw_report(result, literacy, products), "白話報告")
    merged = tasks.merge_report(result, out["report"], build_report(result, literacy, products))
    if merged["replaced"]:
        print(f"  ⚠️ 以下段落未通過數字檢查，demo 時會改用模板文字：{merged['replaced']}")
    print(f"  一句話結論：{merged['headline']}")

    print("  理專客戶摘要（3 種預約）…")
    for booking_type in BOOKING_TYPES:
        out[f"lead:{booking_type}"] = with_retry(lambda: tasks.raw_lead_summary(result, booking_type), booking_type)
        try:
            tasks.post_lead_summary(result, out[f"lead:{booking_type}"])
        except ValueError as exc:
            print(f"  ⚠️ {booking_type} 摘要未通過檢查，demo 時會改用系統摘要：{exc}")
    return out


def main() -> None:
    if not client.is_configured():
        print("找不到 GEMINI_API_KEY，請先建立 .streamlit/secrets.toml（參考 secrets.toml.example）。")
        sys.exit(1)
    with open(ROOT / "data" / "industry_defaults.json", encoding="utf-8") as f:
        industries = json.load(f)["industries"]
    products = load_products()
    only = set(sys.argv[1:])  # 可只重跑指定案例，例如：build_demo_cache.py precision_machinery
    for persona in load_personas():
        if only and persona["id"] not in only:
            continue
        print(f"▶ {persona['label']}")
        try:
            path = save_cache(persona["id"], build_one(persona, industries, products))
            print(f"  已儲存 {path.relative_to(ROOT)}")
        except Exception as exc:
            print(f"  ✗ 失敗：{exc}")
            client._state["down_until"] = 0  # 讓下一個案例仍會嘗試呼叫


if __name__ == "__main__":
    main()
