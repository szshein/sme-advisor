"""所有 prompt 模板（第 6 節）。LLM 永遠不計算數字，只能引用提供給它的資料。"""
from __future__ import annotations

import json
from typing import Any, Dict, List

SYSTEM = (
    "你是華南銀行中小企業財務顧問系統的分析助理。使用繁體中文（台灣用語）。"
    "你不得自行計算或編造任何數字，只能使用提供給你的資料。若資料不足，直接說明不足之處。"
)

TONE = {
    "完全不懂": "對象完全不懂財務：不要用術語；非用不可時，術語後立刻用生活比喻解釋（例如「DSCR 就是賺的錢夠不夠付貸款」）。句子要短。",
    "略懂": "對象略懂財務：可以用術語，但每個術語加一句白話解釋。",
    "熟悉": "對象熟悉財務：可直接使用專業術語，並點出數字之間的關係。",
}


def _j(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1, default=str)


# 6.1 需求分類 ---------------------------------------------------------------
def classify_prompt(text: str) -> str:
    return f"""請判斷中小企業老闆的需求屬於以下哪一類：擴廠或新增產線、購買設備、增聘人員、長短期融資、貸款。
- 「長短期融資」：週轉金、備料、旺季資金、比較短期或長期資金。
- 「貸款」：單純想借一筆錢、了解每月還款。
輸出 category、confidence（0 到 1）、reason（一句話，引用使用者原文的關鍵字）。

使用者的描述：
「{text}」"""


# 6.2 追問選題 ---------------------------------------------------------------
def questions_prompt(category: str, known: Dict[str, Any], bank: List[Dict[str, Any]], literacy: str) -> str:
    items = [{"id": q["id"], "題目": q["text"], "說明": q.get("help", ""), "關鍵": bool(q.get("key"))} for q in bank]
    return f"""使用者想評估「{category}」。以下是題庫，請挑出對這次分析**最需要**的 3 到 5 題（依重要性排序），
並依使用者的財務熟悉程度改寫題目措辭，讓他更容易回答。

規則：
- id 只能從題庫中挑選，不可自創。
- 「關鍵」為 true 的題目會直接影響計算結果，必須優先入選；沒有挑到的題目會使用系統建議值。
- 改寫只改措辭，不可改變題意，不可在題目中加入任何數字或建議值。
- 每題改寫後不超過 25 字，口語、直接，結尾用問號。
- 語氣：{TONE.get(literacy, TONE['略懂'])}

目前已知的公司資料：
{_j(known)}

題庫：
{_j(items)}"""


# 6.2b 自適應問卷（Financial Statement First）----------------------------------
def intake_prompt(scenario: str, context: Dict[str, Any], candidates: List[Dict[str, Any]], literacy: str) -> str:
    items = [{"id": q["id"], "題目": q["text"], "說明": q.get("help", "")} for q in candidates]
    return f"""你在協助中小企業老闆回答財務決策問卷。系統已經依規則挑出下列「尚未取得、會影響本次決策」的核心問題，
請依使用者情況排序（最重要的放前面），並把題目改寫成他容易理解的說法。

規則：
- id 只能使用下列候選題的 id，不可新增、刪除或自創欄位；每一題都要輸出。
- 改寫只改措辭，不可改變題意，不可加入任何數字、金額或建議值。
- 每題改寫後不超過 25 字，口語、直接，結尾用問號。
- 已經知道的資料不要再問（候選題已排除，不需另外處理）。
- 語氣：{TONE.get(literacy, TONE['略懂'])}

情境與已知資料：
{_j(context)}

候選題：
{_j(items)}"""


# 6.3 假設抽取 ---------------------------------------------------------------
def extract_prompt(free_text: str, fields: List[Dict[str, Any]], current: Dict[str, Any]) -> str:
    return f"""使用者在補充說明中可能提到了具體數字。請**只抽取使用者明確寫出的數字**，對應到下列欄位。

規則：
- field 必須是下列欄位 id 之一；沒有明確對應的就不要輸出。
- value 只填使用者原文中的數字本身，不可推算、換算或估計；unit 填原文的單位（例如「萬」「元」「%」「年」「人」「個月」）。
- evidence_quote 必須是使用者原文中的一段原句。
- 沒有任何可抽取的數字時，回傳空陣列。

可用欄位：
{_j(fields)}

目前的假設（供參考，不要重複輸出相同的值）：
{_j(current)}

使用者的補充說明：
「{free_text}」"""


# 6.4 合理性檢查 -------------------------------------------------------------
def sanity_prompt(assumptions: Dict[str, Any], industry: Dict[str, Any], company: Dict[str, Any],
                  rule_warnings: List[Dict[str, str]]) -> str:
    return f"""請以銀行授信顧問的角度，檢查下列假設是否合理，找出值得提醒老闆的風險。

規則：
- 最多 3 則，沒有值得提醒的就回傳空陣列。
- 不得與「已有的規則式警示」重複（主題相同就算重複）。
- explanation 只能引用下方資料中出現的數字，不可自行計算新數字。
- source 為 default 的欄位是系統預設值、llm 是從文字推斷。「使用預設值」本身已在資料可信度區塊說明，不要再當成警示；
  只有當某個預設值明顯不符合這家公司的狀況時才提出。
- 文字中不要出現 source、default、llm 等英文欄位名稱，數量用整數（例如「1 人」）。
- 注意每個數字的單位（元/月、元/年、元）。不可拿不同單位的數字互相比較（例如每年的開銷不能直接跟每月固定支出比）。
- 只提出有明確依據、銀行顧問真的會在意的風險（例如客戶集中、季節性、擔保品、產業景氣），不要為了湊數而輸出。
- 營收成長率、回收期、DSCR、還款能力／還款壓力、現金水位、借款占營收比例已由規則檢查與計算處理，不要再提。
- title 不超過 15 字。

公司資料：
{_j(company)}

假設（含來源）：
{_j(assumptions)}

產業參考值（目前為示意數據）：
{_j(industry)}

已有的規則式警示：
{_j([w['title'] for w in rule_warnings])}"""


# 6.5 白話報告 ---------------------------------------------------------------
def report_prompt(summary: Dict[str, Any], literacy: str, products: List[Dict[str, Any]],
                  metric_ids: List[str]) -> str:
    return f"""請根據下方「計算結果」為中小企業老闆撰寫白話財務建議。

**數字規則（最重要）**：
- 只能使用「計算結果」中出現的數字（可四捨五入，可把元換成萬元，例如 2054781 寫成 205 萬）。
- 不得自行加減乘除算出新的數字，不得編造任何數字。不確定的就不要寫數字。

- 金額請直接使用 display 中已格式化的寫法（例如「205.5 萬元」「50,400 元」），不要寫成 2054781 這種原始數字。

輸出欄位：
- headline：一句話結論（45 字內），像顧問對老闆說話：先給「做／不做／可以做但要注意」的判斷，再給**最重要的一個提醒或行動**。
  - overall_light 為 yellow 或 red 時，一定要點出主要風險或對策。
  - 不要在任何文字中提到「燈號」「黃燈」「紅色」「green」等字眼，畫面上已經有燈號，直接說結論。
  - 若有 loan_term_suggestion，headline 要提到建議把貸款拉長到幾年。
  - 範例：「這台設備值得買，但建議貸款年限拉長到 7 年，現金壓力會小很多。」
- overall_light：直接使用計算結果中的 overall_light。
- metric_explanations：依序為 {metric_ids} 各寫一句白話解讀（50 字內），metric_id 必須完全一致。
  不要只重複數字，要說明它代表好還是不好、為什麼（可參考 metric_lights：green＝良好、yellow＝注意、red＝警示）。
- scenario_notes：樂觀、基準、悲觀各一句（40 字內），說明在該情況下老闆的處境。
- strategies：2 到 4 點具體可執行的財務策略，title 15 字內、detail 60 字內，每點都要引用計算結果中的數字。
  - 若有 loan_term_suggestion，第一點必須是「拉長貸款年限」並引用其中的年限與悲觀情境 DSCR 變化。
  - 若有 comparison（短期 vs 長期），必須有一點說明建議哪一種與原因。
  - 不要只是重述數字，要告訴老闆該做什麼。
- product_reasons：為下列每個產品寫一句「為什麼適合您」（50 字內），連結到這位老闆的具體狀況；product_id 必須完全一致；不得提及任何利率或額度。

語氣：{TONE.get(literacy, TONE['略懂'])}

對應產品：
{_j(products)}

計算結果：
{_j(summary)}"""


# 財報讀取（PDF／圖片）--------------------------------------------------------
def financials_prompt(fields: Dict[str, str], table: str = "") -> str:
    source = (f"下面是一份中小企業財務報表的表格內容（每列以「|」分隔欄位）：\n\n{table}\n\n" if table
              else "這是一份中小企業的財務報表（損益表與資產負債表）。")
    return f"""{source}請**只讀出**下列科目的數字，不要做任何計算。科目名稱可能和下面寫的不完全一樣（例如「銷貨收入」就是營業收入），請依會計意義對應。

規則：
- field 只能是下列 id 之一；報表上找不到的科目就不要輸出，不可推估。
- value 照報表上「本期」（最近一期）那一欄的數字填寫，不換算單位；括號代表負數，請填負號。
- unit 填報表標示的金額單位：「元」「千元」或「萬元」；沒有標示就填「元」。
- period_months 填這份損益表涵蓋幾個月（全年為 12）；看不出來就填 12。
- source_text 填你在報表上看到的那一行原文（科目名稱與數字）。

可讀取的科目（id：名稱）：
{_j(fields)}"""


# 6.6 理專客戶摘要（第 3 輪使用）----------------------------------------------
def lead_summary_prompt(company: Dict[str, Any], summary: Dict[str, Any], booking_type: str,
                        product_ids: List[str]) -> str:
    return f"""客戶剛預約了「{booking_type}」。請為負責的理專寫一份客戶摘要。

輸出：
- summary：3 句以內，說明客戶是誰、想做什麼、財務體質重點（只能引用下方數字）。
- key_needs：2 到 4 個需求標籤（每個 8 字內）。
- suggested_products：只能從 {product_ids} 中挑選。
- opening_line：理專打電話時的開場白（一句話，親切、具體提到客戶的需求）。
- priority：依金額大小與 DSCR 判斷 high／medium／low 潛力。

公司資料：
{_j(company)}

計算結果摘要：
{_j(summary)}"""
