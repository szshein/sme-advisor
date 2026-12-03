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

from engine.common import amortization_schedule, ramp_factor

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


# ===========================================================================
# Phase 3：四種取得方案（現金／貸款／租賃／暫緩）的完整決策比較
# ===========================================================================
# 三種口徑分開計算，不混用：
#   A. 取得成本現值 pv_cost：只算取得與持有資產的支出（含維護、扣除期末殘值與押金退還），貸款方案用自備款＋本息。
#   B. 專案淨現值 project_npv：增量營運現金流 − 資產取得成本（不含融資）。現金與貸款購買的專案 NPV 相同；
#      租賃的資產成本以租金與押金計算。暫緩為 0。
#   C. 企業資金淨現值 equity_npv：企業實際的現金進出（自備款、貸款本息、租金、增量營運現金流、期末殘值、
#      評估期結束時尚未償還的貸款餘額）。
# 稅前模型：未取得可靠稅務資料，不計折舊節稅與租金抵稅。房地產不假設增值。
ASSET_EQUIPMENT, ASSET_PREMISES = "equipment", "premises"
DECISION_LABELS = {"cash": "現金購買", "loan": "貸款購買", "lease": "租賃", "defer": "暫緩投資"}
DECISION_SUITS = {
    "cash": "現金充裕、買完後仍保有安全水位，且資產會用滿評估期間。",
    "loan": "想保留周轉金、資產效益期間長，且每月現金流付得起月付額。",
    "lease": "不確定會用多久、技術汰換快，或想把現金留給營運。",
    "defer": "投資效益不足或任何取得方式都會讓現金過緊時，先保留現金、改善營運條件。",
}
DECISION_RISKS = {
    "cash": "一次付出大筆現金，遇到營收不如預期時周轉彈性較小。",
    "loan": "每月固定還款；營收延遲時仍須還款，利率上升會增加成本。",
    "lease": "長期累積租金可能高於購買；租期結束後需續租、買斷或歸還。",
    "defer": "放棄本次投資可能帶來的增量營收（機會成本）。",
}


def _outstanding(schedule: List[Dict[str, float]], t: int) -> float:
    """第 t 期付款後的剩餘本金。"""
    paid = sum(r["principal"] for r in schedule[:t])
    total = sum(r["principal"] for r in schedule)
    return max(total - paid, 0.0)


def premises_residual(land: float, building: float, months: int, building_life_years: float = 40.0) -> float:
    """廠房／營業場所的期末價值（未提供估值時的保守假設）：土地以取得價計（不假設增值），
    建物依耐用年限直線遞減（預設 40 年，不套用設備 5 年零殘值）。"""
    return land + building * max(0.0, 1 - months / (building_life_years * 12))


def acquisition_decision(*, asset_type: str = ASSET_EQUIPMENT, price: float, months: int, discount_rate: float,
                         fees: float = 0.0, maintenance_annual: float = 0.0, salvage: float = 0.0,
                         loan_amount: float = 0.0, loan_rate: float = 0.035, loan_years: float = 5.0,
                         lease: Optional[Dict[str, Any]] = None,
                         monthly_revenue: float = 0.0, gross_margin: float = 1.0, monthly_extra_cost: float = 0.0,
                         ramp_first_year: float = 1.0, delay_months: int = 0, start_cash: float = 0.0, monthly_base_flow: float = 0.0,
                         safety_level: float = 0.0, land_price: Optional[float] = None,
                         building_price: Optional[float] = None) -> Dict[str, Any]:
    """四種取得方案在同一評估期間（months）、同一折現率下比較。

    增量營運現金流_t = 月增量營收 × 爬坡_t × 毛利率 − 月增量營運成本（三種投資方案相同；暫緩為 0）。
    爬坡沿用 engine.common.ramp_factor：延後 delay_months 個月後，前 12 個月達成 ramp_first_year，之後 100%。
    lease：{"monthly", "months", "deposit", "refund", "escalation"（每年租金調整率）, "buyout", "end",
            "maintenance_annual"}。租期短於評估期間時：續租（含調整率）／期滿買斷（之後計維護與殘值）／歸還（不完整比較）。
    廠房（asset_type="premises"）：price = 土地 + 建物；salvage 未提供時用 premises_residual()。
    """
    if price <= 0 or months <= 0:
        raise ValueError("資產價格與評估期間必須大於 0")
    rm = monthly_discount_rate(discount_rate)
    maint_m = maintenance_annual / 12
    notes_all: List[str] = []
    if asset_type == ASSET_PREMISES and land_price is not None and building_price is not None and salvage is None:
        salvage = premises_residual(land_price, building_price, months)
        notes_all.append("期末價值：土地以取得價計、建物依 40 年直線遞減估算，不假設房地產增值。")
    salvage = float(salvage or 0.0)

    rev = [0.0] + [monthly_revenue * ramp_factor(t, delay_months, ramp_first_year) for t in range(1, months + 1)]
    op = [0.0] + [rev[t] * gross_margin - monthly_extra_cost for t in range(1, months + 1)]
    pv_op = sum(op[t] / (1 + rm) ** t for t in range(1, months + 1))

    def pv(flows: Dict[int, float]) -> float:
        return sum(v / (1 + rm) ** t for t, v in flows.items())

    def cash_path(out_flows: Dict[int, float], invest: bool) -> Dict[str, Any]:
        bal = start_cash - out_flows.get(0, 0.0)
        pts = [bal]
        for t in range(1, months + 1):
            bal += monthly_base_flow + (op[t] if invest else 0.0) - out_flows.get(t, 0.0)
            pts.append(bal)
        low = min(pts)
        short_months = [t for t, v in enumerate(pts) if v < safety_level]
        return {"min_cash": low, "min_month": pts.index(low), "shortfall_months": short_months, "path": pts}

    def payback(out_flows: Dict[int, float]) -> Optional[int]:
        cum = -out_flows.get(0, 0.0)
        for t in range(1, months + 1):
            cum += op[t] - out_flows.get(t, 0.0)
            if cum >= 0:
                return t
        return None

    results: List[Dict[str, Any]] = []

    def finish(key: str, flows: Dict[int, float], upfront: float, monthly: float, owner: str, notes: List[str],
               complete: bool = True, asset_flows: Optional[Dict[int, float]] = None, residual_debt: float = 0.0) -> None:
        asset_flows = asset_flows if asset_flows is not None else flows
        invest = key != "defer"
        cash = cash_path(flows, invest)
        pv_cost = pv(flows) if complete else None                   # A（貸款方案含本息）
        project_cost = pv(asset_flows) if complete else None        # B 用的資產成本（不含融資）
        project_npv = (pv_op - project_cost) if (complete and invest) else (0.0 if not invest else None)
        equity_npv = (pv_op - pv_cost) if (complete and invest) else (0.0 if not invest else None)
        cost_total = sum(flows.values()) if complete else None
        net_cum = (sum(op[1:]) - cost_total) if (complete and invest) else (0.0 if not invest else None)
        be = None
        if complete and invest and pv_op != 0 and monthly_revenue > 0:
            # 專案 NPV 對營收是線性的：NPV(R) = PV(營收部分) × R/R0 − PV(成本)；求 NPV = 0 的月營收
            pv_rev_part = sum(rev[t] * gross_margin / (1 + rm) ** t for t in range(1, months + 1))
            pv_fixed = sum(monthly_extra_cost / (1 + rm) ** t for t in range(1, months + 1))
            unit = pv_rev_part / monthly_revenue
            be = (project_cost + pv_fixed) / unit if unit > 0 else None
        results.append({
            "key": key, "label": DECISION_LABELS[key], "complete": complete, "upfront": upfront,
            "monthly_payment": monthly, "avg_monthly_out": (cost_total - upfront) / months if complete else None,
            "cumulative_cost": cost_total, "pv_cost": pv_cost, "project_npv": project_npv, "equity_npv": equity_npv,
            "incremental_revenue": sum(rev[1:]) if invest else 0.0,
            "incremental_cost": (sum(rev[1:]) * (1 - gross_margin) + monthly_extra_cost * months) if invest else 0.0,
            "net_cash_cumulative": net_cum, "payback_month": payback(flows) if (complete and invest) else None,
            "breakeven_monthly_revenue": be, "min_cash": cash["min_cash"], "min_month": cash["min_month"],
            "shortfall_months": cash["shortfall_months"], "below_safety": bool(cash["shortfall_months"]),
            "ownership": owner, "residual_debt": residual_debt, "notes": notes,
            "suits": DECISION_SUITS[key], "risk": DECISION_RISKS[key], "cash_path": cash["path"],
        })

    # 現金購買
    f: Dict[int, float] = {}
    _add(f, 0, price + fees)
    for t in range(1, months + 1):
        _add(f, t, maint_m)
    _add(f, months, -salvage)
    asset_cash_flows = dict(f)
    finish("cash", f, price + fees, 0.0, "有", [])

    # 貸款購買：自備款＋本息，不再重複計入資產總價；評估期結束仍未還清的本金列為剩餘義務
    loan = min(max(loan_amount, 0.0), price)
    f = {}
    _add(f, 0, price - loan + fees)
    sched = amortization_schedule(loan, loan_rate, loan_years) if loan > 0 else []
    for t in range(1, months + 1):
        if t <= len(sched):
            _add(f, t, sched[t - 1]["payment"])
        _add(f, t, maint_m)
    remain = _outstanding(sched, months) if sched else 0.0
    _add(f, months, remain - salvage)
    notes = []
    if len(sched) > months:
        notes.append(f"貸款期限長於評估期間，第 {months} 個月仍有本金約 {remain:,.0f} 元未還，已列為剩餘義務。")
    finish("loan", f, price - loan + fees, sched[0]["payment"] if sched else 0.0, "有", notes,
           asset_flows=asset_cash_flows, residual_debt=remain)

    # 租賃
    if lease and lease.get("monthly") and lease.get("months"):
        term = int(lease["months"])
        deposit = float(lease.get("deposit") or 0.0)
        refund = deposit if lease.get("refund") is None else float(lease["refund"])
        esc = float(lease.get("escalation") or 0.0)
        lm = float(lease.get("maintenance_annual") or 0.0) / 12
        end = lease.get("end") or LEASE_END[0]
        f, notes, complete, owner = {}, [], True, "無"
        _add(f, 0, deposit + fees)

        def rent(t: int) -> float:
            return float(lease["monthly"]) * (1 + esc) ** ((t - 1) // 12)

        if term >= months:
            for t in range(1, months + 1):
                _add(f, t, rent(t) + lm)
            # 租期長於評估期間：剩餘租金是評估期結束後仍須支付的義務
            remaining_rent = sum(rent(t) for t in range(months + 1, term + 1))
            _add(f, months, remaining_rent - refund)
            if term > months:
                notes.append(f"租期 {term} 個月長於評估期間，剩餘租金 {remaining_rent:,.0f} 元列為剩餘義務。")
        elif end == LEASE_END[0]:
            for t in range(1, months + 1):
                _add(f, t, rent(t) + lm)
            _add(f, months, -refund)
            notes.append(f"租期 {term} 個月短於評估期間，假設續租到第 {months} 個月" + ("（每年租金調整）。" if esc else "。"))
        elif end == LEASE_END[1] and lease.get("buyout") is not None:
            for t in range(1, term + 1):
                _add(f, t, rent(t) + lm)
            _add(f, term, float(lease["buyout"]) - refund)
            for t in range(term + 1, months + 1):
                _add(f, t, maint_m)
            _add(f, months, -salvage)
            owner = "買斷後有"
        else:
            complete = False
            notes.append("租期結束即歸還或沒有買斷價格，與評估期間不一致，無法完整比較。")
        if refund < deposit:
            notes.append(f"押金只退回 {refund:,.0f} 元。")
        finish("lease", f, deposit + fees, rent(1), owner, notes, complete)
    else:
        results.append({"key": "lease", "label": "租賃", "complete": False, "missing_inputs": True,
                        "notes": ["補充每月租金與租期後可比較。"], "suits": DECISION_SUITS["lease"],
                        "risk": DECISION_RISKS["lease"], "ownership": "無"})

    # 暫緩投資
    finish("defer", {}, 0.0, 0.0, "—", ["不取得資產、不產生本次投資的增量營收；保留現金的流動性。"])

    invest_opts = [r for r in results if r["key"] != "defer" and r.get("complete")]
    defer = next(r for r in results if r["key"] == "defer")
    best_cost = min(invest_opts, key=lambda r: r["pv_cost"]) if invest_opts else None
    best_liq = max(invest_opts, key=lambda r: r["min_cash"]) if invest_opts else None
    good = [r for r in invest_opts if not r["below_safety"] and (r["project_npv"] or 0) > 0]
    pick = min(good, key=lambda r: r["pv_cost"]) if good else None
    if invest_opts:
        defer["opportunity_cost"] = max(r["project_npv"] for r in invest_opts)
    for r in invest_opts:
        r["cost_vs_best"] = r["pv_cost"] - best_cost["pv_cost"]
    if pick is None:
        rec, why = "defer", ("所有投資方案不是淨現值為負，就是會讓現金低於安全水位，建議暫緩投資、先改善營運條件或降低投資規模。"
                             if invest_opts else "資料不足，暫時無法比較。")
    else:
        rec = pick["key"]
        why = f"{pick['label']}在現金不低於安全水位、且淨現值為正的方案中，取得成本最低。"
        if best_cost and best_cost["key"] != pick["key"]:
            why += f"{best_cost['label']}雖然折現成本最低，但會讓現金低於安全水位，因此不列為建議。"
        elif best_liq and best_liq["key"] != pick["key"]:
            why += f"若更重視保留現金，{best_liq['label']}的最低現金較高（取捨：成本多 {best_liq['pv_cost'] - pick['pv_cost']:,.0f} 元）。"
    return {"asset_type": asset_type, "months": months, "discount_rate": discount_rate, "options": results,
            "best_cost": best_cost["key"] if best_cost else None, "best_liquidity": best_liq["key"] if best_liq else None,
            "recommend": rec, "reason": why, "safety_level": safety_level, "notes": notes_all,
            "pv_operating": pv_op, "pre_tax": True}


def lease_vs_buy(*, price: float, salvage: float, life_months: int, discount_rate: float, monthly_rent: float,
                 maintenance_annual: float = 0.0, lease_maintenance_annual: float = 0.0, fees: float = 0.0,
                 deposit: float = 0.0, max_months: Optional[int] = None) -> Dict[str, Any]:
    """租購成本交叉點：資產價值在使用年限內由買價直線遞減到殘值（之後維持殘值）。
    回傳：購買至少要用幾個月才比租賃便宜、最高可接受月租金（使用滿 life_months 時與購買成本相同）。"""
    rm = monthly_discount_rate(discount_rate)
    max_months = max_months or life_months * 2

    def value_at(m: int) -> float:
        return price - (price - salvage) * min(m, life_months) / life_months

    def buy_cost(m: int) -> float:
        return (price + fees + sum(maintenance_annual / 12 / (1 + rm) ** t for t in range(1, m + 1))
                - value_at(m) / (1 + rm) ** m)

    def lease_cost(m: int, rent: float = monthly_rent) -> float:
        return deposit + sum((rent + lease_maintenance_annual / 12) / (1 + rm) ** t for t in range(1, m + 1)) \
            - deposit / (1 + rm) ** m

    cross = next((m for m in range(1, max_months + 1) if buy_cost(m) <= lease_cost(m)), None)
    annuity = sum(1 / (1 + rm) ** t for t in range(1, life_months + 1))
    fixed_lease = deposit - deposit / (1 + rm) ** life_months + lease_maintenance_annual / 12 * annuity
    max_rent = (buy_cost(life_months) - fixed_lease) / annuity
    curve = [{"month": m, "buy": buy_cost(m), "lease": lease_cost(m)} for m in range(1, max_months + 1)]
    return {"crossover_month": cross, "max_monthly_rent": max(max_rent, 0.0), "curve": curve}
