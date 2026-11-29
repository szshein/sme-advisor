"""公司資料、假設與計算參數的 pydantic 模型。"""
from __future__ import annotations

from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

Source = Literal["user", "default", "llm"]
Category = Literal["擴廠或新增產線", "購買設備", "增聘人員", "長短期融資", "貸款"]
CATEGORIES: List[str] = ["擴廠或新增產線", "購買設備", "增聘人員", "長短期融資", "貸款"]

REVENUE_BANDS: Dict[str, float] = {
    # 區間 → 計算時使用的中位數（元）；「1 億以上」無上限，暫以 1.5 億估計
    "500 萬以下": 2_500_000,
    "500 萬–3,000 萬": 17_500_000,
    "3,000 萬–1 億": 65_000_000,
    "1 億以上": 150_000_000,
}
COMPANY_TYPES: List[str] = ["一人公司", "小型企業（10 人以下）", "中型企業", "製造工廠", "其他"]


class CompanyProfile(BaseModel):
    """Step 1 公司背景。"""
    name: str = ""
    industry: str
    company_type: str = "小型企業（10 人以下）"
    employees: int = Field(5, ge=1, le=10000)
    revenue_band: str = "500 萬–3,000 萬"
    revenue_exact: Optional[float] = Field(None, ge=0)   # 使用者填的精確營收；None 代表用區間中位數
    years_operating: float = Field(5, ge=0, le=200)
    monthly_fixed_cost: float = Field(500_000, ge=0)
    has_loan: bool = False
    loan_principal: float = Field(0, ge=0)
    loan_rate: float = Field(0.03, ge=0, le=0.20)
    loan_monthly_payment: float = Field(0, ge=0)
    cash: float = Field(1_000_000, ge=0)
    is_customer: bool = False

    @property
    def annual_revenue(self) -> float:
        if self.revenue_exact is not None and self.revenue_exact > 0:
            return float(self.revenue_exact)
        return REVENUE_BANDS.get(self.revenue_band, 17_500_000)

    @property
    def revenue_is_estimated(self) -> bool:
        return not (self.revenue_exact is not None and self.revenue_exact > 0)

    @property
    def existing_monthly_payment(self) -> float:
        return self.loan_monthly_payment if self.has_loan else 0.0


class IndustryRef(BaseModel):
    gross_margin: float
    net_margin: float
    revenue_growth_ref: float
    source: str

    @property
    def is_placeholder(self) -> bool:
        return self.source.startswith("placeholder")


class AssumptionItem(BaseModel):
    value: Union[float, str]
    source: Source = "default"
    evidence: Optional[str] = None   # LLM 抽取時引用的使用者原文


class Assumptions(BaseModel):
    """Step 3 的假設：每個欄位都帶有來源標記。"""
    category: str
    items: Dict[str, AssumptionItem] = Field(default_factory=dict)
    free_text: str = ""

    def get(self, field: str, fallback=None):
        item = self.items.get(field)
        return item.value if item is not None else fallback

    def source_of(self, field: str) -> Optional[str]:
        item = self.items.get(field)
        return item.source if item is not None else None


class ScenarioAdjust(BaseModel):
    """情境調整係數：基準情境全部為中性值。"""
    revenue_factor: float = 1.0     # 營收倍數
    cost_factor: float = 1.0        # 成本倍數（固定成本、人事成本、銷貨成本率）
    ramp_delay_months: int = 0      # 營收爬坡延後月數
    rate_add: float = 0.0           # 利率加碼

    def margin(self, gross_margin: float) -> float:
        """成本變動後的毛利率：銷貨成本率 × cost_factor。"""
        return 1.0 - (1.0 - gross_margin) * self.cost_factor


class BaseContext(BaseModel):
    """各計算模組共用的公司現況。"""
    annual_revenue: float
    net_margin: float
    monthly_fixed_cost: float
    cash: float
    existing_monthly_payment: float = 0.0
    years_operating: float = 5
    employees: int = 1


class InvestmentParams(BaseModel):
    ctx: BaseContext
    capex: float = Field(..., gt=0)
    delta_revenue: float = Field(..., ge=0)     # 預期年增量營收（滿載）
    gross_margin: float = Field(..., gt=0, lt=1)
    delta_fixed: float = Field(0, ge=0)         # 新增年度固定營運成本
    life_years: float = Field(5, gt=0, le=50)
    horizon_years: int = Field(5, ge=1, le=20)
    loan_amount: float = Field(0, ge=0)
    loan_rate: float = Field(0.035, ge=0, le=0.20)
    loan_years: float = Field(5, gt=0, le=30)
    discount_rate: float = 0.08
    tax_rate: float = 0.20
    adjust: ScenarioAdjust = Field(default_factory=ScenarioAdjust)


class HiringParams(BaseModel):
    ctx: BaseContext
    headcount: int = Field(..., ge=1, le=500)
    monthly_salary: float = Field(..., gt=0)
    revenue_per_person: float = Field(0, ge=0)  # 每人每月帶來的增量營收
    ramp_months: int = Field(3, ge=0, le=24)
    gross_margin: float = Field(..., gt=0, lt=1)
    adjust: ScenarioAdjust = Field(default_factory=ScenarioAdjust)


class FinancingParams(BaseModel):
    ctx: BaseContext
    amount: float = Field(..., gt=0)
    purpose: str = "週轉"                        # 週轉／購置資產／償還其他債務
    years: float = Field(1, gt=0, le=30)
    rate: float = Field(0.03, ge=0, le=0.20)
    delta_revenue: float = Field(0, ge=0)       # 這筆資金帶來的年增量營收（選填）
    gross_margin: float = Field(0.3, gt=0, lt=1)
    adjust: ScenarioAdjust = Field(default_factory=ScenarioAdjust)
