"""華南金融服務匹配（Level 3）：依確定性引擎的決策結果，挑選官方服務並填入一致的示意試算。

原則：
- 卡片上的金額、利率、期間、月付額一律直接取自推薦配置（financing_mix）或取得方案（acquisition_decision），
  不另外計算，避免前後不一致。
- 中立：建議現金購買、租賃或暫緩時，不推薦貸款商品；只保留可自主選擇的顧問諮詢。
- 商品資料來自 data/hnb_services.json（官網公開文字＋查證日期）；不虛構資格、利率、額度或核貸承諾。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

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


def match_acquisition(decision: Dict[str, Any], *, employees: int = 1, years_operating: float = 5,
                      company_type: str = "") -> Dict[str, Any]:
    """一人公司取得資產：依推薦方案決定是否推薦金融服務。"""
    rec = decision["recommend"]
    opts = {o["key"]: o for o in decision["options"]}
    asset = decision.get("asset_type", "equipment")
    if rec == "defer":
        return {"stance": "defer", "headline": "目前不建議申請新增融資",
                "advice": ["依目前假設，投資方案的效益不足或會讓現金低於安全水位。",
                           "可先提高營收、降低投資金額，或延後到現金更充裕時再評估。",
                           "您仍可以自行預約顧問討論，系統不會預設送出任何申請。"], "cards": []}
    if rec == "cash":
        return {"stance": "cash", "headline": "建議以現金購買，不需新增融資",
                "advice": ["現金購買後仍保有安全水位；若想保留更多周轉金，可自行參考貸款購買的比較。",
                           "顧問諮詢為非必要選項。"], "cards": []}
    if rec == "lease":
        return {"stance": "lease", "headline": "建議以租賃取得",
                "advice": ["租賃的成本與現金水位已在上方比較；租賃報價請向出租方取得。"],
                "cards": [_card("hn_leasing", use="設備或營業場所租賃諮詢", need=None, amount=None, rate=None,
                                term=f"{opts['lease'].get('monthly_payment', 0):,.0f} 元／月（您輸入的租金）",
                                monthly_payment=opts["lease"].get("monthly_payment"),
                                why="租賃不需一次付出大筆資金，適合不確定會用多久或技術汰換快的資產。",
                                cashflow=f"最低現金 {opts['lease']['min_cash']:,.0f} 元",
                                confirm=["是否提供此類資產的租賃", "租金、租期與期滿處理方式"])]}
    loan = opts["loan"]
    pid = "hn_business_premises" if asset == "premises" else "hn_equipment_loan"
    term = decision.get("loan_years")
    cards = [_card(pid, use="購置設備" if asset != "premises" else "購置自用營業場所",
                   need=decision.get("price"), own_suggest=loan["upfront"], amount=decision.get("loan_amount"),
                   rate=decision.get("loan_rate"), term=f"{term:g} 年（本息平均攤還）" if term else None,
                   monthly_payment=loan["monthly_payment"],
                   why="貸款購買能保留周轉金，且在評估期間內的取得成本較低。",
                   cashflow=f"最低現金 {loan['min_cash']:,.0f} 元", confirm=["實際利率、成數與年限", "擔保條件"])]
    if phoenix_may_apply(employees, years_operating):
        cards.append(_card("hn_phoenix_loan", use="同一筆資金需求的政策性貸款管道（需確認資格）",
                           need=decision.get("loan_amount"), amount=None, rate=None, term=None, monthly_payment=None,
                           why="公司規模與設立年數初步符合，但負責人年齡、創業課程等資格需自行確認。",
                           cashflow="未另行試算（利率依政策規定）", confirm=["負責人資格"]))
    return {"stance": "finance", "headline": "依比較結果，可評估以下華南服務", "advice": [], "cards": cards}
