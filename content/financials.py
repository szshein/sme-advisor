"""財報上傳：任何格式都交給 AI 試讀，比率由程式計算，使用者確認後才帶入 Step 1。

原則：
- PDF、照片直接交給 AI 讀；Excel／CSV 先由程式轉成文字表格再交給 AI，讀出的數字會回頭比對原表格。
- AI 只「讀」數字；單位換算、比率（毛利率、淨利率等）一律由這裡的程式計算。
- AI 無法使用時，Excel／CSV 改由 parse_table 依科目名稱解析（備援）。
- 金額單位一律換算成「元」；期間不足 12 個月時，損益科目會換算成全年。
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, List, Optional, Tuple

# 欄位 id → (顯示名稱, 完全相符的科目名稱, 包含即可的科目名稱, 是否為損益科目)
FIELDS: Dict[str, Tuple[str, List[str], List[str], bool]] = {
    "revenue": ("營業收入", ["營業收入", "營業收入淨額", "營業收入合計", "營收", "銷貨收入", "銷貨收入淨額", "收入合計"],
                ["營業收入", "銷貨收入"], True),
    "cogs": ("營業成本", ["營業成本", "營業成本合計", "銷貨成本"], ["營業成本", "銷貨成本"], True),
    "opex": ("營業費用", ["營業費用", "營業費用合計"], ["營業費用"], True),
    "net_income": ("本期淨利（稅後）", ["本期淨利", "本期淨利(淨損)", "本期淨利（淨損）", "稅後淨利", "本期損益", "淨利"],
                   ["本期淨利", "稅後淨利"], True),
    "interest": ("利息費用", ["利息費用", "財務成本"], ["利息費用"], True),
    "cash": ("現金及約當現金", ["現金及約當現金", "現金及約當現金合計", "現金"], ["現金及約當現金"], False),
    "short_debt": ("短期借款", ["短期借款"], ["短期借款"], False),
    "long_debt": ("長期借款", ["長期借款", "長期借款合計"], ["長期借款"], False),
    # 進階財務分析（L3）用的科目；只用完全相符，避免「累計折舊」「非流動資產」被誤判
    "operating_income": ("營業利益", ["營業利益", "營業利益(損失)", "營業利益（損失）", "營業淨利", "營業淨利(淨損)",
                                    "營業淨利（淨損）"], [], True),
    "depreciation": ("折舊費用", ["折舊費用", "折舊", "折舊及攤銷", "折舊與攤銷", "折舊及攤銷費用"], [], True),
    "receivables": ("應收帳款", ["應收帳款", "應收帳款淨額", "應收帳款－淨額", "應收票據及帳款"], [], False),
    "inventory": ("存貨", ["存貨", "存貨淨額", "存貨合計"], [], False),
    "payables": ("應付帳款", ["應付帳款", "應付票據及帳款"], [], False),
    "prepaid": ("預付款項", ["預付款項", "預付費用", "預付款項合計"], [], False),
    "current_assets": ("流動資產合計", ["流動資產合計", "流動資產總計", "流動資產"], [], False),
    "current_liabilities": ("流動負債合計", ["流動負債合計", "流動負債總計", "流動負債"], [], False),
    "total_assets": ("資產總計", ["資產總計", "資產總額", "資產合計"], [], False),
    "total_liabilities": ("負債總計", ["負債總計", "負債總額", "負債合計"], [], False),
    "total_equity": ("權益總計", ["權益總計", "權益總額", "權益合計", "股東權益合計", "股東權益總計"], [], False),
}

# 財報科目 → Excel field_id（進階財務分析與財務數據頁使用）
SPEC_MAP: Dict[str, str] = {
    "opex": "operating_expense", "operating_income": "operating_income", "depreciation": "depreciation",
    "interest": "interest_expense", "net_income": "net_income", "short_debt": "short_term_debt",
    "long_debt": "long_term_debt", "receivables": "accounts_receivable", "inventory": "inventory",
    "payables": "accounts_payable", "prepaid": "prepaid_expenses", "current_assets": "current_assets",
    "current_liabilities": "current_liabilities", "total_assets": "total_assets",
    "total_liabilities": "total_liabilities", "total_equity": "total_equity",
}
FIELD_LABELS = {k: v[0] for k, v in FIELDS.items()}

_UNIT = {"千元": 1_000, "仟元": 1_000, "萬元": 10_000, "百萬元": 1_000_000, "元": 1}
# 數字後面直接接的單位（例如「1,200萬」）
_SUFFIX = {**_UNIT, "億元": 100_000_000, "億": 100_000_000, "百萬": 1_000_000, "萬": 10_000, "千": 1_000, "仟": 1_000}


def _norm(text: str) -> str:
    return re.sub(r"[\s　:：]", "", str(text or ""))


def parse_amount(value: Any) -> Optional[float]:
    """把「12,000,000」「(1,234)」「1,200萬」「-5」等轉成數字；無法辨識回傳 None。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = _norm(value).replace(",", "").replace("$", "").replace("NT", "")
    if not s:
        return None
    neg = s.startswith("(") and s.endswith(")") or s.startswith("（") and s.endswith("）")
    s = s.strip("()（）")
    mult = 1.0
    for unit, m in sorted(_SUFFIX.items(), key=lambda x: -len(x[0])):
        if s.endswith(unit):
            mult, s = float(m), s[: -len(unit)]
            break
    try:
        v = float(s) * mult
    except ValueError:
        return None
    return -v if neg else v


def match_field(label: str) -> Optional[str]:
    """科目名稱 → 欄位 id。先找完全相符，再找包含（例如「營業收入淨額」），避免「營業淨利」被當成「淨利」。"""
    n = _norm(label)
    if not n:
        return None
    for fid, (_, exact, _, _) in FIELDS.items():
        if n in [_norm(e) for e in exact]:
            return fid
    for fid, (_, _, contains, _) in FIELDS.items():
        if any(_norm(c) in n for c in contains) and "營業外" not in n:
            return fid
    return None


def _rows_from_file(name: str, data: bytes) -> List[List[Any]]:
    if name.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        rows: List[List[Any]] = []
        for ws in wb.worksheets:
            rows.extend([list(r) for r in ws.iter_rows(values_only=True)])
        return rows
    for enc in ("utf-8-sig", "big5", "cp950"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("無法辨識檔案的文字編碼，請另存成 UTF-8 的 CSV 或 Excel。")
    return [r for r in csv.reader(io.StringIO(text))]


SPREADSHEET_EXT = (".xlsx", ".xlsm", ".csv", ".txt")
MAX_TABLE_CHARS = 30_000


def is_spreadsheet(name: str) -> bool:
    return name.lower().endswith(SPREADSHEET_EXT)


def table_text(name: str, data: bytes) -> str:
    """把 Excel／CSV 轉成「欄｜欄｜欄」的文字表格，給 AI 讀，也用來比對 AI 讀出的數字。"""
    lines = []
    for row in _rows_from_file(name, data):
        cells = [str(c).strip() for c in row if c is not None and str(c).strip() != ""]
        if cells:
            lines.append(" | ".join(cells))
    text = "\n".join(lines)
    if not text.strip():
        raise ValueError("檔案裡沒有任何內容")
    return text[:MAX_TABLE_CHARS]


def number_in_text(value: float, text: str) -> bool:
    """AI 讀出的數字是否真的出現在表格文字中（忽略千分位與括號）。"""
    digits = re.sub(r"[,，\s]", "", text)
    v = abs(value)
    candidates = {f"{v:.0f}", f"{v:g}", f"{v:.1f}", f"{v:.2f}"}
    return any(c and re.search(rf"(?<![\d.]){re.escape(c)}(?![\d])", digits) for c in candidates)


def parse_table(name: str, data: bytes) -> Dict[str, Any]:
    """解析「科目名稱｜金額」的表格。回傳 {"values": {欄位: 元}, "unit": 倍數, "months": 月數, "found": [...], "notes": [...]}。

    每一列取第一個文字格當科目名稱、該列最後一個數字當金額（常見格式是「本期｜上期」時，
    請把本期放在最後一欄，或只留一欄金額）。
    """
    rows = _rows_from_file(name, data)
    unit, months, notes = 1.0, 12, []
    values: Dict[str, float] = {}
    found: List[Dict[str, Any]] = []
    for row in rows:
        cells = [c for c in row if c is not None and str(c).strip() != ""]
        if not cells:
            continue
        joined = "".join(str(c) for c in cells)
        if "單位" in joined:
            for u, m in sorted(_UNIT.items(), key=lambda x: -len(x[0])):
                if u in joined:
                    unit = float(m)
                    break
            continue
        label = next((str(c) for c in cells if parse_amount(c) is None), None)
        nums = [parse_amount(c) for c in cells]
        nums = [x for x in nums if x is not None]
        if label and "期間" in label and nums:
            months = int(nums[-1]) if 1 <= nums[-1] <= 12 else 12
            continue
        fid = match_field(label) if label else None
        if fid and nums and fid not in values:
            values[fid] = nums[-1]
            found.append({"field": fid, "label": label, "raw": nums[-1]})
    values = {k: v * unit for k, v in values.items()}
    if unit != 1:
        notes.append(f"金額單位為「{[u for u, m in _UNIT.items() if m == unit][0]}」，已換算成元。")
    if not values:
        raise ValueError("找不到可辨識的會計科目。請使用範本，或確認表格有「項目」與「金額」兩欄。")
    return {"values": values, "unit": unit, "months": months, "found": found, "notes": notes}


def derive(values: Dict[str, float], months: int = 12) -> Dict[str, Any]:
    """由財報數字計算 Step 1 欄位與比率（程式計算，不經 AI）。回傳 {"fields", "ratios", "warnings"}。"""
    v = dict(values)
    for cost in ("cogs", "opex", "interest", "depreciation"):  # 有些報表把成本費用寫成負數，一律取絕對值
        if cost in v:
            v[cost] = abs(v[cost])
    warnings: List[str] = []
    scale = 12 / months if months and months != 12 else 1.0
    if scale != 1.0:
        for fid, (_, _, _, is_flow) in FIELDS.items():
            if is_flow and fid in v:
                v[fid] = v[fid] * scale
        warnings.append(f"財報期間為 {months} 個月，營收與費用已換算成全年（× {scale:.2f}）。")

    revenue = v.get("revenue")
    fields: Dict[str, Any] = {}
    ratios: Dict[str, Optional[float]] = {"gross_margin": None, "net_margin": None}
    if not revenue or revenue <= 0:
        warnings.append("缺少營業收入，無法計算毛利率與淨利率。")
    else:
        fields["revenue_exact"] = round(revenue)
        if v.get("cogs") is not None:
            gm = (revenue - v["cogs"]) / revenue
            if 0 < gm < 1:
                ratios["gross_margin"] = gm
            else:
                warnings.append(f"算出的毛利率 {gm:.1%} 不合理，請確認營業成本。")
        if v.get("net_income") is not None:
            nm = v["net_income"] / revenue
            if -1 < nm < 1:
                ratios["net_margin"] = nm
                if nm <= 0:
                    warnings.append("本期為虧損，現有營業現金流會是負的，還款能力會偏弱。")
            else:
                warnings.append(f"算出的淨利率 {nm:.1%} 不合理，請確認本期淨利。")
    if v.get("opex") is not None and v["opex"] > 0:
        fields["monthly_fixed_cost"] = round(v["opex"] / 12)
    if v.get("cash") is not None and v["cash"] >= 0:
        fields["cash"] = round(v["cash"])
    debt = (v.get("short_debt") or 0) + (v.get("long_debt") or 0)
    if "short_debt" in v or "long_debt" in v:
        fields["has_loan"] = debt > 0
        if debt > 0:
            fields["loan_principal"] = round(debt)
            warnings.append("財報看不出每月還款金額，請在下方「每月還款」自行填寫。")
    spec = {SPEC_MAP[k]: round(x) for k, x in v.items() if k in SPEC_MAP}
    return {"fields": fields, "ratios": ratios, "warnings": warnings, "annualized": v, "spec": spec}
