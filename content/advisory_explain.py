"""Phase 3 決策結果的按需 AI 白話解釋。

只接受引擎已算好的結果，不接收公司名稱、聯絡資料或原始輸入；LLM 只能改寫，
所有輸出數字都必須通過 llm.verify。任何失敗都回到同一份結果組成的規則式文字。
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from content.formatting import fmt_money, fmt_ratio
from llm import client as llm_client
from llm.prompts import TONE
from llm.verify import build_allowed, text_ok


def _plan(p: Dict[str, Any]) -> Dict[str, Any]:
    """只保留解釋決策需要的欄位，避免把逐月明細送給 LLM。"""
    return {k: p.get(k) for k in (
        "key", "label", "own", "short", "long", "short_months", "long_years",
        "short_repayment", "long_repayment", "monthly_payment_first", "total_interest",
        "dscr", "min_cash", "min_month", "safety", "feasible", "not_ok_reasons",
        "reasons", "pessimistic",
    )}


def financing_payload(advice: Dict[str, Any]) -> Dict[str, Any]:
    """製造業融資的精簡、可驗證解釋資料。"""
    inp = advice["inputs"]
    return {
        "module": "製造業融資配置",
        "status": advice["status"],
        "funding_need": {
            "total": inp["need"], "capex": inp["capex"], "permanent_wc": inp["permanent_wc"],
            "temporary_wc": inp["temporary_wc"], "cash_safety_level": inp["safety"],
        },
        "recommended": _plan(advice["recommended"]) if advice.get("recommended") else None,
        "compared_options": [_plan(p) for p in advice.get("plans", [])],
        "direction": advice.get("direction", []),
        "assumptions": advice.get("assumptions", []),
        "missing": advice.get("missing", []),
    }


def _option(o: Dict[str, Any]) -> Dict[str, Any]:
    return {k: o.get(k) for k in (
        "key", "label", "complete", "upfront", "monthly_payment", "pv_cost",
        "cumulative_cost", "project_npv", "equity_npv", "min_cash", "min_month",
        "payback_month", "breakeven_monthly_revenue", "opportunity_cost", "cost_vs_best",
        "ownership", "suits", "risk", "notes",
    )}


def acquisition_payload(decision: Dict[str, Any]) -> Dict[str, Any]:
    """一人公司取得方式的精簡、可驗證解釋資料。"""
    lv = decision.get("lease_vs_buy")
    lease = None if not lv else {
        "crossover_month": lv.get("crossover_month"),
        "max_monthly_rent": lv.get("max_monthly_rent"),
    }
    rec = decision.get("recommend")
    return {
        "module": "一人公司資產取得方式",
        "recommended": rec,
        "reason": decision.get("reason"),
        "evaluation_months": decision.get("months"),
        "discount_rate": decision.get("discount_rate"),
        "cash_safety_level": decision.get("safety_level"),
        "best_cost": decision.get("best_cost"),
        "best_liquidity": decision.get("best_liquidity"),
        "options": [_option(o) for o in decision.get("options", [])],
        "lease_vs_buy": lease,
        "recommended_pessimistic": (decision.get("pessimistic") or {}).get(rec),
        "conditional": decision.get("conditional", False),
        "assumptions": decision.get("assumed", []),
    }


def _financing_fallback(payload: Dict[str, Any]) -> str:
    rec = payload.get("recommended")
    if not rec:
        direction = payload.get("direction") or ["先保留現金，重新確認投資規模與營收假設。"]
        return "目前先不要新增融資，因為現有方案無法同時守住現金安全水位與償債能力。\n\n" + \
            "\n".join(f"- {x}" for x in direction)
    status = "這是條件式方向，補齊缺少資料後要再確認。" if payload.get("status") == "conditional" else \
        "這份配置已通過目前設定的現金與償債限制。"
    pess = rec.get("pessimistic") or {}
    pressure = "悲觀情境下仍符合限制。" if pess.get("feasible") else "悲觀情境下不再符合限制，應保留額外緩衝。"
    return (
        f"{status}\n\n"
        f"- 建議配置：自有資金 {fmt_money(rec['own'])}、短期借款 {fmt_money(rec['short'])}、"
        f"長期借款 {fmt_money(rec['long'])}。\n"
        f"- 償債與現金：DSCR {fmt_ratio(rec.get('dscr'))}，最低現金 {fmt_money(rec['min_cash'])}，"
        f"安全水位 {fmt_money(rec['safety'])}。\n"
        f"- 壓力提醒：{pressure}"
    )


def _acquisition_fallback(payload: Dict[str, Any]) -> str:
    rec_key = payload.get("recommended")
    opts = {o["key"]: o for o in payload.get("options", [])}
    rec = opts.get(rec_key) or {}
    intro = "這是條件式試算，資料補齊後要再確認。" if payload.get("conditional") else payload.get("reason") or ""
    lines: List[str] = [f"建議採用「{rec.get('label', rec_key)}」。{intro}"]
    if rec.get("complete"):
        lines.append(f"- 取得成本現值 {fmt_money(rec.get('pv_cost'))}，最低現金 {fmt_money(rec.get('min_cash'))}。")
    if rec_key == "defer" and rec.get("opportunity_cost") is not None:
        lines.append(f"- 暫緩可保留現金，但機會成本約 {fmt_money(rec['opportunity_cost'])}。")
    lv = payload.get("lease_vs_buy")
    if lv:
        cross = "超過試算期間" if lv.get("crossover_month") is None else f"第 {lv['crossover_month']} 個月"
        lines.append(f"- 租購交叉點為 {cross}，最高可接受月租約 {fmt_money(lv['max_monthly_rent'])}。")
    pess = payload.get("recommended_pessimistic")
    if pess and rec_key != "defer":
        lines.append("- 悲觀情境下現金" + ("會低於安全水位，需預留緩衝。" if pess.get("below_safety") else "仍高於安全水位。"))
    return "\n".join(lines)


def fallback(kind: str, payload: Dict[str, Any]) -> str:
    return _financing_fallback(payload) if kind == "financing" else _acquisition_fallback(payload)


def prompt(kind: str, payload: Dict[str, Any], literacy: str) -> str:
    subject = "融資配置" if kind == "financing" else "資產取得方式"
    return f"""請把下方「引擎結果」改寫成適合中小企業老闆閱讀的{subject}解釋。

規則：
- 先用一句話說明建議，再用不超過 3 點說明原因、風險與下一步。
- 只能引用引擎結果已出現的數字；不可計算、推估或新增數字，不確定就不寫數字。
- 不要推薦任何銀行商品，不要承諾核貸、利率或額度。
- 若 status 是 conditional 或 conditional 為 true，要明確說明這只是條件式方向。
- 使用繁體中文（台灣用語）。語氣：{TONE.get(literacy, TONE['略懂'])}

引擎結果：
{json.dumps(payload, ensure_ascii=False, indent=1, default=str)}"""


def explain(kind: str, payload: Dict[str, Any], literacy: str) -> Tuple[str, str]:
    """回傳（文字、來源）；來源為 ai 或 rule_*，且永遠有規則式備援。"""
    rule = fallback(kind, payload)
    if not llm_client.is_configured():
        return rule, "rule_no_key"
    try:
        text = "".join(llm_client.call_text(prompt(kind, payload, literacy), stream=False, timeout=20)).strip()
    except Exception:
        return rule, "rule_error"
    if not text_ok(text, build_allowed(payload)):
        return rule, "rule_unverified"
    return text, "ai"
