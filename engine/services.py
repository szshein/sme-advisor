"""華南金融服務匹配（Level 3）：依確定性引擎的決策結果，挑選官方服務並填入一致的示意試算。

原則：
- 卡片上的金額、利率、期間、月付額一律直接取自推薦配置（financing_mix）或取得方案（acquisition_decision），
  不另外計算，避免前後不一致。
- 取得資產時，顯示引擎原始建議與同一份分析中的第二順位可行方案；UI 只負責呈現與切換。
- 中立：建議現金購買或暫緩時，不把它包裝成貸款商品。
- 商品資料來自 data/hnb_services.json（官網公開文字＋查證日期）；不虛構資格、利率、額度或核貸承諾。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "hnb_services.json"
ILLUSTRATIVE = "示意試算：依本次分析條件計算，不是銀行報價或核貸條件；實際額度、利率與期間以華南銀行審核結果為準。"


@lru_cache(maxsize=1)
def load_services() -> Dict[str, Dict[str, Any]]:
    with open(DATA_FILE, encoding="utf-8") as f:
        return {s["product_id"]: s for s in json.load(f)["services"]}


def _card(pid: str, **kw: Any) -> Dict[str, Any]:
    s = load_services()[pid]
    return {**{k: s[k] for k in ("product_id", "display_name", "provider", "official_url", "source_verified_date",
                                 "official_information", "eligibility_notes", "verification_status")},
            "illustrative_note": ILLUSTRATIVE, **kw}


def phoenix_may_apply(employees: int, years_operating: float) -> bool:
    """只用公司規模與年數做初步篩選（員工不含負責人未滿 5 人、設立未超過 5 年）；個人資格無法判斷。"""
    return employees - 1 < 5 and years_operating <= 5


def match_financing(plan: Optional[Dict[str, Any]], status: str, *, capex_kind: str = "equipment",
                    employees: int = 10, years_operating: float = 10) -> Dict[str, Any]:
    """製造業融資：依推薦配置的短期／長期部分各配一項服務。"""
    if plan is None or status == "none":
        return {"stance": "no_new_finance", "headline": "目前不建議申請新增融資",
                "advice": ["依目前假設，所有融資方案都會讓現金低於安全水位或償債能力不足。",
                           "可先降低投資金額、分階段執行、補充自有資金，或改善營收與毛利後再評估。",
                           "您仍可以自行預約顧問討論，系統不會預設送出任何申請。"],
                "cards": []}
    if not plan.get("invest", True):
        return {"stance": "defer", "headline": "建議暫緩投資，目前不建議申請新增融資", "advice": [], "cards": []}
    if plan["short"] <= 0 and plan["long"] <= 0:
        return {"stance": "cash", "headline": "建議以自有資金支應，不需新增融資",
                "advice": ["自有資金足以支應且仍保有安全水位；顧問諮詢為非必要選項。"], "cards": []}
    cards = []
    impact = (f"DSCR 最低 {plan['dscr']:.2f}、最低現金 {plan['min_cash']:,.0f} 元"
              if plan.get("dscr") is not None else f"最低現金 {plan['min_cash']:,.0f} 元")
    if plan["short"] > 0:
        cards.append(_card(
            "hn_working_capital", use="暫時周轉金（旺季備料、應收帳款）", need=plan["short"],
            own_suggest=plan["own"], amount=plan["short"], rate=plan["short_rate"],
            term=f"{plan['short_months']} 個月（{plan['short_repayment']}）",
            monthly_payment=plan["short"] * plan["short_rate"] / 12 if "一次還本" in (plan["short_repayment"] or "") else None,
            why="暫時周轉金會在短期內收回，用 1 年內的短期資金支應，收回後即可償還，利息成本較低。",
            cashflow=impact, confirm=["實際額度與利率", "是否需要擔保或信保", "到期還本或可否循環動用"]))
    if plan["long"] > 0:
        pid = {"equipment": "hn_equipment_loan", "premises": "hn_business_premises"}.get(capex_kind, "hn_mid_long_term")
        cards.append(_card(
            pid, use="資本支出（設備）" if pid == "hn_equipment_loan" else "中長期用途", need=plan["long"],
            own_suggest=plan["own"], amount=plan["long"], rate=plan["long_rate"],
            term=f"{plan['long_years']:.0f} 年（{plan['long_repayment']}）",
            monthly_payment=plan["monthly_payment_long"],
            why="設備會使用多年，用中長期貸款攤還，讓還款期間與設備效益期間相符、每月壓力較小。",
            cashflow=impact, confirm=["是否為全新機器設備", "擔保品與信保條件", "實際利率、成數與年限"]))
    if len(cards) == 2:
        cards[0]["pairing"] = cards[1]["pairing"] = (
            "兩項服務搭配使用：短期週轉金支應會收回的周轉需求，中長期貸款支應設備，兩筆還款已合併計入同一份現金流。")
    if phoenix_may_apply(employees, years_operating):
        cards.append(_card("hn_phoenix_loan", use="同一筆資金需求的政策性貸款管道（需確認資格）",
                           need=plan["short"] + plan["long"], amount=None, rate=None, term=None, monthly_payment=None,
                           why="公司規模與設立年數初步符合，但負責人年齡、創業課程等資格需自行確認。",
                           cashflow="未另行試算（利率依政策規定）", confirm=["負責人資格", "額度上限 200 萬元是否足夠"]))
    return {"stance": "finance", "headline": "依推薦配置，可評估以下華南服務", "advice": [], "cards": cards}


def _feasible_acquisition_options(decision: Dict[str, Any]) -> List[Dict[str, Any]]:
    """沿用 acquisition_decision 的可行條件與成本排序，不另建一套決策規則。"""
    options = [o for o in decision["options"] if o["key"] != "defer" and o.get("complete")
               and not o.get("below_safety") and (o.get("project_npv") or 0) > 0]
    return sorted(options, key=lambda o: o["pv_cost"])


def _cash_status(option: Dict[str, Any], safety: float) -> Dict[str, str]:
    """把引擎既有最低現金與安全水位轉成有文字的顯示狀態。"""
    if option.get("below_safety"):
        return {"level": "danger", "text": "低於安全水位"}
    minimum = option.get("min_cash")
    if minimum is not None and safety > 0 and minimum <= safety * 1.1:
        return {"level": "warning", "text": "接近安全水位"}
    return {"level": "success", "text": "高於安全水位"}


def _alternative_reason(recommended: Dict[str, Any], alternative: Dict[str, Any]) -> str:
    if alternative["pv_cost"] > recommended["pv_cost"]:
        return (f"{alternative['label']}也通過淨現值與現金安全水位檢查，但折現總成本高於"
                f"{recommended['label']}，因此本次列為第二順位。")
    return f"{alternative['label']}也通過淨現值與現金安全水位檢查，依既有成本排序列為第二順位。"


def _excluded_reason(decision: Dict[str, Any], recommended_key: str) -> str:
    reasons = []
    for option in decision["options"]:
        if option["key"] in (recommended_key, "defer"):
            continue
        if not option.get("complete"):
            detail = (option.get("notes") or ["資料不完整，無法做完整比較"])[0]
        elif option.get("below_safety"):
            detail = "會讓現金低於安全水位"
        elif (option.get("project_npv") or 0) <= 0:
            detail = "專案淨現值不為正"
        else:
            continue
        reasons.append(f"{option['label']}：{detail}")
    return "；".join(reasons) or "其餘方案未通過現有決策引擎的可行性條件。"


def _base_plan(option: Dict[str, Any], decision: Dict[str, Any], *, recommended: bool,
               reason: str) -> Dict[str, Any]:
    return {
        "key": option["key"], "label": option["label"], "available": option["key"] != "defer",
        "is_system_recommendation": recommended, "summary_reason": reason,
        "upfront": option.get("upfront"), "monthly_payment": option.get("monthly_payment"),
        "pv_cost": option.get("pv_cost"), "min_cash": option.get("min_cash"), "min_month": option.get("min_month"),
        "cash_status": _cash_status(option, float(decision.get("safety_level") or 0)),
        "illustrative_note": ILLUSTRATIVE,
    }


def _acquisition_plan(option: Dict[str, Any], decision: Dict[str, Any], *, recommended: bool,
                      reason: str) -> Dict[str, Any]:
    """把單一引擎方案與可查證服務資料組合；財務值不在此重算。"""
    plan = _base_plan(option, decision, recommended=recommended, reason=reason)
    key = option["key"]
    inputs = decision.get("inputs") or {}
    asset = decision.get("asset_type", "equipment")
    price = decision.get("price", inputs.get("price"))
    loan_amount = decision.get("loan_amount", inputs.get("loan_amount"))
    loan_rate = decision.get("loan_rate", inputs.get("loan_rate"))
    loan_years = decision.get("loan_years", inputs.get("loan_years"))
    lease = inputs.get("lease") or {}

    if key == "loan":
        pid = "hn_business_premises" if asset == "premises" else "hn_equipment_loan"
        service = _card(
            pid, use="購置自用營業場所" if asset == "premises" else "購置設備", need=price,
            own_suggest=option.get("upfront"), amount=loan_amount, rate=loan_rate,
            term=f"{loan_years:g} 年（本息平均攤還）" if loan_years else None,
            monthly_payment=option.get("monthly_payment"), why=reason,
            cashflow=f"最低現金 {option['min_cash']:,.0f} 元", confirm=["實際利率、成數與年限", "擔保條件"])
        plan.update(service_name=service.pop("display_name"), can_book=True, source_kind="official", **service)
    elif key == "lease":
        service = _card(
            "hn_leasing", use="設備或營業場所租賃諮詢", need=price, own_suggest=option.get("upfront"),
            amount=None, rate=None, term=f"{lease['months']} 個月" if lease.get("months") else None,
            monthly_payment=option.get("monthly_payment"), why=reason,
            cashflow=f"最低現金 {option['min_cash']:,.0f} 元",
            confirm=["是否提供此類資產的租賃", "租金、租期與期滿處理方式"])
        plan.update(service_name=service.pop("display_name"), can_book=True, source_kind="official", **service)
    elif key == "cash":
        plan.update(
            product_id="cash_purchase", service_name="以自有資金購買", provider="不需金融服務提供機構",
            official_url=None, source_verified_date=None, source_kind="analysis",
            official_information=["本方案不申請新增融資；所有金額與現金水位均來自本次取得方案分析。"],
            eligibility_notes="不涉及核貸條件；仍需確認付款後的營運周轉金是否足夠。",
            verification_status="analysis_result", use="以自有資金購置資產", need=price,
            own_suggest=option.get("upfront"), amount=None, rate=None,
            term=f"評估期間 {decision.get('months')} 個月" if decision.get("months") else None,
            why=reason, cashflow=f"最低現金 {option['min_cash']:,.0f} 元",
            confirm=["付款時程", "付款後可用現金", "營運周轉金需求"], can_book=True)
    else:  # 只有所有投資方案皆不可行時，才會以暫緩投資作為原始建議。
        plan.update(
            product_id="defer", service_name="暫不申請金融服務", provider="—", official_url=None,
            source_verified_date=None, source_kind="analysis", official_information=[],
            eligibility_notes="", verification_status="analysis_result", use="保留現金並改善投資條件",
            need=None, own_suggest=None, amount=None, rate=None, term=None, why=reason,
            cashflow=f"最低現金 {option['min_cash']:,.0f} 元" if option.get("min_cash") is not None else "—",
            confirm=[], can_book=False)
    return plan


def _unavailable_alternative(reason: str) -> Dict[str, Any]:
    return {
        "key": "no_alternative", "label": "目前沒有其他可行方案", "available": False,
        "is_system_recommendation": False, "summary_reason": reason,
        "upfront": None, "monthly_payment": None, "pv_cost": None, "min_cash": None, "min_month": None,
        "cash_status": {"level": "neutral", "text": "未通過可行性條件"},
        "product_id": None, "service_name": None, "provider": None, "official_url": None,
        "source_verified_date": None, "source_kind": "analysis", "official_information": [],
        "eligibility_notes": "", "verification_status": "not_available", "use": None, "need": None,
        "own_suggest": None, "amount": None, "rate": None, "term": None, "why": reason,
        "cashflow": None, "confirm": [], "can_book": False, "illustrative_note": ILLUSTRATIVE,
    }


def match_acquisition(decision: Dict[str, Any], *, employees: int = 1, years_operating: float = 5,
                      company_type: str = "") -> Dict[str, Any]:
    """一人公司取得資產：回傳原始建議與同一份引擎結果中的第二順位可行方案。"""
    del employees, years_operating, company_type  # 方案比較不以政策貸款資格改寫引擎排序。
    rec_key = decision["recommend"]
    options = {o["key"]: o for o in decision["options"]}
    recommended = options[rec_key]
    feasible = _feasible_acquisition_options(decision)
    alternative = next((o for o in feasible if o["key"] != rec_key), None)

    recommended_plan = _acquisition_plan(recommended, decision, recommended=True, reason=decision["reason"])
    if alternative is None:
        alternative_plan = _unavailable_alternative(_excluded_reason(decision, rec_key))
    else:
        alternative_plan = _acquisition_plan(
            alternative, decision, recommended=False, reason=_alternative_reason(recommended, alternative))

    stance = {"loan": "finance", "lease": "lease", "cash": "cash", "defer": "defer"}[rec_key]
    headline = ("比較系統建議與第二順位可行方案" if alternative is not None
                else ("所有投資方案皆不可行，目前不建議申請新增融資" if rec_key == "defer" else "目前只有一個可行方案"))
    advice = (["兩個方案都沿用同一份確定性財務分析；切換查看不會改變系統原始建議。"]
              if alternative is not None else [alternative_plan["summary_reason"]])
    cards = [recommended_plan] if recommended_plan.get("product_id") not in ("cash_purchase", "defer") else []
    return {"stance": stance, "headline": headline, "advice": advice, "recommended_key": rec_key,
            "plans": [recommended_plan, alternative_plan], "cards": cards}
