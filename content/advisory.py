"""Phase 3 決策深化的組裝層：把既有分析結果（result）與使用者補充的資料（extra、l3）對應到新引擎。

純函式、不依賴 Streamlit，方便測試。欄位名稱沿用 content/field_spec.py（Excel）與既有 session state：
  ss.extra  財務數據頁的新增欄位（field_spec collect="ask"），例如 own_funds、recovery_months、short_term_rate
  ss.l3     進階財務資料（collect="l3"），例如 operating_income、accounts_receivable、fs_history_3y
  result    engine.builder.analyze() 的結果：company、params、industry

情境判斷只依產業、諮詢項目、資金用途與公司規模，不依示範公司名稱。
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Dict, List, Optional

from content.field_spec import MANUFACTURING
from engine import benchmark, disclosure
from engine import financing_mix as fm
from engine.acquisition import ASSET_EQUIPMENT, ASSET_PREMISES, acquisition_decision, lease_vs_buy
from engine.common import DEFAULTS, existing_operating_cash_flow
from engine.scenarios import SCENARIOS

MFG_FINANCE = "manufacturing_finance"
ONE_PERSON_ACQ = "one_person_acquisition"
INV = ("擴廠或新增產線", "購買設備")
FIN = ("長短期融資", "貸款")


def _num(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def is_one_person(company: Dict[str, Any]) -> bool:
    return company.get("company_type") == "一人公司" or int(company.get("employees") or 0) <= 1


def scenario_of(result: Dict[str, Any]) -> Optional[str]:
    """回傳適用的深化模組；不適用時回傳 None（維持原有報告）。"""
    c, p, cat = result["company"], result["params"], result["category"]
    if cat in INV and is_one_person(c):
        return ONE_PERSON_ACQ
    if c.get("industry") in MANUFACTURING:
        if cat in FIN:
            return MFG_FINANCE
        if cat in INV and (_num(p.get("loan_amount")) or 0) > 0:
            return MFG_FINANCE
    return None


def values(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any]) -> Dict[str, Any]:
    """所有已知資料（公司、題目、新增欄位、進階資料）合併成一份，給漸進式揭露判斷完整度。"""
    c = result["company"]
    v: Dict[str, Any] = {k: val for k, val in {**extra, **l3}.items() if val is not None}
    v.setdefault("cash_balance", c.get("cash"))
    v.setdefault("monthly_debt_service", (c.get("loan_monthly_payment") or 0) if c.get("has_loan") else 0)
    if result["category"] in INV:
        p = result["params"]
        v.setdefault("capex", p.get("capex"))
        v.setdefault("permanent_wc", _num(extra.get("incremental_nwc_schedule")) or 0)
        v.setdefault("temporary_wc", 0)
        if _num(p.get("capex")) is not None and _num(p.get("loan_amount")) is not None:
            v.setdefault("own_funds", p["capex"] - p["loan_amount"])
    if result["category"] == "貸款":
        p = result["params"]
        use = {"購置資產": "capex", "週轉": "temporary_wc", "償還其他債務": "permanent_wc"}.get(p.get("purpose"), "capex")
        for k in ("capex", "permanent_wc", "temporary_wc"):
            v.setdefault(k, p["amount"] if k == use else 0)
    return v


# ---------------------------------------------------------------------------
# Module A：製造業融資
# ---------------------------------------------------------------------------
def operating_cash_flow(result: Dict[str, Any], v: Dict[str, Any]) -> Dict[str, Any]:
    """既有營業現金流：有營業利益與折舊時用「營業利益＋折舊」（known），否則以營收 × 產業淨利率估計（estimated）。"""
    oi, dep = _num(v.get("operating_income")), _num(v.get("depreciation"))
    if oi is not None and dep is not None:
        return {"value": oi + dep, "source": "known", "text": "營業利益＋折舊（您提供）"}
    c, ind = result["company"], result["industry"]
    return {"value": existing_operating_cash_flow(c["annual_revenue"], ind["net_margin"]), "source": "estimated",
            "text": "年營收 × 產業淨利率（估計）"}


def mix_inputs(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any],
               overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """組合 financing_mix.build_inputs 的參數；overrides 來自結果頁的互動試算（不寫回原始資料）。"""
    o = overrides or {}
    c, p, cat = result["company"], result["params"], result["category"]
    v = values(result, extra, l3)
    ocf = operating_cash_flow(result, v)
    sources = {"existing_ocf": ocf["source"]}
    if cat in INV:
        delta_revenue, gm, delta_fixed = p["delta_revenue"], p["gross_margin"], p.get("delta_fixed", 0.0)
        long_rate = _num(extra.get("long_term_rate")) or p.get("loan_rate")
        long_years = p.get("loan_years")
        life = p.get("life_years")
    else:
        delta_revenue, gm = p.get("delta_revenue", 0.0), p.get("gross_margin", 0.3)
        delta_fixed = _num(extra.get("incremental_fixed_cost"))
        if delta_fixed is None:
            delta_fixed = 0.0
            sources["delta_fixed"] = "assumed"
        long_rate = _num(extra.get("long_term_rate"))
        if long_rate is None and cat == "貸款" and (p.get("years") or 0) > 1:
            long_rate = p.get("rate")
        months = _num(extra.get("long_term_months"))
        long_years = months / 12 if months else (p.get("years") if (p.get("years") or 0) >= 2 else None)
        life = None
    inp = fm.build_inputs(
        capex=o.get("capex", v.get("capex") or 0.0), permanent_wc=v.get("permanent_wc") or 0.0,
        temporary_wc=o.get("temporary_wc", v.get("temporary_wc") or 0.0),
        cash=c["cash"], monthly_fixed_cost=c["monthly_fixed_cost"], existing_ocf=ocf["value"],
        existing_monthly_payment=(c.get("loan_monthly_payment") or 0) if c.get("has_loan") else 0.0,
        delta_revenue=o.get("delta_revenue", delta_revenue), gross_margin=o.get("gross_margin", gm),
        delta_fixed=o.get("delta_fixed", delta_fixed),
        short_rate=o.get("short_rate", _num(extra.get("short_term_rate"))),
        long_rate=o.get("long_rate", long_rate), long_years=o.get("long_years", long_years),
        short_months=o.get("short_months", _num(extra.get("short_term_months"))),
        recovery_months=_num(v.get("recovery_months")), own_funds=o.get("own_funds", _num(v.get("own_funds"))),
        minimum_cash_buffer=_num(extra.get("minimum_cash_buffer")), asset_life_years=life,
        repayment_preference=extra.get("repayment_preference"), unused_credit=_num(extra.get("unused_credit")),
        sources=sources)
    inp["ocf_text"] = ocf["text"]
    return inp


def financing_advice(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any],
                     overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    inp = mix_inputs(result, extra, l3, overrides)
    out = fm.advise(inp)
    out["ocf_text"] = inp["ocf_text"]
    return out


def custom_plan(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any], *, own: float, short_share: float,
                overrides: Optional[Dict[str, Any]] = None, delay_months: int = 0) -> Dict[str, Any]:
    """互動試算：使用者指定自有資金與短期比例；短期最多支應暫時周轉金（期限匹配）。"""
    inp = mix_inputs(result, extra, l3, overrides)
    own = min(max(own, 0.0), inp["need"])
    borrow = inp["need"] - own
    short = min(borrow * short_share, inp["temporary_wc"], borrow)
    adj = SCENARIOS["base"].model_copy(update={"ramp_delay_months": delay_months})
    rep = fm.REPAY_BULLET if inp["recovery_months"] else fm.REPAY_AMORTIZE
    plan = fm.evaluate_plan(inp, own=own, short=short, long=borrow - short, short_repayment=rep, adjust=adj)
    plan["pessimistic"] = {k: fm.pessimistic(inp, plan)[k] for k in ("dscr", "min_cash", "below_safety", "feasible")}
    plan["reverse"] = fm.reverse(inp, plan) if plan["short"] + plan["long"] > 0 else None
    plan["shortfall"] = max(inp["safety"] - plan["min_cash"], 0.0)
    return {"inputs": inp, "plan": plan}


def disclosure_cards(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any],
                     advice: Dict[str, Any], declined: Optional[set] = None) -> List[Dict[str, Any]]:
    """七項進階分析：完整度、缺少欄位、資料完整時的計算結果。"""
    c = result["company"]
    v = values(result, extra, l3)
    gm = _num(extra.get("gross_margin")) or result["industry"].get("gross_margin")
    inp = advice["inputs"]
    rec = advice.get("recommended")
    new_ds = rec["year1_new_debt_service_for_dscr"] if rec else 0.0
    incr1 = rec["year1_incremental_ebitda"] if rec else 0.0
    compute = {
        "mix": lambda: {"status": advice["status"], "recommended": rec},
        "wc_gap": lambda: disclosure.wc_gap(v, c["cash"], inp["safety"]),
        "ccc": lambda: disclosure.ccc(v, c["annual_revenue"], gm),
        "debt": lambda: disclosure.debt(v, new_ds, incr1),
        "health": lambda: disclosure.health(v),
        "expansion": lambda: disclosure.expansion(v),
        "trend": lambda: trend_analysis(result, extra, l3, advice),
    }
    return disclosure.evaluate_all(v, declined, compute)


def trend_analysis(result: Dict[str, Any], extra: Dict[str, Any], l3: Dict[str, Any],
                   advice: Dict[str, Any]) -> Dict[str, Any]:
    """多年度趨勢與同業比較；只在產業有合成樣本時提供，否則鎖定。"""
    c = result["company"]
    if not benchmark.applies(c.get("industry")):
        return {"available": False, "text": "目前沒有此產業的可比較樣本，暫停同業比較。"}
    v = values(result, extra, l3)
    hist = {y: float(x) for y, x in (v.get("fs_history_3y") or {}).items() if isinstance(x, (int, float))}
    if any(y not in hist or not math.isfinite(hist[y]) or hist[y] <= 0 for y in ("2023", "2024")):
        return {"available": False, "text": "同業比較需要大於 0 的 2023、2024 年營收，請補充或修正後再試。"}
    hist["2025"] = float(c["annual_revenue"])
    cap_rev = None
    if disclosure.status("expansion", v)["complete"]:
        cap_rev = disclosure.expansion(v)["incremental_revenue"]
    try:
        proj = benchmark.revenue_projection(hist, result["params"].get("delta_revenue") or 0.0, capacity_revenue=cap_rev)
        peers = benchmark.peer_revenue_index()
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return {"available": False, "text": "同業示意資料目前無法載入，其他分析不受影響，請稍後再試。"}
    rec = advice.get("recommended")
    gm = _num(extra.get("gross_margin")) or result["industry"].get("gross_margin")
    current = disclosure.company_metrics(v, c["annual_revenue"], gm,
                                         advice["plans"][-1]["dscr"] if advice.get("plans") else None)
    after = dict(current)
    if rec:
        after["dscr"] = rec["dscr"]
        ta, tl = _num(v.get("total_assets")), _num(v.get("total_liabilities"))
        if ta and tl is not None:
            new_debt = rec["short"] + rec["long"]
            after["debt_ratio"] = (tl + new_debt) / (ta + rec["need"] - rec["own"] + 0.0)
        ca, cl = _num(v.get("current_assets")), _num(v.get("current_liabilities"))
        if ca and cl:
            after["current_ratio"] = (ca - rec["own"]) / (cl + rec["short"])
    worse = []
    for m in ("dscr", "current_ratio"):
        if current.get(m) is not None and after.get(m) is not None and after[m] < current[m]:
            worse.append(benchmark.METRICS[m][0])
    if current.get("debt_ratio") is not None and after.get("debt_ratio") is not None and after["debt_ratio"] > current["debt_ratio"]:
        worse.append(benchmark.METRICS["debt_ratio"][0])
    return {"available": True, "projection": proj, "peers": peers,
            "position_now": benchmark.position(current), "position_after": benchmark.position(after),
            "worse": worse, "disclaimer": benchmark.DISCLAIMER}


# ---------------------------------------------------------------------------
# Module B：一人公司取得資產
# ---------------------------------------------------------------------------
def acquisition_inputs(result: Dict[str, Any], extra: Dict[str, Any],
                       overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """組合 acquisition_decision 的參數；未提供的資料以系統假設代入並記錄（不當成 0）。"""
    o = overrides or {}
    c, p = result["company"], result["params"]
    assumed: List[str] = []
    price = o.get("price", p["capex"])
    life_years = o.get("life_years", p.get("life_years") or DEFAULTS["life_equipment"])
    maint = o.get("maintenance_annual", _num(extra.get("maintenance_cost")))
    if maint is None:
        maint = price * 0.05
        assumed.append("沒有填年維護費，以資產價格 5% 估計")
    salvage = o.get("salvage", _num(extra.get("salvage_value")))
    if salvage is None:
        salvage = 0.0
        assumed.append("沒有填期末殘值，以 0 計算")
    lease = None
    rent = o.get("monthly_rent", _num(extra.get("monthly_lease_payment")))
    term = o.get("lease_months", _num(extra.get("lease_term_months")))
    if rent and term:
        lease = {"monthly": rent, "months": int(term), "deposit": o.get("deposit", _num(extra.get("lease_deposit")) or 0.0),
                 "refund": _num(extra.get("lease_deposit_refund")), "buyout": _num(extra.get("lease_buyout_price")),
                 "end": extra.get("lease_end_strategy"), "escalation": o.get("escalation", 0.0),
                 "maintenance_annual": _num(extra.get("lease_maintenance_cost")) or 0.0}
        if extra.get("lease_deposit_refund") is None:
            assumed.append("押金假設租期結束全額退回")
    ocf = existing_operating_cash_flow(c["annual_revenue"], result["industry"]["net_margin"])
    existing = (c.get("loan_monthly_payment") or 0) if c.get("has_loan") else 0.0
    safety = _num(extra.get("minimum_cash_buffer")) or c["monthly_fixed_cost"] * DEFAULTS["safety_months"]
    kw = dict(asset_type=o.get("asset_type", ASSET_EQUIPMENT), price=price, months=int(round(life_years * 12)),
              discount_rate=DEFAULTS["discount_rate"], fees=_num(extra.get("acquisition_fees")) or 0.0,
              maintenance_annual=maint, salvage=salvage,
              loan_amount=o.get("loan_amount", p.get("loan_amount") or price * 0.8),
              loan_rate=o.get("loan_rate", p.get("loan_rate") or DEFAULTS["rate_long"]),
              loan_years=o.get("loan_years", p.get("loan_years") or life_years),
              lease=lease, monthly_revenue=o.get("delta_revenue", p["delta_revenue"]) / 12,
              gross_margin=p["gross_margin"], monthly_extra_cost=o.get("delta_fixed", p.get("delta_fixed", 0.0)) / 12,
              ramp_first_year=o.get("ramp_first_year", DEFAULTS["ramp_first_year"]),
              delay_months=o.get("delay_months", 0), start_cash=c["cash"], monthly_base_flow=ocf / 12 - existing,
              safety_level=safety)
    if (p.get("loan_amount") or 0) <= 0 and "loan_amount" not in o:
        assumed.append("您沒有規劃借款；貸款購買以資產價格 8 成試算")
    return {"kwargs": kw, "assumed": assumed}


def acquisition_advice(result: Dict[str, Any], extra: Dict[str, Any],
                       overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    built = acquisition_inputs(result, extra, overrides)
    kw = built["kwargs"]
    d = acquisition_decision(**kw)
    d.update(price=kw["price"], loan_amount=min(kw["loan_amount"], kw["price"]), loan_rate=kw["loan_rate"],
             loan_years=kw["loan_years"], assumed=built["assumed"], inputs=kw)
    pess_kw = dict(kw, monthly_revenue=kw["monthly_revenue"] * SCENARIOS["pessimistic"].revenue_factor,
                   delay_months=kw["delay_months"] + SCENARIOS["pessimistic"].ramp_delay_months,
                   loan_rate=kw["loan_rate"] + SCENARIOS["pessimistic"].rate_add)
    pess = acquisition_decision(**pess_kw)
    d["pessimistic"] = {o["key"]: {"below_safety": o.get("below_safety"), "min_cash": o.get("min_cash"),
                                   "project_npv": o.get("project_npv")} for o in pess["options"]}
    lease = kw["lease"]
    if lease:
        d["lease_vs_buy"] = lease_vs_buy(price=kw["price"], salvage=kw["salvage"], life_months=kw["months"],
                                         discount_rate=kw["discount_rate"], monthly_rent=lease["monthly"],
                                         maintenance_annual=kw["maintenance_annual"],
                                         lease_maintenance_annual=lease["maintenance_annual"], fees=kw["fees"],
                                         deposit=lease["deposit"])
    return d


def premises_advice(result: Dict[str, Any], extra: Dict[str, Any], prem: Dict[str, Any]) -> Dict[str, Any]:
    """營業場所／廠房：土地與建物分開；資料不足時只提供條件式試算（不做確定性推薦）。"""
    need = ("land_price", "building_price", "monthly_rent")
    missing = [k for k in need if not _num(prem.get(k))]
    if missing:
        return {"available": False, "missing": missing}
    land, bld = float(prem["land_price"]), float(prem["building_price"])
    months = int(prem.get("months") or 120)
    residual = _num(prem.get("residual"))
    ov = {"asset_type": ASSET_PREMISES, "price": land + bld, "life_years": months / 12,
          "loan_amount": _num(prem.get("loan_amount")) or (land + bld) * 0.7, "loan_years": _num(prem.get("loan_years")) or 20,
          "maintenance_annual": _num(prem.get("maintenance_annual")) or bld * 0.01,
          "salvage": residual if residual is not None else None,
          "monthly_rent": float(prem["monthly_rent"]), "lease_months": months,
          "deposit": _num(prem.get("deposit")) or float(prem["monthly_rent"]) * 2,
          "escalation": _num(prem.get("escalation")) or 0.0}
    built = acquisition_inputs(result, extra, ov)
    kw = dict(built["kwargs"], land_price=land, building_price=bld, fees=_num(prem.get("fees")) or 0.0)
    if residual is None:
        kw["salvage"] = None
    d = acquisition_decision(**kw)
    d.update(price=kw["price"], loan_amount=min(kw["loan_amount"], kw["price"]), loan_rate=kw["loan_rate"],
             loan_years=kw["loan_years"], inputs=kw)
    d["conditional"] = residual is None or not _num(prem.get("maintenance_annual"))
    d["assumed"] = [x for x in built["assumed"] if "殘值" not in x] + (["期末價值未提供：土地以取得價計、建物依 40 年遞減（不假設增值）"] if residual is None else []) \
        + (["修繕維護費未提供，以建物價格 1%／年估計"] if not _num(prem.get("maintenance_annual")) else [])
    d["available"] = True
    return d


# ---------------------------------------------------------------------------
# 指紋：判斷補充資料後是否需要重算報告
# ---------------------------------------------------------------------------
def fingerprint(*parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
