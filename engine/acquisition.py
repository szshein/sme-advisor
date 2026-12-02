"""設備取得方式比較：現金購買／貸款購買／租賃（Phase 2）。

依 SME_Advisor_Agent_Coding_Spec 工作表 6 acquisition_comparison 與設備取得方式比較文件：
- 三種方案採用相同的設備使用期間與折現率；月折現率 = (1 + 年折現率)^(1/12) − 1。
- MVP 使用「稅前折現總成本」（Present Value of Costs），暫不處理租賃稅務與會計差異。
- 貸款購買只計自備款與貸款本息，不重複計入設備總價。
- 租期短於使用期間時，依租期結束後的處理方式（續租／買斷）補上成本；選擇歸還則期間不一致，不做完整比較。
- 不只看成本：會讓現金低於安全水位的方案另外提示流動性風險。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.common import amortization_schedule

LEASE_END = ["續租到設備使用期滿", "期滿買斷", "歸還，不再需要"]
SUITS = {
    "cash": "現金充裕、想省下利息，且買完後仍保有足夠周轉金。",
    "loan": "想保留周轉金，設備效益期間長，每月現金流付得起月付額。",
    "lease": "不確定會用多久、技術汰換快，或想把現金留給營運。",
}


def monthly_discount_rate(annual: float) -> float:
    return (1 + annual) ** (1 / 12) - 1


def _pv(flows: Dict[int, float], rm: float) -> float:
    """flows：月份 → 現金支出（正數代表付錢，負數代表收回）。第 0 期不折現。"""
    return sum(v / (1 + rm) ** t for t, v in flows.items())


def _add(flows: Dict[int, float], t: int, v: float) -> None:
    if v:
        flows[t] = flows.get(t, 0.0) + v


def _min_cash(start_cash: float, flows: Dict[int, float], months: int, monthly_base_flow: float) -> Dict[str, Any]:
    balance = start_cash - flows.get(0, 0.0)
    low, low_month = balance, 0
    for t in range(1, months + 1):
        balance += monthly_base_flow - flows.get(t, 0.0)
        if balance < low:
            low, low_month = balance, t
    return {"min_cash": low, "min_month": low_month}


def acquisition_comparison(price: float, life_years: float, discount_rate: float, *,
                           fees: float = 0.0, maintenance_annual: float = 0.0, salvage: float = 0.0,
                           loan_amount: float = 0.0, loan_rate: float = 0.035, loan_years: float = 5,
                           lease: Optional[Dict[str, Any]] = None,
                           start_cash: float = 0.0, monthly_base_flow: float = 0.0, safety_level: float = 0.0,
                           options: Optional[List[str]] = None) -> Dict[str, Any]:
    """回傳各方案的初期支出、每月付款、折現總成本、最低現金水位與是否低於安全水位。

    lease：{"monthly": 每月租金, "months": 租期, "deposit": 押金, "refund": 退回押金（None＝全額退回）,
            "buyout": 買斷價, "maintenance_annual": 租期中自行負擔的年維護費, "end": LEASE_END 之一}
    monthly_base_flow：現有營運每月可用現金（營業現金流 − 既有借款月付），三方案相同，只用於檢查現金水位。
    """
    if price <= 0 or life_years <= 0:
        raise ValueError("設備價格與使用年限必須大於 0")
    options = options or ["cash", "loan"] + (["lease"] if lease else [])
    n = int(round(life_years * 12))
    rm = monthly_discount_rate(discount_rate)
    maint_m = maintenance_annual / 12
    results: List[Dict[str, Any]] = []

    def finish(key: str, label: str, flows: Dict[int, float], upfront: float, monthly: float, owner: str,
               notes: List[str], complete: bool = True) -> None:
        cash = _min_cash(start_cash, flows, n, monthly_base_flow)
        results.append({
            "key": key, "label": label, "upfront": upfront, "monthly_payment": monthly, "ownership": owner,
            "pv_cost": _pv(flows, rm) if complete else None, "complete": complete,
            "min_cash": cash["min_cash"], "min_month": cash["min_month"],
            "below_safety": cash["min_cash"] < safety_level, "notes": notes, "suits": SUITS[key],
        })

    if "cash" in options:
        flows: Dict[int, float] = {}
        _add(flows, 0, price + fees)
        for t in range(1, n + 1):
            _add(flows, t, maint_m)
        _add(flows, n, -salvage)
        finish("cash", "現金購買", flows, price + fees, 0.0, "有", [])

    if "loan" in options:
        loan = min(max(loan_amount, 0.0), price)
        flows = {}
        down = price - loan
        _add(flows, 0, down + fees)
        schedule = amortization_schedule(loan, loan_rate, loan_years) if loan > 0 else []
        for t, row in enumerate(schedule, start=1):
            _add(flows, t, row["payment"])
        for t in range(1, n + 1):
            _add(flows, t, maint_m)
        _add(flows, n, -salvage)
        notes = []
        if len(schedule) > n:
            notes.append("貸款期限比設備使用期間長，使用期滿後仍需繼續還款，已一併計入。")
        finish("loan", "貸款購買", flows, down + fees, schedule[0]["payment"] if schedule else 0.0, "有", notes)

    if "lease" in options and lease:
        term = int(lease["months"])
        deposit = float(lease.get("deposit") or 0.0)
        refund = deposit if lease.get("refund") is None else float(lease["refund"])
        rent = float(lease["monthly"])
        lease_maint_m = float(lease.get("maintenance_annual") or 0.0) / 12
        end = lease.get("end") or LEASE_END[0]
        flows = {}
        notes = []
        if lease.get("refund") is None and deposit > 0:
            notes.append("沒有填退回押金，假設租期結束全額退回。")
        _add(flows, 0, deposit + fees)
        complete, owner = True, "無"
        if term >= n:
            for t in range(1, term + 1):
                _add(flows, t, rent + lease_maint_m)
            _add(flows, term, -refund)
            if term > n:
                notes.append("租期比設備使用期間長，需付滿整個租期，已一併計入。")
        elif end == LEASE_END[0]:  # 續租到使用期滿
            for t in range(1, n + 1):
                _add(flows, t, rent + lease_maint_m)
            _add(flows, n, -refund)
            notes.append(f"租期 {term} 個月短於使用期間，假設以相同租金續租到第 {n} 個月。")
        elif end == LEASE_END[1]:  # 期滿買斷
            buyout = lease.get("buyout")
            if buyout is None:
                complete = False
                notes.append("選擇期滿買斷但沒有買斷價格，無法完整比較。")
            else:
                for t in range(1, term + 1):
                    _add(flows, t, rent + lease_maint_m)
                _add(flows, term, float(buyout) - refund)
                for t in range(term + 1, n + 1):
                    _add(flows, t, maint_m)
                _add(flows, n, -salvage)
                owner = "買斷後有"
        else:  # 歸還：使用期間不一致
            complete = False
            for t in range(1, term + 1):
                _add(flows, t, rent + lease_maint_m)
            _add(flows, term, -refund)
            notes.append(f"租期 {term} 個月結束即歸還，與設備使用期間 {n} 個月不一致，不做完整成本比較。")
        finish("lease", "租賃", flows, deposit + fees, rent, owner, notes, complete)

    comparable = [r for r in results if r["complete"]]
    best = min(comparable, key=lambda r: r["pv_cost"]) if comparable else None
    safe = [r for r in comparable if not r["below_safety"]]
    best_safe = min(safe, key=lambda r: r["pv_cost"]) if safe else None
    if best is None:
        advice = "資料不足，無法比較各方案的總成本。"
    elif not best["below_safety"]:
        advice = f"{best['label']}的折現總成本最低，而且現金都維持在安全水位以上。"
    elif best_safe is not None:
        advice = (f"{best['label']}的折現總成本最低，但會讓現金低於安全水位；"
                  f"若要保留周轉彈性，可考慮{best_safe['label']}。")
    else:
        advice = f"{best['label']}的折現總成本最低，但所有方案都會讓現金低於安全水位，建議先預留周轉額度。"
    return {
        "months": n, "discount_rate": discount_rate, "options": results,
        "lowest_cost": best["key"] if best else None,
        "recommend": (best["key"] if best and not best["below_safety"] else (best_safe or best or {}).get("key")),
        "advice": advice, "safety_level": safety_level,
    }
