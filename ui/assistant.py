"""線上助理：回答「這個畫面怎麼操作」「這個名詞是什麼」「這個數字怎麼算」。

- 先用規則式知識（各步驟說明、名詞小百科、算法教學）組成答案，AI 無法使用時直接回覆這份答案。
- 有設定 AI 金鑰時，把「目前步驟名稱＋規則式參考資料＋使用者的問題」交給 llm.client.call_text 改寫成口語回答。
  只送出步驟名稱與問題本身：不送公司資料、財務數字、聯絡人資訊。
- 助理不做任何財務計算，也不回答授信結果；需要判斷個案時，引導使用者預約專人。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from ui import glossary, guides

STEP_HELP: Dict[int, str] = {
    0: "第 1 步「開始」：先選擇您跟華南是否有往來。有往來可選一間展示企業並勾選授權，資料會自動帶入；"
       "沒有往來可以輸入統一編號查詢商工登記，或直接開始。最後選擇您對財務的熟悉程度，報告用語會跟著調整。",
    1: "第 2 步「諮詢項目」：選擇這次想評估的決策，例如購買設備、增聘人員或貸款。"
       "如果都不符合，選「其他」並用一句話描述，AI 會幫您判斷類別。",
    2: "第 3 步「公司背景」：確認產業、公司型態、員工數、營運年數與年營收區間（標 * 為必填）。"
       "營收、現金與借款等財務數字會在下一頁填寫。",
    3: "第 4 步「財務數據」：標示 * 的必填欄位需完成後才能產生報告；利率沒有想法時，可明確選用試算參考利率。"
       "不會算的話，點題目下方的「不會算？看算法」，裡面有算法、要準備的資料和小計算機。"
       "選填的補充資料可以打開「顯示補充財務數據」再填。",
    4: "分析中：系統正在計算現金流、報酬與三種情境，約需數秒，完成後會自動跳到報告。",
    5: "第 5 步「建議報告」：最上方是一句話結論，接著是關鍵指標、三情境比較、現金水位與風險提示。"
       "名詞下方有底線的，把滑鼠移上去就會看到說明。「如果……會怎樣？」可以拖曳拉桿即時試算；"
       "想更深入可以補充進階財務資料，或在頁面下方預約顧問、下載報告。",
}

QUICK_QUESTIONS = ["這一步要做什麼？", "毛利率怎麼算？", "DSCR 是什麼？", "需要準備哪些資料？"]

_DOCS = ["近一年損益表（營業收入、營業成本）", "存款餘額或對帳單", "現有貸款合約（金額、利率、每月還款）",
         "投資或採購的報價單", "客戶訂單或營收預估"]


def rule_answer(question: str, step: int, step_name: str) -> str:
    """不需要 AI 的回答：依問題關鍵字組合步驟說明、名詞解釋與算法教學。"""
    q = question.strip()
    parts: List[str] = []
    terms = glossary.lookup(q)
    for term, tip in list(terms.items())[:2]:
        parts.append(f"**{term}**：{tip}")
    for gid, g in guides.GUIDES.items():
        label = {"gross_margin": "毛利率", "capex": "投資金額", "loan_rate": "利率", "rate": "利率",
                 "delta_revenue": "營收", "amount": "借多少", "monthly_salary": "月薪", "delta_fixed": "固定開銷"}.get(gid)
        if label and label in q and ("算" in q or "怎麼" in q or "填" in q):
            docs = "、".join(g.get("docs", [])) or "無"
            parts.append(f"**怎麼算**：{g['how']}\n\n需要準備：{docs}")
            break
    if any(k in q for k in ("資料", "準備", "文件", "財報")):
        parts.append("建議先準備：\n" + "\n".join(f"- {d}" for d in _DOCS) + "\n\n沒有也沒關係，不確定的題目可以先用建議值，報告會標示來源。")
    if any(k in q for k in ("怎麼用", "做什麼", "操作", "下一步", "這一步", "怎麼辦", "看不懂")) or not parts:
        parts.insert(0, STEP_HELP.get(step, f"目前在「{step_name}」。"))
    if any(k in q for k in ("真人", "客服", "電話", "專人", "顧問")):
        parts.append("需要真人協助的話，請點右下角的「真人客服」。")
    return "\n\n".join(parts)


def _prompt(question: str, step_name: str, reference: str) -> str:
    return (
        "你是「中小企業 AI 財務決策助理」網頁上的操作小幫手。請根據參考資料，用 3–5 句繁體中文回答使用者的問題。\n"
        "規則：只回答網頁操作、名詞解釋與算法；不要自己編造或計算任何金額、利率；不要詢問或要求個人資料、帳號密碼；"
        "涉及核貸、實際利率或個案判斷時，請使用者點右下角「真人客服」預約專人。\n"
        f"使用者目前所在步驟：{step_name}\n"
        f"參考資料：\n{reference}\n"
        f"使用者的問題：{question}"
    )


def answer(question: str, step: int, step_name: str) -> Tuple[str, str]:
    """回傳 (回答, 來源)。來源：ai／rule。"""
    reference = rule_answer(question, step, step_name)
    try:
        from llm import client as llm_client
        if not llm_client.is_configured():
            return reference, "rule"
        text = "".join(llm_client.call_text(_prompt(question, step_name, reference), stream=False, timeout=15)).strip()
        return (text or reference), ("ai" if text else "rule")
    except Exception:  # AI 失敗一律改用規則式回答，不讓畫面壞掉
        return reference, "rule"
