"""統一編號查詢：經濟部商工行政資料開放平臺（公開資料，免申請、免金鑰）。

查詢流程：
  1. 檢查統編格式與檢查碼。
  2. 「統編查是否為公司、分公司及商業」判斷是公司還是行號（商業登記）。
  3. 公司：公司登記基本資料（名稱、狀態、設立日期、資本額、地址）＋營業項目。
     行號：商業登記基本資料-應用三（名稱、狀態、地址、營業項目、申登機關）
           → 再用申登機關代碼查應用一（設立日期、資本額、組織型態）。
查不到或連線失敗時拋出 RegistryError，畫面應讓使用者改為手動填寫。
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

BASE = "https://data.gcis.nat.gov.tw/od/data/api/"
API_TYPE = "673F0FC0-B3A7-429F-9041-E9866836B66D"          # 統編查是否為公司、分公司及商業
API_COMPANY = "5F64D864-61CB-4D0D-8AD9-492047CC1EA6"       # 公司登記基本資料-應用一
API_COMPANY_ITEMS = "236EE382-4942-41A9-BD03-CA0709025E7C"  # 公司登記基本資料-應用三（含營業項目）
API_BUSINESS_ITEMS = "426D5542-5F05-43EB-83F9-F1300F14E1F1"  # 商業登記基本資料-應用三（含營業項目、申登機關）
API_BUSINESS = "7E6AFA72-AD6A-46D3-8681-ED77951D912D"       # 商業登記基本資料-應用一（設立日期、資本額、組織型態）
TIMEOUT = 8

# 營業項目代碼前綴 → 本系統的產業別（依序比對，先比對到的優先）
INDUSTRY_BY_CODE: List[Tuple[str, str]] = [
    ("F118", "資訊軟體服務"), ("F218", "資訊軟體服務"), ("I301", "資訊軟體服務"), ("I3", "資訊軟體服務"),
    ("CA", "金屬製品／機械零件製造"), ("CB", "金屬製品／機械零件製造"), ("CD", "金屬製品／機械零件製造"),
    ("CQ", "金屬製品／機械零件製造"),
    ("CC", "電子零組件"),
    ("C1", "食品製造"), ("C2", "食品製造"),
    ("F5", "餐飲"),
    ("F2", "零售"),
    ("F1", "批發貿易"), ("F4", "批發貿易"),
    ("I401", "設計與行銷服務"), ("I5", "設計與行銷服務"), ("JZ", "設計與行銷服務"),
]
GENERIC_ITEM = "ZZ99999"  # 除許可業務外，得經營法令非禁止或限制之業務


class RegistryError(Exception):
    """查不到、格式錯誤或連線失敗。訊息可直接顯示給使用者。"""


def valid_tax_id(tax_id: str) -> bool:
    """統一編號檢查碼（財政部規則，含 112 年起「可被 5 整除」的新制，相容舊制可被 10 整除）。"""
    if len(tax_id) != 8 or not tax_id.isdigit():
        return False
    weights = [1, 2, 1, 2, 1, 2, 4, 1]
    total = 0
    for d, w in zip(tax_id, weights):
        p = int(d) * w
        total += p // 10 + p % 10
    if total % 5 == 0:
        return True
    return tax_id[6] == "7" and (total + 1) % 5 == 0


def roc_to_date(text: Optional[str]) -> Optional[date]:
    """民國日期「0760221」或「760221」→ 西元日期。"""
    if not text:
        return None
    s = str(text).strip()
    if len(s) < 6 or not s.isdigit():
        return None
    try:
        return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))
    except ValueError:
        return None


def years_since(d: Optional[date], today: Optional[date] = None) -> Optional[int]:
    if d is None:
        return None
    today = today or date.today()
    return max(0, today.year - d.year - ((today.month, today.day) < (d.month, d.day)))


def guess_industry(items: List[Tuple[str, str]]) -> Tuple[Optional[str], Optional[str]]:
    """依登記的營業項目順序，找第一個對得到的產業。回傳（產業別, 依據的營業項目說明）。"""
    for code, desc in items:
        if not code or code == GENERIC_ITEM:
            continue
        for prefix, industry in INDUSTRY_BY_CODE:
            if code.startswith(prefix):
                return industry, f"{code} {desc}"
    return None, None


def _get(api: str, flt: str) -> Any:
    query = urllib.parse.urlencode({"$format": "json", "$filter": flt, "$skip": 0, "$top": 50})
    req = urllib.request.Request(BASE + api + "?" + query, headers={"User-Agent": "sme-advisor-demo"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read().decode("utf-8").strip()
    except Exception as exc:
        raise RegistryError(f"經濟部商工登記查詢暫時無法連線（{type(exc).__name__}），請稍後再試或直接手動填寫") from exc
    if not body:
        return []
    try:
        return json.loads(body)
    except ValueError as exc:
        raise RegistryError("經濟部商工登記回傳的資料格式無法辨識，請直接手動填寫") from exc


def registry_type(tax_id: str) -> Optional[str]:
    """回傳「公司」「分公司」「商業」或 None（查無此統編）。"""
    for row in _get(API_TYPE, f"NO eq {tax_id}") or []:
        if row.get("exist") == "Y":
            return row.get("TYPE")
    return None


def _lookup_company(tax_id: str) -> Dict[str, Any]:
    base = (_get(API_COMPANY, f"Business_Accounting_NO eq {tax_id}") or [{}])[0]
    items_row = (_get(API_COMPANY_ITEMS, f"Business_Accounting_NO eq {tax_id}") or [{}])[0]
    items = [(i.get("Business_Item", ""), i.get("Business_Item_Desc", "")) for i in items_row.get("Cmp_Business", []) or []]
    name = base.get("Company_Name") or items_row.get("Company_Name")
    if not name:
        raise RegistryError("查無此統編的公司登記資料")
    setup = roc_to_date(base.get("Company_Setup_Date") or items_row.get("Company_Setup_Date"))
    return {
        "kind": "公司", "name": name, "status": base.get("Company_Status_Desc") or items_row.get("Company_Status_Desc"),
        "setup_date": setup, "capital": base.get("Capital_Stock_Amount") or base.get("Paid_In_Capital_Amount"),
        "address": base.get("Company_Location"), "representative": base.get("Responsible_Name"),
        "organization": "股份有限公司" if "股份有限公司" in name else ("有限公司" if "有限公司" in name else "公司"),
        "items": items,
    }


def _lookup_business(tax_id: str) -> Dict[str, Any]:
    rows = _get(API_BUSINESS_ITEMS, f"President_No eq {tax_id}") or []
    if not rows:
        raise RegistryError("查無此統編的商業登記資料")
    row = rows[0]
    raw_items = row.get("Cmp_Business") or row.get("Business_Item_List") or []
    if isinstance(raw_items, list) and raw_items and isinstance(raw_items[0], dict):
        items = [(i.get("Business_Item", ""), i.get("Business_Item_Desc", "")) for i in raw_items]
    else:  # 有些資料把營業項目攤平成多列
        items = [(r.get("Business_Item", ""), r.get("Business_Item_Desc", "")) for r in rows if r.get("Business_Item")]
    detail: Dict[str, Any] = {}
    agency = row.get("Agency")
    if agency:
        try:
            detail = (_get(API_BUSINESS, f"President_No eq {tax_id} and Agency eq {agency}") or [{}])[0]
        except RegistryError:
            detail = {}  # 補充資料查不到不影響主要結果
    return {
        "kind": "商業", "name": row.get("Business_Name") or detail.get("Business_Name"),
        "status": row.get("Business_Current_Status_Desc") or detail.get("Business_Current_Status_Desc"),
        "setup_date": roc_to_date(detail.get("Business_Setup_Approve_Date")),
        "capital": detail.get("Business_Register_Funds"), "address": row.get("Business_Address") or detail.get("Business_Address"),
        "representative": detail.get("Responsible_Name"),
        "organization": detail.get("Business_Organization_Type_Desc") or "商號",
        "items": items,
    }


def lookup(tax_id: str) -> Dict[str, Any]:
    """查詢統編，回傳整理好的公司資料（含產業推測與營運年數）。"""
    tax_id = (tax_id or "").strip()
    if not valid_tax_id(tax_id):
        raise RegistryError("統一編號格式不正確，請確認是 8 位數字")
    kind = registry_type(tax_id)
    if kind is None:
        raise RegistryError("經濟部商工登記查無此統一編號")
    info = _lookup_business(tax_id) if kind == "商業" else _lookup_company(tax_id)
    industry, basis = guess_industry(info["items"])
    info.update({
        "tax_id": tax_id,
        "years_operating": years_since(info["setup_date"]),
        "industry_guess": industry,
        "industry_basis": basis,
        "is_manufacturer": bool(industry) and any(code.startswith("C") for code, _ in info["items"][:3]),
        "active": (info.get("status") or "") in ("核准設立", "核准登記", "營業中", ""),
    })
    return info
