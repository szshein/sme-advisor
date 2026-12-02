"""專有名詞小百科：報告中的術語加底線，滑鼠移上去（手機點一下）顯示白話解釋。

annotate(text) 會先轉義文字，再把已知術語包成 <span class="hn-term" data-tip="…">，可直接放進 unsafe_allow_html。
解釋文字為固定字串，只說明概念，不包含任何計算結果。
"""
from __future__ import annotations

import html
import re
from typing import Dict, Set

TERMS: Dict[str, str] = {
    "淨現值": "NPV：把未來每年賺到的錢，依資金成本折算回今天的價值，再扣掉投入金額。大於 0 代表這筆投資划算。",
    "NPV": "淨現值：把未來每年賺到的錢，依資金成本折算回今天的價值，再扣掉投入金額。大於 0 代表這筆投資划算。",
    "內部報酬率": "IRR：讓淨現值剛好等於 0 的報酬率，可以想成這筆投資的「年化報酬」。高於資金成本代表值得投資。",
    "IRR": "內部報酬率：讓淨現值剛好等於 0 的報酬率，可以想成這筆投資的「年化報酬」。高於資金成本代表值得投資。",
    "償債能力": "DSCR：每年賺到的現金 ÷ 每年要還的本金加利息。1 代表剛好打平，銀行通常希望至少 1.25。",
    "DSCR": "償債能力（債務保障倍數）：每年賺到的現金 ÷ 每年要還的本金加利息。1 代表剛好打平，銀行通常希望至少 1.25。",
    "回收期": "投入的錢，需要幾年才能靠新增的現金流賺回來。越短代表資金越快回籠。",
    "毛利率": "（營收 − 材料、進貨等直接成本）÷ 營收。代表每賣 100 元，扣掉直接成本後還剩多少。",
    "淨利率": "稅後淨利 ÷ 營收。扣掉所有成本、費用與稅之後，每 100 元營收真正留下多少。",
    "安全水位": "帳上至少要保留的現金。本系統以 3 個月固定支出估算，低於這條線代表週轉可能吃緊。",
    "現金水位": "每個月月底帳上預估還有多少現金，用來判斷會不會發生週轉不靈。",
    "敏感度": "把某一項假設調高或調低 20%，看結果變化多少。變化越大，代表這個數字越需要估準。",
    "折現率": "把未來的錢換算成今天價值時使用的年利率，本系統以 8% 估計資金成本。",
    "本息平均攤還": "每個月還款金額固定，前期利息比例較高、本金較少，後期逐漸相反。",
    "週轉金": "支應備料、旺季、等客戶付款等短期資金缺口的錢，通常 1 年內還清。",
    "信用保證": "由中小企業信用保證基金替企業提供部分保證，擔保品不足的企業也較有機會取得貸款。",
    "營業現金流": "公司日常營運實際流入、流出的現金，與帳面上的利潤不一定相同。",
    "折舊": "把設備的購買成本分攤到可使用的年數，每年認列一部分費用。",
    "損益兩平": "營收剛好打平成本、不賺不賠的點。",
    "雇主負擔": "除了薪水之外，公司要另外支付的勞保、健保、勞退提繳等，本系統以薪資 1.2 倍估計。",
    "示意利率": "為了試算使用的參考利率，不代表銀行核貸條件；實際利率以華南銀行審核結果為準。",
    "總利息": "整個還款期間，除了本金之外另外付給銀行的利息總和。",
    "可信度": "依您提供的資料完整程度評分。使用越多系統預設值，分數越低，結果越需要再確認。",
}

# 同義詞群組：同一段文字裡，同一個概念只標示第一次出現的位置
_GROUP = {"淨現值": "npv", "NPV": "npv", "內部報酬率": "irr", "IRR": "irr", "償債能力": "dscr", "DSCR": "dscr"}
_PATTERN = re.compile("|".join(re.escape(t) for t in sorted(TERMS, key=len, reverse=True)))


def annotate(text: object, seen: Set[str] | None = None) -> str:
    """轉義文字並為術語加上說明。seen 可在多段文字間共用，避免同一張卡片重複標示。"""
    escaped = html.escape(str(text))
    seen = set() if seen is None else seen

    def wrap(m: re.Match) -> str:
        term = m.group(0)
        group = _GROUP.get(term, term)
        if group in seen:
            return term
        seen.add(group)
        tip = html.escape(TERMS[term], quote=True)
        return f'<span class="hn-term" tabindex="0" data-tip="{tip}">{term}</span>'

    return _PATTERN.sub(wrap, escaped)


def lookup(question: str) -> Dict[str, str]:
    """找出問題中提到的術語（給線上助理使用）。"""
    found: Dict[str, str] = {}
    for term in sorted(TERMS, key=len, reverse=True):
        if term.lower() in question.lower() and _GROUP.get(term, term) not in {_GROUP.get(t, t) for t in found}:
            found[term] = TERMS[term]
    return found
