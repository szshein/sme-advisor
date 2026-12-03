"""資料欄位規格：Required／Optional／No Need 由 data/spec/SME_Advisor_Agent_Coding_Spec.xlsx 工作表 4 讀取，
這裡只補上「怎麼蒐集」的資訊：放在哪一頁、對應現有程式的哪個欄位、題目怎麼問、不知道時怎麼處理。

collect（蒐集方式）：
  entry     Step 1 開始頁既有功能（身分、熟悉度、授權）
  category  Step 2 諮詢項目
  company   Step 3 公司背景（L1）
  profile   Step 4 財務數據：沿用公司資料欄位（年營收、現金、借款……）
  question  Step 4 財務數據：沿用題庫（content/question_bank.py，計算引擎會用到）
  ask       Step 4 財務數據：新增題目（目前存在 Session State，計算引擎尚未使用者標為 Phase 2）
  l3        Step 5 建議報告後的「進階財務分析」才蒐集（上傳財報或手動輸入）
  preset    系統預設的情境參數，不詢問，於報告揭露
  derive    由其他欄位推算，不重複詢問

unsure（系統假設的規格中繼資料）：
  None        沒有可用的系統假設
  "missing"   缺值時不得代入 0
  其他文字    描述可揭露的參考假設

畫面政策：所有必填欄位都必須完成，不提供一般性的跳過選項。只有短期／長期資金利率可以由使用者
明確勾選「使用華南銀行融資試算參考利率」；這視為已選定輸入來源，並在畫面揭露免責聲明。
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

SPEC_FILE = Path(__file__).resolve().parent.parent / "data" / "spec" / "SME_Advisor_Agent_Coding_Spec.xlsx"
MATRIX_SHEET = "4 資料需求矩陣"
CATEGORY_COLUMNS = {"擴廠或新增產線": "expansion", "購買設備": "equipment", "增聘人員": "hiring",
                     "長短期融資": "financing", "貸款": "loan"}
REQUIRED, OPTIONAL, NO_NEED = "Required", "Optional", "No Need"

MANUFACTURING = {"金屬製品／機械零件製造", "電子零組件", "食品製造"}
FNB = {"餐飲"}
LOAN_MODES = ["已有預計借款金額", "想知道最多可以借多少"]
REPAYMENT = ["本息平均攤還", "有本金寬限期"]
MONTHS = [f"{m} 月" for m in range(1, 13)]


# ---------------------------------------------------------------------------
# 適用條件（required_if）：v 是目前已知的所有資料（題目答案、新增欄位、公司資料、諮詢項目、產業）
# ---------------------------------------------------------------------------
def _num(v: Dict[str, Any], key: str) -> Optional[float]:
    x = v.get(key)
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def has_new_loan(v: Dict[str, Any]) -> bool:
    if v.get("category") in ("擴廠或新增產線", "購買設備"):
        return (_num(v, "loan_amount") or 0) > 0
    return v.get("category") in ("長短期融資", "貸款")


CONDITIONS: Dict[str, Callable[[Dict[str, Any]], bool]] = {
    "new_loan": has_new_loan,
    "grace": lambda v: has_new_loan(v) and v.get("repayment_preference") == "有本金寬限期",
    "manufacturing": lambda v: v.get("industry") in MANUFACTURING,
    "fnb": lambda v: v.get("industry") in FNB,
    "lease": lambda v: "租賃" in (v.get("financing_option") or []),
    "lease_deposit": lambda v: "租賃" in (v.get("financing_option") or []) and (_num(v, "lease_deposit") or 0) > 0,
    "lease_short": lambda v: "租賃" in (v.get("financing_option") or []),
    "temporary_wc": lambda v: (_num(v, "temporary_wc") or 0) > 0,
    "loan_amount_mode": lambda v: v.get("category") != "貸款" or v.get("loan_mode") != LOAN_MODES[1],
}
CONDITION_TEXT = {
    "new_loan": "有新增借款時", "grace": "選擇本金寬限期時", "manufacturing": "製造業",
    "fnb": "餐飲業", "lease": "要比較租賃方案時", "lease_deposit": "租賃有押金時", "lease_short": "要比較租賃方案時",
    "temporary_wc": "有暫時性周轉需求時", "loan_amount_mode": "已有預計借款金額時",
}


def applies(meta: Dict[str, Any], v: Dict[str, Any]) -> bool:
    cond = meta.get("cond")
    return cond is None or CONDITIONS[cond](v)


# ---------------------------------------------------------------------------
# 欄位補充資訊（field_id 與 Excel 相同）
# ---------------------------------------------------------------------------
def _f(collect: Any, github: str = "", status: str = "Missing", note: str = "", **ui: Any) -> Dict[str, Any]:
    return {"collect": collect, "github": github, "status": status, "note": note, **ui}


INV = ("擴廠或新增產線", "購買設備")
FIN = ("長短期融資", "貸款")

FIELDS: Dict[str, Dict[str, Any]] = {
    # A 基本與入口
    "consult_item": _f("category", "session_state.category", "Existing"),
    "customer_type": _f("entry", "session_state.is_customer／authorized", "Conflict",
                        "Excel 分融資戶／存款戶／非客戶三類；現有程式只有「是否為客戶」與「是否登入授權」。建議 Phase 2 由授信資料判斷是否為融資戶。"),
    "finance_literacy": _f("entry", "session_state.literacy", "Existing"),
    "consent_flag": _f("entry", "企業網銀登入授權勾選", "Existing"),
    "industry": _f("company", "profile.industry", "Existing"),
    "entity_type": _f("company", "profile.company_type", "Conflict",
                      "Excel 選項為一人公司／獨資／有限／股份；現有選項混合規模與產業（如「製造工廠」）。稅率規則依組織型態而定，建議 Phase 2 改用 Excel 選項並同步更新示範資料。"),
    "employee_count": _f("company", "profile.employees", "Existing"),
    "years_operating": _f("company", "profile.years_operating", "Existing"),
    "revenue_band": _f("company", "profile.revenue_band", "Existing"),
    # B 損益
    "annual_revenue": _f("profile", "profile.revenue_exact（缺值時用 revenue_band 中位數）", "Existing",
                         "勾「不確定」時以年營收區間中位數估計，報告標示為估計。"),
    "gross_margin": _f("ask", "財報 gross_margin／產業參考值", "Existing",
                       "公司整體毛利率僅作參考；填寫後取代產業參考值，作為專案毛利率的建議值。",
                       q="公司整體的毛利率大約多少？", type="percent", unit="%", min=0.0, max=0.95,
                       help="毛利率 =（營收 − 進貨、材料等直接成本）÷ 營收。"),
    "operating_expense": _f("ask", "財報 opex（用於推估每月固定支出）", "Existing", unsure="missing",
                            q="一年的營業費用（房租、薪資、行銷、管理等）大約多少？", type="money", unit="元/年"),
    "operating_income": _f("l3", "財報 operating_income（新增）", "Missing", type="money", unit="元/年", q="年度營業利益"),
    "net_income": _f("l3", "財報 net_income", "Existing", type="money", unit="元/年", q="稅後淨利", allow_negative=True),
    "depreciation": _f("l3", "財報 depreciation（新增）", "Missing", type="money", unit="元/年", q="年度折舊費用"),
    "interest_expense": _f("l3", "財報 interest", "Existing", type="money", unit="元/年", q="年度利息費用"),
    "tax_rate": _f("preset", "DEFAULTS.tax_rate = 20%", "Conflict",
                   "Excel 要求依組織型態確認、未知時提供稅前情境；現有引擎固定使用 20%。Phase 1 不改公式，於報告揭露。"),
    "payroll_cost": _f("ask", "", "Missing", unsure="missing",
                       q="目前每月的人事成本（薪資＋勞健保）大約多少？", type="money", unit="元/月"),
    "rent": _f("ask", "", "Missing", q="每月租金大約多少？", type="money", unit="元/月", help="沒有租金可填 0。"),
    "fs_history_3y": _f("l3", "", "Missing", "多年度財報趨勢分析開發中；目前上傳財報只讀取單一年度。",
                        type="note", q="近三年財報（營收、營業利益、淨利）"),
    # C 資產負債與現金
    "cash_balance": _f("profile", "profile.cash", "Existing"),
    "total_debt": _f("profile", "profile.has_loan＋loan_principal", "Existing"),
    "short_term_debt": _f("l3", "財報 short_debt", "Existing", type="money", unit="元", q="短期借款"),
    "long_term_debt": _f("l3", "財報 long_debt", "Existing", type="money", unit="元", q="長期借款"),
    "monthly_debt_service": _f("profile", "profile.loan_monthly_payment", "Existing"),
    "debt_rate": _f("question", "題庫 loan_rate（擴廠／設備）、rate（融資／貸款）", "Conflict",
                    "Excel 列為 L3；但現有計算引擎在初步報告就需要新增借款利率，因此仍在財務數據頁詢問，不確定時使用揭露的示意利率。"),
    "existing_loan_detail": _f("l3", "profile.loan_rate（僅單筆利率）", "Missing", type="loans",
                               q="現有借款明細（金額、年利率、到期日）"),
    "accounts_receivable": _f("l3", "財報 receivables（新增）", "Missing", type="money", unit="元", q="應收帳款"),
    "receivable_days": _f("ask", "", "Missing", unsure="missing", q="客戶通常多久付款？", type="int", unit="天",
                          min=0, max=365, help="從出貨或開發票到收到錢的天數。"),
    "inventory": _f("l3", "財報 inventory（新增）", "Missing", type="money", unit="元", q="存貨",
                    req_override={"擴廠或新增產線": "manufacturing"}),
    "inventory_days": _f("ask", "", "Missing", unsure="missing", q="存貨平均放多久才賣出？", type="int", unit="天",
                         min=0, max=730),
    "accounts_payable": _f("l3", "財報 payables（新增）", "Missing", type="money", unit="元", q="應付帳款"),
    "payable_days": _f("ask", "", "Missing", unsure="missing", q="您通常多久付款給供應商？", type="int", unit="天",
                       min=0, max=365),
    "total_assets": _f("l3", "財報 total_assets（新增）", "Missing", type="money", unit="元", q="資產總計"),
    "total_equity": _f("l3", "財報 total_equity（新增）", "Missing", type="money", unit="元", q="權益總計（股東權益）",
                       allow_negative=True),
    "current_assets": _f("l3", "財報 current_assets（新增）", "Missing", type="money", unit="元", q="流動資產合計"),
    "current_liabilities": _f("l3", "財報 current_liabilities（新增）", "Missing", type="money", unit="元", q="流動負債合計"),
    "monthly_fixed_expense": _f("profile", "profile.monthly_fixed_cost", "Existing"),
    # D 專案共通
    "investment_amount": _f("question", "題庫 capex", "Existing"),
    "own_funds": _f({**{c: "derive" for c in INV}, "增聘人員": "ask", "長短期融資": "ask", "貸款": "ask"},
                    "擴廠／設備：capex − loan_amount", "Conflict",
                    "Excel 定義為「已扣除最低現金安全水位後」可投入的自有資金；擴廠／設備由投資金額減借款推算，未另扣安全水位。",
                    unsure="missing", q="這次願意拿出多少自有資金？", type="money", unit="元",
                    help="不含要保留的安全周轉金。"),
    "incremental_revenue": _f("question", "題庫 delta_revenue（擴廠／設備／融資／貸款）、revenue_per_person（增聘）", "Conflict",
                              "增聘的題目是「每位新人每月營收」，Excel 為「年度新增營收」；由人數 × 每人月營收 × 12 換算。"),
    "incremental_cost": _f("derive", "引擎內部計算（delta_fixed、人事成本）", "Existing"),
    "horizon_years": _f("preset", "DEFAULTS.horizon_years（設備 5 年、擴廠 7 年）", "Conflict",
                        "Excel 預設為資產經濟使用年限；現有引擎固定 5／7 年。Phase 1 不改公式，於報告揭露。"),
    "ramp_up_months": _f({**{c: "preset" for c in INV}, "增聘人員": "question"},
                         "增聘：題庫 ramp_months（預設 3 個月）；擴廠／設備：DEFAULTS.ramp_first_year = 60%", "Conflict",
                         "Excel 預設 6 個月；現有增聘預設 3 個月，擴廠／設備以第 1 年達成 60% 表示。Phase 1 不改公式。"),
    "discount_rate": _f("preset", "DEFAULTS.discount_rate = 8%", "Existing"),
    "salvage_value": _f("ask", "", "Missing", "現有 NPV 引擎假設無殘值；設備取得方式比較會使用此欄位。",
                        q="使用期滿後，設備大約還值多少錢？", type="money", unit="元", help="不確定可留空，系統以 0 計算並標示。"),
    # E 融資／貸款專用
    "funding_purpose": _f({**{c: "derive" for c in ("擴廠或新增產線", "購買設備", "增聘人員")}, **{c: "question" for c in FIN}},
                          "題庫 purpose（週轉／購置資產／償還其他債務）", "Conflict",
                          "Excel 選項為設備／擴廠／營運周轉／人事／其他；現有選項影響預設還款年限，Phase 1 保留現有選項。"),
    "funding_amount": _f({**{c: "question" for c in INV}, "長短期融資": "derive", "貸款": "question"},
                         "題庫 loan_amount（擴廠／設備）、amount（貸款）；長短期融資＝三種用途加總", "Existing",
                         "長短期融資依 Excel 由長期資本支出＋常態周轉＋暫時周轉加總，不重複詢問。"),
    "funding_use_months": _f("ask", "", "Missing", unsure="missing", q="這筆錢預計會用多久？", type="int", unit="個月",
                             min=1, max=360),
    "working_capital_share": _f("derive", "", "Missing", "由長短期融資的三種用途金額推算。"),
    "seasonality": _f("ask", "", "Missing", q="營收比較高的旺季是哪幾個月？", type="multiselect", options=MONTHS,
                      help="沒有明顯旺季可留空。"),
    "term_preference": _f("question", "題庫 loan_years／years", "Conflict", "Excel 單位為月；現有題目以年為單位。"),
    "repayment_preference": _f("ask", "", "Missing", "現有引擎只支援本息平均攤還；寬限期試算開發中。",
                               unsure="以本息平均攤還計算", q="希望怎麼還款？", type="select", options=REPAYMENT,
                               cond="new_loan"),
    "collateral_type": _f("ask", "", "Missing", unsure="missing", q="可以提供哪一種擔保品？", type="select",
                          options=["不動產", "設備", "應收帳款", "無"]),
    "collateral_value": _f("ask", "", "Missing", q="擔保品大約值多少錢？", type="money", unit="元",
                           help="自行估計即可，僅供參考。"),
    "credit_guarantee_interest": _f("ask", "", "Missing", q="是否考慮申請信用保證（信保）？", type="select",
                                    options=["是", "否", "想先了解"]),
    # F 擴廠專用
    "current_capacity": _f("ask", "", "Missing", unsure="missing", q="目前一年最多能生產多少？", type="int",
                           unit="單位/年", min=0, max=10**10),
    "utilization_rate": _f("ask", "", "Missing", unsure="missing", q="目前產能大約用了幾成？", type="percent", unit="%",
                           min=0.0, max=1.0),
    "added_capacity": _f("ask", "", "Missing", unsure="missing", q="擴廠後一年可以多生產多少？", type="int",
                         unit="單位/年", min=0, max=10**10),
    "expected_orders": _f("ask", "", "Missing", q="預計（或已簽約）每年會多出多少訂單量？", type="int", unit="單位/年",
                          min=0, max=10**10),
    "material_cost_ratio": _f("ask", "", "Missing", q="原料成本約占營收幾成？", type="percent", unit="%", min=0.0, max=1.0),
    "construction_months": _f("ask", "", "Missing", q="從開始建置到可以生產，大約要幾個月？", type="int", unit="個月",
                              min=0, max=120),
    # G 設備專用
    "equipment_price": _f("derive", "題庫 capex", "Existing", "設備價格為投資金額的組成；沒有其他初始支出時兩者相同，不重複詢問。"),
    "useful_life": _f("question", "題庫 life_years", "Existing"),
    "expected_new_jobs": _f("ask", "", "Missing", q="有了設備後，每年預計可以多接多少案子或產出？", type="int",
                            unit="件/年", min=0, max=10**9),
    "maintenance_cost": _f("ask", "題庫 delta_fixed 已包含維修費", "Conflict",
                           "維護費只計一次：NPV 仍使用 delta_fixed；設備取得方式比較使用此欄位，沒填時以設備價格 5% 估計並標示。",
                           q="設備每年的維護保養費大約多少？", type="money", unit="元/年"),
    "financing_option": _f("ask", "", "Missing", "沒有選擇時，預設比較現金購買與貸款購買。",
                           q="想比較哪幾種取得方式？", type="multiselect", options=["現金購買", "貸款購買", "租賃"],
                           help="選擇「租賃」才會詢問租金、租期等資料。"),
    # H 增聘專用
    "new_hires": _f("question", "題庫 headcount", "Existing"),
    "salary_per_hire": _f("question", "題庫 monthly_salary", "Existing"),
    "employment_type": _f("ask", "", "Missing", "現有引擎以月薪計算，不區分全職與兼職；Phase 1 只記錄此欄位。",
                          unsure="以全職計算", q="新人是全職還是兼職？", type="select", options=["全職", "兼職"]),
    "employer_overhead": _f("preset", "DEFAULTS.labor_overhead = 1.2 倍", "Conflict",
                            "Excel 要求依現行法規與投保級距計算並標明出處；現有引擎以 1.2 倍概估，於報告揭露。"),
    "daily_customers_now": _f("ask", "", "Missing", unsure="missing", q="目前每天平均有多少位客人？", type="int",
                              unit="人/日", min=0, max=10**6, cond="fnb"),
    "expected_extra_customers": _f("ask", "", "Missing", q="增聘後，預計每天可以多服務幾位客人？", type="int",
                                   unit="人/日", min=0, max=10**6, cond="fnb"),
    "avg_ticket": _f("ask", "", "Missing", unsure="missing", q="平均每位客人消費多少？", type="money", unit="元",
                     cond="fnb"),
    "operating_days": _f("ask", "", "Missing", unsure="以每月 26 天計算", q="每月營業幾天？", type="int", unit="天",
                         min=1, max=31, cond="fnb"),
    # I 財務與模型補充
    "unit_selling_price": _f("ask", "", "Missing", unsure="missing", q="產品或服務平均一個賣多少錢？", type="money", unit="元/單位"),
    "unit_variable_cost": _f("ask", "", "Missing", unsure="missing", q="每多做一個，材料、外包等成本大約多少？",
                             type="money", unit="元/單位"),
    "incremental_contribution_margin": _f("question", "題庫 gross_margin（新增營收的毛利率）", "Conflict",
                                          "現有題目以「新增營收的毛利率」近似增量邊際貢獻率；Excel 提醒兩者不直接等同歷史毛利率。"),
    "incremental_fixed_cost": _f({**{c: "question" for c in INV}, "增聘人員": "derive"},
                                 "題庫 delta_fixed（擴廠／設備）；增聘＝人數 × 月薪 × 雇主負擔", "Existing"),
    "annual_cost_savings": _f("ask", "", "Missing", unsure="missing", q="這次投資每年可以省下多少成本？", type="money",
                              unit="元/年", help="例如省下的人工、外包、耗材；沒有節省請填 0。"),
    "incremental_nwc_schedule": _f("ask", "", "Conflict", "Excel 為逐年營運資金序列；Phase 1 簡化為一個金額。",
                                   unsure="missing", q="這次投資需要多準備多少周轉金（存貨、應收帳款）？",
                                   type="money", unit="元", help="沒有影響請填 0。"),
    "replacement_capex_schedule": _f("ask", "", "Conflict", "Excel 為逐年序列；Phase 1 簡化為一個金額。",
                                     q="評估期間內，還需要再投入多少汰換或升級費用？", type="money", unit="元"),
    "equipment_utilization": _f("ask", "", "Missing", q="設備預計的使用率大約幾成？", type="percent", unit="%",
                                min=0.0, max=1.0),
    "monthly_lease_payment": _f("ask", "", "Missing", unsure="missing", q="租賃每月租金多少？", type="money",
                                unit="元/月", cond="lease"),
    "lease_term_months": _f("ask", "", "Missing", unsure="missing", q="租期多長？", type="int", unit="個月",
                            min=1, max=240, cond="lease"),
    "lease_deposit": _f("ask", "", "Missing", unsure="missing", q="租賃押金多少？", type="money", unit="元",
                        cond="lease", help="沒有押金請填 0。"),
    "lease_buyout_price": _f("ask", "", "Missing", q="租期結束時買斷的價格？", type="money", unit="元", cond="lease"),
    "lease_deposit_refund": _f("ask", "", "Missing", q="租期結束可以退回多少押金？", type="money", unit="元",
                               cond="lease_deposit", help="沒填時假設押金全額退回，並在比較表標示。"),
    "lease_maintenance_cost": _f("ask", "", "Missing", unsure="missing", q="租賃期間，您每年要自己負擔多少維護費？",
                                 type="money", unit="元/年", cond="lease", help="由租賃公司負責請填 0。"),
    "capex": _f("ask", "題庫 amount 的組成", "Missing", unsure=None, q="這筆錢中，用來買設備、裝修等長期資產的金額？",
                type="money", unit="元", help="沒有請填 0。"),
    "permanent_wc": _f("ask", "題庫 amount 的組成", "Missing", unsure=None, q="平常營運需要長期多墊的周轉金？",
                       type="money", unit="元", help="例如生意變大後，固定要多備的存貨或應收帳款；沒有請填 0。"),
    "temporary_wc": _f("ask", "題庫 amount 的組成", "Missing", unsure=None, q="旺季、臨時大訂單等短期需要的周轉金？",
                       type="money", unit="元", help="沒有請填 0。"),
    "recovery_months": _f("ask", "", "Missing", unsure="missing", q="短期周轉金大約幾個月可以收回？", type="int",
                          unit="個月", min=1, max=60, cond="temporary_wc"),
    "unused_credit": _f("ask", "", "Missing", q="目前還有多少可以動用的短期額度？", type="money", unit="元",
                        help="只算用途和期限都適合這次需求的額度。"),
    "short_term_rate": _f("ask", "DEFAULTS.rate_short", "Conflict", "未有預期時使用華南銀行融資試算參考利率；填寫後改用您的利率。",
                          unsure="使用華南銀行融資試算參考利率 3.0%", q="您預期短期資金利率是多少？", type="percent", unit="%",
                          min=0.0, max=0.20, help="若目前沒有想法，可勾選使用 3.0% 試算參考利率。實際利率仍以最後簽訂之合約為準。"),
    "long_term_rate": _f("ask", "DEFAULTS.rate_long", "Conflict", "未有預期時使用華南銀行融資試算參考利率；填寫後改用您的利率。",
                         unsure="使用華南銀行融資試算參考利率 3.5%", q="您預期長期資金利率是多少？", type="percent", unit="%",
                         min=0.0, max=0.20, help="若目前沒有想法，可勾選使用 3.5% 試算參考利率。實際利率仍以最後簽訂之合約為準。"),
    "short_term_months": _f("ask", "長短期比較固定 12 個月", "Conflict", "現有引擎短期方案固定 12 個月，Phase 1 只記錄此欄位。",
                            unsure="以 12 個月計算", q="短期借款希望幾個月內還清？", type="int", unit="個月", min=1, max=12),
    "long_term_months": _f("ask", "長短期比較的長期年限", "Conflict", "填寫後換算成年，作為長期方案的年限。",
                           unsure="以 5 年計算", q="長期借款希望分幾個月還？", type="int", unit="個月", min=13, max=360),
    "monthly_revenue_weights": _f("derive", "", "Missing", "由旺季月份推估每月營收分布（開發中）。"),
    "monthly_operating_cashflow": _f("derive", "引擎 existing_operating_cash_flow（年營收 × 淨利率）", "Conflict",
                                     "Excel 為逐月實際現金流；Phase 1 以年營收 × 淨利率 ÷ 12 估算並揭露。補上營業利益與折舊後改用「營業利益＋折舊」近似。"),
    "total_liabilities": _f("l3", "財報 total_liabilities（新增）", "Missing", type="money", unit="元", q="負債總計"),
    "target_dscr": _f("preset", "DEFAULTS.dscr_green = 1.25", "Existing",
                      "由系統設定可調整的示意情境，不代表銀行正式授信標準。"),
    "grace_months": _f("ask", "", "Missing", unsure="missing", q="希望有幾個月的本金寬限期？", type="int", unit="個月",
                       min=1, max=60, cond="grace"),
    "minimum_cash_buffer": _f("ask", "引擎 safety_level = 3 個月固定支出", "Conflict",
                              "現有引擎以 3 個月固定支出作為安全水位；填寫後用於借款負擔能力評估。",
                              unsure="以 3 個月固定支出計算", q="公司帳上至少要留多少現金才安心？", type="money", unit="元"),
    "prepaid_expenses": _f("l3", "財報 prepaid（新增）", "Missing", type="money", unit="元", q="預付款項及其他非速動資產"),
    "annual_purchases": _f("ask", "", "Missing", q="一年大約有多少進貨是先拿貨、之後才付款？", type="money", unit="元/年"),
    "annual_credit_sales": _f("ask", "", "Missing", q="一年大約有多少營收是先出貨、之後才收款？", type="money", unit="元/年"),
    "existing_debt_service_schedule": _f("derive", "profile.loan_monthly_payment（每月固定）", "Existing",
                                         "每月本息固定時由每月還款額推算；有到期一次還本須另提供還款表（開發中）。"),
    "incremental_sales_volume": _f("ask", "", "Missing", q="預計每年可以多賣多少量？", type="int", unit="單位/年",
                                   min=0, max=10**10),
    "current_monthly_orders": _f("ask", "", "Missing", q="目前每月大約有多少筆訂單或案子？", type="int", unit="筆/月",
                                 min=0, max=10**8),
    "orders_per_customer": _f("ask", "", "Missing", q="每位客戶每月平均下單幾次？", type="float", unit="次/月",
                              min=0.0, max=1000.0),
    "max_monthly_orders": _f("ask", "", "Missing", q="每月最多還能多接多少筆訂單？", type="int", unit="筆/月",
                             min=0, max=10**8),
    # ChatGPT 文件建議新增（Excel 尚未列出）
    "lease_end_strategy": _f("ask", "", "Missing（文件建議新增）", "Excel 尚未列出，依設備取得方式比較文件新增。",
                             unsure="missing", q="租期結束後打算怎麼處理？", type="select",
                             options=["續租到設備使用期滿", "期滿買斷", "歸還，不再需要"], cond="lease",
                             extra_req={"購買設備": REQUIRED}),
    "acquisition_fees": _f("ask", "", "Missing（文件建議新增）", "Excel 尚未列出，依設備取得方式比較文件新增。",
                           q="除了設備本身，還有多少一次性費用（運費、安裝、手續費）？", type="money", unit="元",
                           extra_req={"購買設備": OPTIONAL}),
}

# 現有程式有、Excel 未列出的欄位（不刪除，記錄用途）
EXTRA_FIELDS: List[Dict[str, str]] = [
    {"github": "profile.name", "label": "公司名稱", "step": "公司背景", "use": "報告標題、理專名單"},
    {"github": "profile.tax_id", "label": "統一編號", "step": "開始（商工登記查詢）", "use": "帶入商工登記資料、理專名單"},
    {"github": "profile.address／representative／registry_kind", "label": "地址、負責人、登記組織型態", "step": "開始（商工登記查詢）",
     "use": "理專名單"},
    {"github": "profile.loan_rate", "label": "現有借款年利率", "step": "財務數據（選填）", "use": "理專參考；L3 借款明細的一部分"},
    {"github": "free_text", "label": "補充說明", "step": "財務數據", "use": "AI 抽取假設（需引用原文）"},
    {"github": "industry_ref.net_margin／revenue_growth_ref", "label": "產業淨利率、成長率", "step": "系統預設",
     "use": "估算現有營業現金流、成長假設檢查"},
    {"github": "balance_12m", "label": "過去 12 個月存款餘額", "step": "銀行授權帶入", "use": "報告存款走勢圖"},
]


# ---------------------------------------------------------------------------
# 讀取 Excel 工作表 4
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def matrix() -> Dict[str, Dict[str, Any]]:
    """field_id → Excel 欄位資料（含各諮詢項目的 Required／Optional／No Need）。"""
    from openpyxl import load_workbook
    wb = load_workbook(SPEC_FILE, read_only=True, data_only=True)
    ws = wb[MATRIX_SHEET]
    rows = list(ws.iter_rows(values_only=True))
    head = [str(h).strip() if h is not None else "" for h in rows[0]]
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows[1:]:
        rec = {h: (str(v).strip() if v is not None else "") for h, v in zip(head, r)}
        if rec.get("field_id"):
            out[rec["field_id"]] = rec
    wb.close()
    return out


def label(fid: str) -> str:
    rec = matrix().get(fid)
    return rec["field_label"] if rec else FIELDS.get(fid, {}).get("q", fid)


def granularity(fid: str) -> str:
    rec = matrix().get(fid)
    return rec["granularity"] if rec else "L2"


def requirement(fid: str, category: str) -> str:
    """Excel 對這個諮詢項目的需求狀態；Excel 沒有的欄位用 FIELDS 的 extra_req。"""
    rec = matrix().get(fid)
    if rec is not None:
        value = rec.get(CATEGORY_COLUMNS[category], NO_NEED) or NO_NEED
        return value if value in (REQUIRED, OPTIONAL, NO_NEED) else NO_NEED
    return FIELDS.get(fid, {}).get("extra_req", {}).get(category, NO_NEED)


def collect_of(fid: str, category: str) -> str:
    c = FIELDS[fid]["collect"]
    return c.get(category, "ask") if isinstance(c, dict) else c


def all_field_ids() -> List[str]:
    ids = list(matrix())
    return ids + [f for f in FIELDS if f not in ids]


def step_fields(category: str, collect: str, v: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """某一頁要蒐集的欄位（依 Excel 順序）。v 有給時會套用適用條件；不適用、No Need 的欄位不回傳。
    回傳 {"id", "requirement", **FIELDS[id]}。"""
    out = []
    for fid in all_field_ids():
        meta = FIELDS.get(fid)
        if meta is None or collect_of(fid, category) != collect:
            continue
        req = requirement(fid, category)
        if req == NO_NEED:
            continue
        override = meta.get("req_override", {}).get(category)
        if override is not None and v is not None and not CONDITIONS[override](v):
            req = OPTIONAL  # 條件式必填：條件不成立時降為選填（例如擴廠的存貨只有製造業必填）
        if v is not None and not applies(meta, v):
            continue
        out.append({"id": fid, "requirement": req, "label": label(fid), **meta})
    return out


def question_requirement(spec_id: str, category: str) -> str:
    """題庫題目（content/question_bank.py 的 spec）對應的 Excel 需求狀態。"""
    return requirement(spec_id, category)


def display_step(fid: str, category: str) -> str:
    return {"entry": "1 開始", "category": "2 諮詢項目", "company": "3 公司背景", "profile": "4 財務數據",
            "question": "4 財務數據", "ask": "4 財務數據", "l3": "5 建議報告（進階分析）",
            "preset": "系統預設（報告揭露）", "derive": "系統推算"}[collect_of(fid, category)]


def data_source(fid: str, category: str) -> str:
    c = collect_of(fid, category)
    if c in ("preset",):
        return "系統預設"
    if c == "derive":
        return "系統推算"
    rec = matrix().get(fid, {})
    bank = rec.get("bank_customer_action", "")
    parts = ["使用者輸入"]
    if bank in ("系統帶入", "帶入後確認"):
        parts.append("銀行授權資料")
    if c == "l3" or "表" in rec.get("financial_statement_source", ""):
        parts.append("財報")
    return "、".join(parts)
