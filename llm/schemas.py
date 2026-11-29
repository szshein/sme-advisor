"""LLM 結構化輸出的 pydantic schema（第 6 節）。

注意：這些 schema 會直接交給 Gemini 的 response_schema，因此不使用 Dict 與數值範圍限制，
範圍與合法性一律在程式端驗證。
"""
from __future__ import annotations

from typing import List, Literal

from pydantic import BaseModel


class ClassifyOut(BaseModel):          # 6.1 需求分類
    category: Literal["擴廠或新增產線", "購買設備", "增聘人員", "長短期融資", "貸款"]
    confidence: float
    reason: str


class QuestionPick(BaseModel):
    id: str
    rephrased_text: str


class QuestionsOut(BaseModel):         # 6.2 追問選題
    questions: List[QuestionPick]


class ExtractedItem(BaseModel):
    field: str
    value: float
    unit: str
    evidence_quote: str


class ExtractOut(BaseModel):           # 6.3 假設抽取
    extracted: List[ExtractedItem]


class AIWarning(BaseModel):
    severity: Literal["high", "medium", "low"]
    title: str
    explanation: str


class SanityOut(BaseModel):            # 6.4 合理性檢查
    warnings: List[AIWarning]


class MetricExplanation(BaseModel):
    metric_id: str
    plain_text: str


class ScenarioNotes(BaseModel):
    optimistic: str
    base: str
    pessimistic: str


class Strategy(BaseModel):
    title: str
    detail: str


class ProductReason(BaseModel):
    product_id: str
    reason: str


class ReportOut(BaseModel):            # 6.5 白話報告
    headline: str
    overall_light: Literal["green", "yellow", "red"]
    metric_explanations: List[MetricExplanation]
    scenario_notes: ScenarioNotes
    strategies: List[Strategy]
    product_reasons: List[ProductReason]


class FinancialItem(BaseModel):
    field: str
    value: float
    source_text: str


class FinancialsOut(BaseModel):        # 財報 PDF 讀取（只讀數字，不計算）
    unit: str
    period_months: int
    items: List[FinancialItem]


class LeadSummaryOut(BaseModel):       # 6.6 理專客戶摘要（第 3 輪使用）
    summary: str
    key_needs: List[str]
    suggested_products: List[str]
    opening_line: str
    priority: Literal["high", "medium", "low"]
