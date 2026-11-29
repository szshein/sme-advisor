"""各諮詢項目的追問題庫。

每題欄位：
  id       欄位名稱（也是 Assumptions 的 key，LLM 抽取時只能使用這些 id）
  text     題目
  type     money（元）／percent（以 % 輸入、內部存小數）／int／years／months／select
  default  建議值：函式 (ctx) → 值；ctx 含 company、industry、answers（前面題目的答案）
  unit、help、min、max、options（select 用）
  key      是否為關鍵欄位（影響資料可信度分數）
題目順序即重要性：LLM 失敗時直接使用前 4 題。
"""
from __future__ import annotations

from typing import Any, Dict, List

from engine.common import DEFAULTS

Question = Dict[str, Any]


def _ans(ctx: Dict[str, Any], key: str, fallback: float) -> float:
    value = ctx.get("answers", {}).get(key)
    return fallback if value is None else value


def _investment_bank(is_plant: bool) -> List[Question]:
    life_default = DEFAULTS["life_plant"] if is_plant else DEFAULTS["life_equipment"]
    capex_default = 10_000_000 if is_plant else 3_000_000
    noun = "擴廠／新產線" if is_plant else "設備"
    return [
        {"id": "capex", "text": f"這次{noun}的投資金額大約多少？", "type": "money", "unit": "元",
         "default": lambda c: capex_default, "min": 10_000, "max": 5_000_000_000, "key": True,
         "help": "含設備、安裝、運費等一次性支出。"},
        {"id": "delta_revenue", "text": "投資完成後，每年預計可以多做多少營收？", "type": "money", "unit": "元/年",
         "default": lambda c: round(c["company"].annual_revenue * 0.15, -4), "min": 0, "max": 10_000_000_000, "key": True,
         "help": "以產能全開時估計；系統會自動假設第 1 年只達成 60%。"},
        {"id": "loan_amount", "text": "其中打算向銀行借多少？", "type": "money", "unit": "元",
         "default": lambda c: round(_ans(c, "capex", capex_default) * 0.8, -4), "min": 0, "max": 5_000_000_000, "key": True,
         "help": "沒有要貸款請填 0；建議值為投資金額的 8 成。"},
        {"id": "loan_years", "text": "希望貸款分幾年還？", "type": "years", "unit": "年",
         "default": lambda c: 7 if is_plant else 5, "min": 1, "max": 20, "key": False,
         "help": "年限越長，每月還款越少，但總利息越多。"},
        {"id": "gross_margin", "text": "新增的營收，毛利率大約多少？", "type": "percent", "unit": "%",
         "default": lambda c: c["industry"].gross_margin, "min": 0.01, "max": 0.95, "key": True,
         "help": "毛利率 =（營收 − 材料等直接成本）÷ 營收。建議值為產業參考值。"},
        {"id": "delta_fixed", "text": "每年會多出多少維修、人力、水電等固定開銷？", "type": "money", "unit": "元/年",
         "default": lambda c: round(_ans(c, "capex", capex_default) * (0.08 if is_plant else 0.05), -4),
         "min": 0, "max": 1_000_000_000, "key": True,
         "help": f"建議值為投資金額的 {'8' if is_plant else '5'}%。"},
        {"id": "life_years", "text": f"{noun}預計可以用幾年？", "type": "years", "unit": "年",
         "default": lambda c: life_default, "min": 1, "max": 50, "key": False,
         "help": "用於計算折舊；系統以直線法、無殘值估計。"},
        {"id": "loan_rate", "text": "貸款年利率大約多少？", "type": "percent", "unit": "%",
         "default": lambda c: DEFAULTS["rate_long"], "min": 0.0, "max": 0.20, "key": False,
         "help": "建議值為示意利率，實際以銀行核定為準。"},
    ]


def _hiring_bank() -> List[Question]:
    return [
        {"id": "headcount", "text": "打算增聘幾位？", "type": "int", "unit": "人",
         "default": lambda c: 1, "min": 1, "max": 500, "key": True, "help": ""},
        {"id": "monthly_salary", "text": "每位的月薪大約多少？", "type": "money", "unit": "元/月",
         "default": lambda c: 40_000, "min": 27_470, "max": 1_000_000, "key": True,
         "help": "系統會再乘上 1.2 倍，估算勞健保、勞退等雇主負擔。"},
        {"id": "revenue_per_person", "text": "每位新人每月預計能帶來多少營收？", "type": "money", "unit": "元/月",
         "default": lambda c: round(c["company"].annual_revenue / max(c["company"].employees, 1) / 12 * 0.5, -3),
         "min": 0, "max": 100_000_000, "key": True,
         "help": "行政、支援性職位可填 0。建議值為公司目前每人平均產值的一半。"},
        {"id": "ramp_months", "text": "新人到職後，大約幾個月能開始貢獻？", "type": "months", "unit": "個月",
         "default": lambda c: int(DEFAULTS["hiring_ramp_months"]), "min": 0, "max": 24, "key": False,
         "help": "這段期間只有成本、沒有營收。"},
        {"id": "gross_margin", "text": "新人帶來的營收，毛利率大約多少？", "type": "percent", "unit": "%",
         "default": lambda c: c["industry"].gross_margin, "min": 0.01, "max": 0.95, "key": True,
         "help": "建議值為產業參考值。"},
    ]


def _financing_bank(compare: bool) -> List[Question]:
    return [
        {"id": "amount", "text": "需要借多少錢？", "type": "money", "unit": "元",
         "default": lambda c: round(c["company"].monthly_fixed_cost * 2, -4), "min": 10_000, "max": 5_000_000_000,
         "key": True, "help": "建議值為 2 個月的固定支出。"},
        {"id": "purpose", "text": "這筆錢主要用在哪裡？", "type": "select", "unit": "",
         "options": ["週轉", "購置資產", "償還其他債務"], "default": lambda c: "週轉", "key": True,
         "help": "週轉：備料、旺季、等客戶付款；購置資產：設備、車輛、裝修等。"},
        {"id": "years", "text": "希望分幾年還？", "type": "years", "unit": "年",
         "default": lambda c: 1 if _ans(c, "purpose", "週轉") == "週轉" else 5, "min": 1, "max": 20, "key": False,
         "help": "1 年為短期週轉；3–7 年為中長期貸款。" + ("系統會同時比較短期與長期兩種方案。" if compare else "")},
        {"id": "delta_revenue", "text": "這筆資金預計能多帶來多少年營收？", "type": "money", "unit": "元/年",
         "default": lambda c: 0, "min": 0, "max": 10_000_000_000, "key": True,
         "help": "例如旺季多備料能多賣的金額；不確定可填 0（只看現有現金流是否付得起）。"},
        {"id": "gross_margin", "text": "這些新增營收的毛利率大約多少？", "type": "percent", "unit": "%",
         "default": lambda c: c["industry"].gross_margin, "min": 0.01, "max": 0.95, "key": False,
         "help": "建議值為產業參考值。"},
        {"id": "rate", "text": "貸款年利率大約多少？", "type": "percent", "unit": "%",
         "default": lambda c: DEFAULTS["rate_short"] if _ans(c, "years", 1) <= 1 else DEFAULTS["rate_long"],
         "min": 0.0, "max": 0.20, "key": False,
         "help": "建議值為示意利率（短期 3.0%、長期 3.5%），實際以銀行核定為準。"},
    ]


QUESTION_BANK: Dict[str, List[Question]] = {
    "擴廠或新增產線": _investment_bank(is_plant=True),
    "購買設備": _investment_bank(is_plant=False),
    "增聘人員": _hiring_bank(),
    "長短期融資": _financing_bank(compare=True),
    "貸款": _financing_bank(compare=False),
}

FIELD_LABELS: Dict[str, str] = {
    "capex": "投資金額", "delta_revenue": "預期增量營收", "loan_amount": "貸款金額", "loan_years": "貸款年限",
    "gross_margin": "毛利率", "delta_fixed": "新增固定開銷", "life_years": "耐用年限", "loan_rate": "貸款利率",
    "headcount": "增聘人數", "monthly_salary": "月薪", "revenue_per_person": "每人帶來的營收",
    "ramp_months": "開始貢獻月數", "amount": "借款金額", "purpose": "資金用途", "years": "還款年限", "rate": "貸款利率",
}


def get_questions(category: str) -> List[Question]:
    return QUESTION_BANK[category]


def fallback_questions(category: str, n: int = 4) -> List[Question]:
    """LLM 失敗時使用：題庫前 n 題原文。"""
    return QUESTION_BANK[category][:n]


def compute_defaults(category: str, company: Any, industry: Any, answers: Dict[str, Any]) -> Dict[str, Any]:
    """依序計算每題的建議值（後面的題目可參考前面題目的答案）。"""
    ctx: Dict[str, Any] = {"company": company, "industry": industry, "answers": {}}
    out: Dict[str, Any] = {}
    for q in QUESTION_BANK[category]:
        value = q["default"](ctx)
        out[q["id"]] = value
        ctx["answers"][q["id"]] = answers.get(q["id"], value)
    return out
