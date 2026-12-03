"""LLM 任務（第 6.1–6.5 節），每個任務都有失敗備援。

每個任務的流程：
  1. 同一組輸入已算過 → 直接用 session 內的結果（避免 Streamlit 重新執行時重複呼叫 API）
  2. Demo 模式且輸入等於某 demo 案例 → 讀 data/demo_cache（不呼叫 API）
  3. 呼叫 LLM
  4. LLM 失敗且該案例有快取 → 自動改用快取
  5. 都不行 → 規則式備援
LLM 與快取的輸出都會經過同樣的程式端驗證（欄位、範圍、數字檢查），驗證不過視同失敗。
回傳 (結果, 來源)，來源為 llm／cache／fallback／skip。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from content.classify import classify_keywords
from content.formatting import fmt_metric, fmt_money, metric_name
from content.question_bank import fallback_questions, get_questions
from content.report_templates import build_report
from llm import prompts
from llm.client import call_json
from llm.demo import load_cache
from llm.schemas import ClassifyOut, ExtractOut, QuestionsOut, ReportOut, SanityOut
from llm.verify import build_allowed, text_ok, unverified_numbers  # noqa: F401
from models.schemas import CATEGORIES

Result = Tuple[Any, str]
_errors: List[Tuple[float, str]] = []  # (時間, 失敗原因)，側邊欄除錯用
ERROR_TTL = 300  # 只顯示最近 5 分鐘內的錯誤


def recent_errors() -> List[str]:
    """最近 5 分鐘內的失敗原因；AI 呼叫成功後會清空，避免顯示設定金鑰前的舊錯誤。"""
    now = time.time()
    return [msg for t, msg in _errors[-5:] if now - t < ERROR_TTL]


def _key(*parts: Any) -> str:
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def _run(task: str, memo: Optional[Dict[str, Any]], key: str, persona_id: Optional[str], demo_mode: bool,
         raw_fn: Callable[[], Dict[str, Any]], post_fn: Callable[[Dict[str, Any]], Any],
         fallback_fn: Callable[[], Any]) -> Result:
    memo_key = f"{task}:{key}"
    if memo is not None and memo_key in memo:
        return memo[memo_key]
    cache = load_cache(persona_id)
    attempts: List[Tuple[str, Callable[[], Dict[str, Any]]]] = []
    if demo_mode and task in cache:
        attempts.append(("cache", lambda: cache[task]))
    attempts.append(("llm", raw_fn))
    if task in cache and not demo_mode:
        attempts.append(("cache", lambda: cache[task]))

    out: Optional[Result] = None
    for source, fn in attempts:
        try:
            out = (post_fn(fn()), source)
            if source == "llm":
                _errors.clear()  # AI 正常運作，舊的錯誤紀錄已無意義
            break
        except Exception as exc:
            _errors.append((time.time(), f"{task}/{source}: {type(exc).__name__}: {str(exc)[:160]}"))
    if out is None:
        out = (fallback_fn(), "fallback")
    if memo is not None:
        memo[memo_key] = out
    return out


# ---------------------------------------------------------------------------
# 6.1 需求分類
# ---------------------------------------------------------------------------
def classify(text: str, memo: Optional[Dict[str, Any]] = None) -> Result:
    def post(raw: Dict[str, Any]) -> Tuple[str, float, str]:
        cat = raw["category"]
        if cat not in CATEGORIES:
            raise ValueError(f"未知類別 {cat}")
        return cat, float(raw.get("confidence", 0.5)), str(raw.get("reason", ""))

    return _run("classify", memo, _key(text), None, False,
                lambda: call_json(prompts.classify_prompt(text), ClassifyOut, timeout=15).model_dump(),
                post, lambda: classify_keywords(text))


# ---------------------------------------------------------------------------
# 6.2 追問選題
# ---------------------------------------------------------------------------
def raw_questions(category: str, known: Dict[str, Any], literacy: str) -> Dict[str, Any]:
    bank = get_questions(category)
    return call_json(prompts.questions_prompt(category, known, bank, literacy), QuestionsOut, timeout=15).model_dump()


def post_questions(category: str, raw: Dict[str, Any]) -> List[Dict[str, str]]:
    bank = {q["id"]: q for q in get_questions(category)}
    picks: List[Dict[str, str]] = []
    for item in raw.get("questions", []):
        qid = item.get("id")
        if qid not in bank or any(p["id"] == qid for p in picks):
            continue
        text = (item.get("rephrased_text") or "").strip()
        # 改寫不可加入數字、也不可過長；不合格就用題庫原文
        if not text or re.search(r"\d", text) or len(text) > 40:
            text = bank[qid]["text"]
        picks.append({"id": qid, "text": text})
    if len(picks) < 3:
        raise ValueError("選題少於 3 題")
    return picks[:5]


def select_questions(category: str, known: Dict[str, Any], literacy: str, memo: Optional[Dict[str, Any]],
                     persona_id: Optional[str], demo_mode: bool) -> Result:
    return _run("questions", memo, _key(category, known, literacy), persona_id, demo_mode,
                lambda: raw_questions(category, known, literacy),
                lambda raw: post_questions(category, raw),
                lambda: [{"id": q["id"], "text": q["text"]} for q in fallback_questions(category)])


def post_intake_questions(candidates: List[Dict[str, Any]], raw: Dict[str, Any]) -> List[Dict[str, str]]:
    """AI 只能排序與改寫：id 必須在候選題中；漏掉的候選題依規則順序補回（是否必要由規則決定，不由 AI 決定）。"""
    by_id = {q["id"]: q for q in candidates}
    picks: List[Dict[str, str]] = []
    for item in raw.get("questions", []):
        qid = item.get("id")
        if qid not in by_id or any(p["id"] == qid for p in picks):
            continue
        text = (item.get("rephrased_text") or "").strip()
        if not text or re.search(r"\d", text) or len(text) > 40:
            text = by_id[qid]["text"]
        picks.append({"id": qid, "text": text})
    if not picks:
        raise ValueError("AI 沒有回傳可用的題目")
    picks += [{"id": q["id"], "text": q["text"]} for q in candidates if q["id"] not in {p["id"] for p in picks}]
    if candidates and candidates[-1]["id"] == "cash_debt":  # 公司財務現況固定放最後（與已知資料摘要相鄰）
        picks = [p for p in picks if p["id"] != "cash_debt"] + [p for p in picks if p["id"] == "cash_debt"]
    return picks


def select_intake_questions(scenario: str, context: Dict[str, Any], candidates: List[Dict[str, Any]], literacy: str,
                            memo: Optional[Dict[str, Any]], persona_id: Optional[str], demo_mode: bool) -> Result:
    """自適應問卷：規則決定候選題（只含尚未取得的核心問題），AI 排序並依熟悉程度改寫；
    AI 無法使用時使用規則式題目原文。候選題少於 2 題時不呼叫 AI。"""
    rule = [{"id": q["id"], "text": q["text"]} for q in candidates]
    if len(candidates) < 2:
        return rule, "rule"
    return _run("intake_questions", memo, _key(scenario, context, [q["id"] for q in candidates], literacy), persona_id,
                demo_mode,
                lambda: call_json(prompts.intake_prompt(scenario, context, candidates, literacy), QuestionsOut,
                                  timeout=15).model_dump(),
                lambda raw: post_intake_questions(candidates, raw),
                lambda: rule)


# ---------------------------------------------------------------------------
# 6.3 假設抽取
# ---------------------------------------------------------------------------
_UNIT_SCALE = {"億": 1e8, "萬": 1e4, "千": 1e3}


def extractable_fields(category: str) -> List[Dict[str, Any]]:
    return [{"id": q["id"], "說明": q["text"], "單位": q["unit"]}
            for q in get_questions(category) if q["type"] != "select"]


def raw_extract(category: str, free_text: str, current: Dict[str, Any]) -> Dict[str, Any]:
    return call_json(prompts.extract_prompt(free_text, extractable_fields(category), current),
                     ExtractOut, timeout=15).model_dump()


def post_extract(category: str, free_text: str, raw: Dict[str, Any]) -> List[Dict[str, Any]]:
    bank = {q["id"]: q for q in get_questions(category) if q["type"] != "select"}
    compact = re.sub(r"\s", "", free_text)
    out: List[Dict[str, Any]] = []
    for item in raw.get("extracted", []):
        q = bank.get(item.get("field"))
        if q is None:
            continue
        quote = re.sub(r"\s", "", item.get("evidence_quote", ""))
        if not quote or quote not in compact:
            continue  # 引文必須真的出現在使用者原文
        value = float(item["value"])
        digits = f"{value:g}"
        if digits not in compact.replace(",", ""):
            continue  # 數字必須是使用者寫的，不可是推算的
        unit = item.get("unit", "")
        if q["type"] == "money":
            value *= next((s for u, s in _UNIT_SCALE.items() if u in unit), 1.0)
        elif q["type"] == "percent" and (value > 1 or "%" in unit or "成" in unit):
            value = value / 10 if "成" in unit else value / 100
        if not (q.get("min", float("-inf")) <= value <= q.get("max", float("inf"))):
            continue
        if q["type"] in ("int", "months", "years"):
            value = int(round(value))
        out.append({"field": q["id"], "value": value, "unit": unit, "evidence_quote": item.get("evidence_quote", "")})
    return out


def extract_assumptions(category: str, free_text: str, current: Dict[str, Any], memo: Optional[Dict[str, Any]],
                        persona_id: Optional[str], demo_mode: bool) -> Result:
    if not free_text.strip():
        return [], "skip"
    return _run("extract", memo, _key(category, free_text, current), persona_id, demo_mode,
                lambda: raw_extract(category, free_text, current),
                lambda raw: post_extract(category, free_text, raw),
                lambda: [])


_RAW_MONEY = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*元")


def prettify_numbers(text: str) -> str:
    """把 LLM 寫出的原始金額（例如 4683081 元、6000000.0元）統一改成畫面格式（468.3 萬元）。"""
    def fix(m: "re.Match[str]") -> str:
        value = float(m.group(1).replace(",", ""))
        return fmt_money(value) if value >= 10_000 else m.group(0)
    return _RAW_MONEY.sub(fix, text)


# ---------------------------------------------------------------------------
# 6.4 合理性檢查
# ---------------------------------------------------------------------------
def _company_brief(result: Dict[str, Any]) -> Dict[str, Any]:
    c = result["company"]
    keys = ("name", "industry", "company_type", "employees", "annual_revenue", "years_operating",
            "monthly_fixed_cost", "cash", "has_loan", "loan_monthly_payment")
    return {k: c.get(k) for k in keys}


def _rule_titles(result: Dict[str, Any]) -> List[Dict[str, str]]:
    return [w for w in result["warnings"] if w.get("by") != "ai"]


_COMPANY_UNITS = {"annual_revenue": "年營收（元/年）", "monthly_fixed_cost": "每月固定支出（元/月）", "cash": "可動用現金（元）",
                  "loan_monthly_payment": "現有貸款每月還款（元/月）", "employees": "員工數（人）",
                  "years_operating": "營運年數（年）"}


def _assumptions_with_units(result: Dict[str, Any]) -> Dict[str, Any]:
    from content.question_bank import QUESTION_BANK
    units = {q["id"]: q["unit"] for bank in QUESTION_BANK.values() for q in bank}
    out = {}
    for k, a in result["assumptions"].items():
        unit = units.get(k, "")
        value = a["value"]
        if unit == "%" and isinstance(value, (int, float)):
            value = round(value * 100, 2)
        elif isinstance(value, float) and value.is_integer():
            value = int(value)
        out[f"{a['label']}（{unit}）" if unit else a["label"]] = {"value": value, "source": a["source"]}
    return out


def raw_sanity(result: Dict[str, Any]) -> Dict[str, Any]:
    company = {_COMPANY_UNITS.get(k, k): v for k, v in _company_brief(result).items()}
    d = result["base"]["details"]
    if "equity_outlay" in d:
        company["本次自備款（元，投資金額扣除貸款）"] = d["equity_outlay"]
        company["投資後期初現金（元）"] = result["base"]["cash"]["start"]
    company["現金安全水位（元，3 個月固定支出）"] = result["base"]["cash"]["safety_level"]
    prompt = prompts.sanity_prompt(_assumptions_with_units(result), result["industry"], company,
                                   _rule_titles(result))
    return call_json(prompt, SanityOut, timeout=20).model_dump()


def _similar(a: str, b: str) -> bool:
    a, b = re.sub(r"\W", "", a), re.sub(r"\W", "", b)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    grams = {a[i:i + 4] for i in range(len(a) - 3)}
    return any(g in b for g in grams)


def post_sanity(result: Dict[str, Any], raw: Dict[str, Any]) -> List[Dict[str, str]]:
    allowed = build_allowed(result)
    rule = [w["title"] for w in _rule_titles(result)]
    out: List[Dict[str, str]] = []
    for w in raw.get("warnings", []):
        title, expl = w.get("title", "").strip(), w.get("explanation", "").strip()
        if not title or not expl or w.get("severity") not in ("high", "medium", "low"):
            continue
        if any(_similar(title, r) for r in rule) or any(_similar(title, o["title"]) for o in out):
            continue
        if unverified_numbers(title + expl, allowed):
            continue  # 引用了計算結果中找不到的數字
        out.append({"severity": w["severity"], "title": title, "explanation": prettify_numbers(expl), "by": "ai"})
    return out[:3]


def sanity_check(result: Dict[str, Any], memo: Optional[Dict[str, Any]], persona_id: Optional[str],
                 demo_mode: bool) -> Result:
    key = _key(result["assumptions"], result["company"], [w["title"] for w in result["warnings"]])
    return _run("sanity", memo, key, persona_id, demo_mode,
                lambda: raw_sanity(result), lambda raw: post_sanity(result, raw), lambda: [])


# ---------------------------------------------------------------------------
# 6.5 白話報告
# ---------------------------------------------------------------------------
def _rnd(v: Any) -> Any:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v
    return round(v) if abs(v) >= 1000 else round(v, 3)


def _rnd_all(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _rnd_all(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_rnd_all(v) for v in obj]
    return _rnd(obj)


def report_summary(result: Dict[str, Any]) -> Dict[str, Any]:
    """交給 LLM 的計算結果（去掉逐月陣列，加上格式化好的顯示字串，降低它自己換算的需要）。"""
    def scenario(res: Dict[str, Any]) -> Dict[str, Any]:
        cash = res["cash"]
        return {
            "metrics": res["metrics"],
            "display": {m: fmt_metric(m, res["metrics"].get(m)) for m in result["main_metrics"]},
            "cash": {k: cash[k] for k in ("start", "min_cash", "min_month", "first_below_month", "safety_level")},
        }

    d = result["base"]["details"]
    detail_keys = ("existing_ocf", "monthly_payment", "total_interest", "equity_outlay", "depreciation",
                   "cost_per_person", "steady_monthly_net", "contribution_start_month", "avg_output_per_person",
                   "expected_revenue_per_person", "rate", "years", "amount", "purpose")
    return _rnd_all({
        "category": result["category"],
        "overall_light": result["overall_light"],
        "main_metrics": {m: metric_name(m) for m in result["main_metrics"]},
        "metric_lights": result["metric_lights"],
        "display": {
            "最低現金（基準）": fmt_money(result["base"]["cash"]["min_cash"]),
            "最低現金（悲觀）": fmt_money(result["scenarios"]["pessimistic"]["cash"]["min_cash"]),
            "現金安全水位": fmt_money(result["base"]["cash"]["safety_level"]),
            **{metric_name(m): fmt_metric(m, result["base"]["metrics"].get(m)) for m in result["main_metrics"]},
        },
        "scenarios": {s: scenario(r) for s, r in result["scenarios"].items()},
        "scenario_settings": "樂觀：營收 +15%、成本 −5%；悲觀：營收 −20%、成本 +10%、營收晚 6 個月、利率 +1%",
        "details": {k: d[k] for k in detail_keys if k in d},
        "sensitivity": {
            "target": metric_name(result["sensitivity"]["target"]),
            "rows": [{k: r[k] for k in ("variable", "low_delta", "high_delta")} for r in result["sensitivity"]["rows"]],
        },
        "loan_term_suggestion": result.get("loan_term_suggestion"),
        "comparison": result.get("comparison"),
        "credibility": {k: result["credibility"][k] for k in ("score", "level", "notes")},
        "warnings": [{"title": w["title"], "explanation": w["explanation"]} for w in result["warnings"]],
        "assumptions": {a["label"]: {"value": a["value"], "source": a["source"]} for a in result["assumptions"].values()},
        "company": _company_brief(result),
    })


def raw_report(result: Dict[str, Any], literacy: str, products: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    plist = [{"product_id": pid, "name": products[pid]["name"], "summary": products[pid]["summary"]}
             for pid in result["products"]]
    prompt = prompts.report_prompt(report_summary(result), literacy, plist, result["main_metrics"])
    return call_json(prompt, ReportOut, timeout=40).model_dump()


def merge_report(result: Dict[str, Any], raw: Dict[str, Any], template: Dict[str, Any]) -> Dict[str, Any]:
    """逐段檢查 LLM 報告：數字找不到依據的段落改用模板文字。"""
    allowed = build_allowed(result, report_summary(result))
    replaced: List[str] = []

    def pick(name: str, text: Optional[str], fallback: str) -> str:
        if text and text_ok(text, allowed):
            return prettify_numbers(text.strip())
        replaced.append(name)
        return fallback

    headline = pick("headline", raw.get("headline"), template["headline"])
    term = result.get("loan_term_suggestion")
    term_text = f"{term['years']} 年" if term and term.get("reaches_target") else None
    if term_text and term_text not in headline:
        # 計算結果有明確的年限建議時，結論一定要提到（AI 漏掉就改用模板結論）
        replaced.append("headline:term")
        headline = template["headline"]

    llm_metrics = {m.get("metric_id"): m.get("plain_text") for m in raw.get("metric_explanations", [])}
    tpl_metrics = {m["metric_id"]: m["plain_text"] for m in template["metric_explanations"]}
    metrics = [{"metric_id": mid, "plain_text": pick(f"metric:{mid}", llm_metrics.get(mid), tpl_metrics[mid])}
               for mid in result["main_metrics"]]

    notes_raw = raw.get("scenario_notes") or {}
    notes = {s: pick(f"scenario:{s}", notes_raw.get(s), template["scenario_notes"][s])
             for s in ("optimistic", "base", "pessimistic")}

    strategies = [s for s in raw.get("strategies", [])
                  if s.get("title") and s.get("detail") and text_ok(s["title"] + s["detail"], allowed)]
    if len(strategies) < 2:
        replaced.append("strategies")
        strategies = template["strategies"]
    if term_text and not any(term_text in s["title"] + s["detail"] for s in strategies):
        tpl_term = [s for s in template["strategies"] if term_text in s["title"]]
        strategies = tpl_term + list(strategies)  # 年限建議一定放第一點
    strategies = [{"title": s["title"].strip(), "detail": prettify_numbers(s["detail"].strip())} for s in strategies[:4]]

    llm_reasons = {p.get("product_id"): p.get("reason") for p in raw.get("product_reasons", [])}
    tpl_reasons = {p["product_id"]: p["reason"] for p in template["product_reasons"]}
    reasons = []
    for pid in result["products"]:
        text = llm_reasons.get(pid)
        if text and ("%" in text or "利率" in text or "額度" in text):
            text = None  # 未確認的產品不可出現利率或額度
        reasons.append({"product_id": pid, "reason": pick(f"product:{pid}", text, tpl_reasons.get(pid, ""))})

    if len(replaced) >= 6:
        raise ValueError(f"過多段落未通過數字檢查：{replaced}")
    return {
        "headline": headline,
        "overall_light": result["overall_light"],  # 燈號一律以計算結果為準
        "metric_explanations": metrics,
        "scenario_notes": notes,
        "strategies": strategies,
        "product_reasons": reasons,
        "replaced": replaced,
    }


def write_report(result: Dict[str, Any], literacy: str, products: Dict[str, Dict[str, Any]],
                 memo: Optional[Dict[str, Any]], persona_id: Optional[str], demo_mode: bool) -> Result:
    template = build_report(result, literacy, products)
    key = _key(report_summary(result), literacy, result["products"])

    def post(raw: Dict[str, Any]) -> Dict[str, Any]:
        merged = merge_report(result, raw, template)
        merged["source"] = "llm" if not merged["replaced"] else "mixed"
        return merged

    return _run("report", memo, key, persona_id, demo_mode,
                lambda: raw_report(result, literacy, products), post, lambda: template)


# ---------------------------------------------------------------------------
# 6.6 理專客戶摘要（只傳公司與計算資料，不傳聯絡人姓名、電話等個資）
# ---------------------------------------------------------------------------
def _lead_brief(result: Dict[str, Any]) -> Dict[str, Any]:
    s = report_summary(result)
    return {k: s[k] for k in ("category", "overall_light", "display", "loan_term_suggestion", "comparison",
                              "warnings", "credibility")}


def raw_lead_summary(result: Dict[str, Any], booking_type: str) -> Dict[str, Any]:
    from llm.schemas import LeadSummaryOut
    prompt = prompts.lead_summary_prompt(_company_brief(result), _lead_brief(result), booking_type, result["products"])
    return call_json(prompt, LeadSummaryOut, timeout=20).model_dump()


def fallback_lead_summary(result: Dict[str, Any], booking_type: str, products: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    c = result["company"]
    name = c.get("name") or "這位客戶"
    m = result["base"]["metrics"]
    key = result["main_metrics"]
    first = f"{name}（{c['industry']}，{c['employees']} 人，年營收約 {fmt_money(c['annual_revenue'])}）正在評估「{result['category']}」。"
    second = "主要指標：" + "、".join(f"{metric_name(k)} {fmt_metric(k, m.get(k))}" for k in key[:3]) + "。"
    warns = [w["title"] for w in result["warnings"]][:2]
    third = ("需留意：" + "、".join(warns) + "。") if warns else "目前沒有明顯風險警示。"
    main_product = next((products[p]["name"].replace("[待確認] ", "") for p in result["products"]
                         if p != "advisor_booking"), "相關服務")
    return {
        "summary": first + second + third,
        "key_needs": [result["category"]] + warns[:2],
        "suggested_products": [p for p in result["products"] if p != "advisor_booking"],
        "opening_line": f"{name}您好，我是華南銀行的顧問，看到您正在評估{result['category']}，想跟您聊聊{main_product}的安排。",
        "priority": None,
    }


def post_lead_summary(result: Dict[str, Any], raw: Dict[str, Any]) -> Dict[str, Any]:
    allowed = build_allowed(result, report_summary(result))
    summary, opening = (raw.get("summary") or "").strip(), (raw.get("opening_line") or "").strip()
    if not summary or not opening or not text_ok(summary + opening, allowed):
        raise ValueError("摘要缺漏或含有找不到依據的數字")
    if len(re.findall(r"[。！？]", summary)) > 3:
        raise ValueError("摘要超過 3 句")
    return {
        "summary": prettify_numbers(summary),
        "key_needs": [str(x)[:12] for x in raw.get("key_needs", [])][:4],
        "suggested_products": [p for p in raw.get("suggested_products", []) if p in result["products"]],
        "opening_line": prettify_numbers(opening),
        "priority": raw.get("priority") if raw.get("priority") in ("high", "medium", "low") else None,
    }


def lead_summary(result: Dict[str, Any], booking_type: str, products: Dict[str, Dict[str, Any]],
                 memo: Optional[Dict[str, Any]], persona_id: Optional[str], demo_mode: bool) -> Result:
    return _run(f"lead:{booking_type}", memo, _key(report_summary(result), booking_type), persona_id, demo_mode,
                lambda: raw_lead_summary(result, booking_type), lambda raw: post_lead_summary(result, raw),
                lambda: fallback_lead_summary(result, booking_type, products))


# ---------------------------------------------------------------------------
# 財報 PDF／圖片讀取：AI 只讀數字，單位換算與比率由程式計算，且必須由使用者確認
# ---------------------------------------------------------------------------
_FS_UNITS = {"千元": 1_000, "仟元": 1_000, "萬元": 10_000, "百萬元": 1_000_000, "元": 1}


def read_financials_file(data: bytes, mime: str, name: str = "") -> Dict[str, Any]:
    """任何格式的財報都交給 AI 試讀。回傳與 content.financials.parse_table 相同結構的結果。

    - PDF、照片：檔案直接交給 AI。
    - Excel／CSV：程式先轉成文字表格再交給 AI，AI 讀出的數字必須出現在表格中，否則剔除。
    AI 無法使用時拋出例外，由畫面決定備援方式。
    """
    from content.financials import FIELD_LABELS, is_spreadsheet, number_in_text, table_text
    from llm.schemas import FinancialsOut
    table = table_text(name, data) if is_spreadsheet(name) else ""
    prompt = prompts.financials_prompt(FIELD_LABELS, table)
    raw = call_json(prompt, FinancialsOut, timeout=60, temperature=0.0,
                    file=None if table else (data, mime)).model_dump()
    unit_text = raw.get("unit") or "元"
    sheet_unit = re.search(r"單位[^\n|]{0,12}?(百萬元|千元|仟元|萬元)", table) if table else None
    if sheet_unit:  # 試算表上明寫單位時，以表格為準
        unit_text = sheet_unit.group(1)
    unit = next((m for u, m in sorted(_FS_UNITS.items(), key=lambda x: -len(x[0])) if u in unit_text), 1)
    months = raw.get("period_months") or 12
    months = months if 1 <= months <= 12 else 12
    values: Dict[str, float] = {}
    found: List[Dict[str, Any]] = []
    for item in raw.get("items", []):
        fid = item.get("field")
        if fid not in FIELD_LABELS or fid in values:
            continue
        try:
            v = float(item["value"])
        except (TypeError, ValueError, KeyError):
            continue
        if table and not number_in_text(v, table):
            continue  # 試算表：AI 讀出的數字必須真的出現在原表格
        values[fid] = v * unit
        found.append({"field": fid, "label": item.get("source_text", ""), "raw": v})
    if not values:
        raise ValueError("AI 沒有在檔案中讀到可辨識的科目")
    notes = ["數字由 AI 從檔案讀取，請逐項核對後再帶入。"]
    if unit != 1:
        notes.append(f"報表金額單位為「{unit_text}」，已換算成元。")
    return {"values": values, "unit": float(unit), "months": months, "found": found, "notes": notes}
