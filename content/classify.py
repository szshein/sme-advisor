"""需求分類的規則式備援（第 6.1 節：LLM 失敗時使用關鍵字比對）。"""
from __future__ import annotations

from typing import Dict, List, Tuple

KEYWORDS: Dict[str, List[str]] = {
    "擴廠或新增產線": ["擴廠", "產線", "廠房", "新廠", "產能", "分店", "展店", "門市", "店面", "裝修"],
    "購買設備": ["設備", "機器", "機台", "加工機", "CNC", "車輛", "貨車", "電腦", "生財器具", "冷凍"],
    "增聘人員": ["聘", "請人", "員工", "人力", "人手", "招募", "設計師", "業務", "工程師", "助理"],
    "長短期融資": ["週轉", "周轉", "備料", "旺季", "應收", "現金流", "資金缺口", "融資", "短期", "長期"],
    "貸款": ["貸款", "借錢", "借款", "利率", "還款", "房貸", "信貸", "負債", "還債"],
}


def classify_keywords(text: str) -> Tuple[str, float, str]:
    """回傳（類別, 信心 0–1, 理由）。都沒有命中時預設為「貸款」，信心低。"""
    scores = {cat: [kw for kw in kws if kw.lower() in text.lower()] for cat, kws in KEYWORDS.items()}
    best = max(scores, key=lambda c: len(scores[c]))
    hits = scores[best]
    if not hits:
        return "貸款", 0.2, "沒有找到明確的關鍵字，先以一般貸款評估，您可以改選。"
    confidence = min(0.5 + 0.15 * len(hits), 0.9)
    return best, confidence, f"您提到「{'、'.join(hits[:3])}」。"
