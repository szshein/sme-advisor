"""融資結構最佳化：純長期／純短期／長短期混合／自有資金＋混合／不新增融資（或暫緩），以及推薦配置搜尋與反推。

只做確定性計算，不呼叫 LLM。沿用 engine/common.py 的公式與預設值：
- 本息平均攤還：amortization_schedule；營收爬坡：ramp_factor（第 1 年 60%）；DSCR 門檻：DEFAULTS。
- 三情境調整沿用 engine.scenarios.SCENARIOS（悲觀：營收 ×0.8、成本 ×1.1、延後 6 個月、利率 +1%）。

資金恆等式：總資金需求 = 資本支出 + 常態周轉金 + 暫時周轉金 = 自有資金 + 短期借款 + 長期借款。

月度現金流（t = 1…T，第 0 期資金投入）：
  期初現金 = 可動用現金 − 自有資金投入（借款入帳後與自有資金一起用於資金需求）
  每月 = 既有營業現金流 ÷ 12 − 既有月付
       + 增量 EBITDA（新增營收 × 爬坡 × 毛利率 − 新增固定成本）÷ 12
       + 暫時周轉金回收（在回收月數內平均收回）
       − 長期借款本息 − 短期借款本息（攤還）或利息（到期一次還本，最後一期加本金）
兩筆借款的還款合併在同一份月度現金流，既有營業現金流與既有債務只計一次。

DSCR_年 = (既有營業現金流 + 增量 EBITDA_年) ÷ (既有年還款 + 新借款當年還本付息)；最低年度值作為方案的 DSCR。
到期一次還本、只支應暫時周轉金的短期借款視為自償性：本金由周轉金回收償還，不計入 DSCR（利息照計）；
還本當月資金是否足夠另由月度現金水位檢查（不假設到期後一定可以續借）。

DSCR 門檻沿用系統示意值（1.0／1.25），不代表華南銀行核貸標準。
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from engine.capacity import max_amount_passing
from engine.common import DEFAULTS, amortization_schedule, ramp_factor
from engine.scenarios import SCENARIOS
from models.schemas import ScenarioAdjust

REPAY_AMORTIZE = "amortize"      # 本息平均攤還
REPAY_BULLET = "bullet"          # 按月付息、到期一次還本
REPAY_LABEL = {REPAY_AMORTIZE: "本息平均攤還", REPAY_BULLET: "按月付息、到期一次還本"}
UNSUPPORTED_REPAYMENT = {"有本金寬限期": "本金寬限期試算尚未支援，暫以本息平均攤還計算。",
                         "循環額度": "循環額度（隨借隨還）尚未支援，暫以到期一次還本計算。"}

PLAN_LABELS = {
    "long_only": "純中長期融資",
    "short_only": "純短期融資",
    "mix": "長短期混合融資",
    "own_mix": "自有資金＋長短期混合",
    "self_fund": "全額自有資金（不新增融資）",
    "defer": "暫緩投資（不新增融資）",
}
THEORY_NOTE = "依目前假設計算的理論承受能力，不是預核貸金額或銀行報價。"


def _num(x: Any) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


# ---------------------------------------------------------------------------
# 輸入整理
# ---------------------------------------------------------------------------
def build_inputs(*, capex: float = 0.0, permanent_wc: float = 0.0, temporary_wc: float = 0.0, other: float = 0.0,
                 cash: float, monthly_fixed_cost: float, existing_ocf: float, existing_monthly_payment: float = 0.0,
                 delta_revenue: float = 0.0, gross_margin: float = 0.3, delta_fixed: float = 0.0,
                 short_rate: Optional[float] = None, long_rate: Optional[float] = None,
                 long_years: Optional[float] = None, short_months: Optional[int] = None,
                 recovery_months: Optional[int] = None, own_funds: Optional[float] = None,
                 minimum_cash_buffer: Optional[float] = None, asset_life_years: Optional[float] = None,
                 repayment_preference: Optional[str] = None, unused_credit: Optional[float] = None,
                 sources: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """整理成引擎輸入。沒有提供的條件以示意值代入，並記錄在 assumptions（不把未知資料當成 0）。"""
    assumptions: List[str] = []
    missing: List[str] = []
    if short_rate is None:
        short_rate = DEFAULTS["rate_short"]
        assumptions.append(f"短期利率以示意值 {short_rate:.1%} 計算")
    if long_rate is None:
        long_rate = DEFAULTS["rate_long"]
        assumptions.append(f"長期利率以示意值 {long_rate:.1%} 計算")
    long_years_given = long_years is not None
    if long_years is None:
        long_years = 5.0
        assumptions.append("長期借款年限以 5 年計算")
    if temporary_wc > 0 and recovery_months is None:
        missing.append("recovery_months")
        assumptions.append("暫時周轉金回收期間未提供，暫以 12 個月平均回收估算")
    if short_months is None:
        short_months = int(min(recovery_months or 12, 12))
    safety = minimum_cash_buffer if minimum_cash_buffer is not None else monthly_fixed_cost * DEFAULTS["safety_months"]
    if minimum_cash_buffer is None:
        assumptions.append(f"安全水位以 {DEFAULTS['safety_months']:.0f} 個月固定支出估算")
    if own_funds is None:
        missing.append("own_funds")
    notes: List[str] = []
    if repayment_preference in UNSUPPORTED_REPAYMENT:
        notes.append(UNSUPPORTED_REPAYMENT[repayment_preference])
    need = capex + permanent_wc + temporary_wc + other
    return {
        "capex": float(capex), "permanent_wc": float(permanent_wc), "temporary_wc": float(temporary_wc),
        "other": float(other), "need": float(need),
        "cash": float(cash), "safety": float(safety), "monthly_fixed_cost": float(monthly_fixed_cost),
        "existing_ocf": float(existing_ocf), "existing_monthly_payment": float(existing_monthly_payment),
        "delta_revenue": float(delta_revenue), "gross_margin": float(gross_margin), "delta_fixed": float(delta_fixed),
        "short_rate": float(short_rate), "long_rate": float(long_rate), "long_years": float(long_years),
        "short_months": int(max(1, min(short_months, 12))), "recovery_months": recovery_months,
        "long_years_given": long_years_given,
        "own_funds": own_funds, "asset_life_years": asset_life_years, "unused_credit": unused_credit,
        "assumptions": assumptions, "missing": missing, "notes": notes, "sources": dict(sources or {}),
    }


def max_own_funds(inp: Dict[str, Any]) -> float:
    """可投入的自有資金上限：可動用現金扣掉安全水位，且不超過資金需求。"""
    return max(0.0, min(inp["cash"] - inp["safety"], inp["need"]))


# ---------------------------------------------------------------------------
# 單一方案評估
# ---------------------------------------------------------------------------
def _short_schedule(amount: float, rate: float, months: int, repayment: str) -> List[Dict[str, float]]:
    if amount <= 0:
        return []
    if repayment == REPAY_AMORTIZE:
        return amortization_schedule(amount, rate, months / 12)
    r = rate / 12
    rows = []
    for t in range(1, months + 1):
        principal = amount if t == months else 0.0
        rows.append({"month": t, "payment": amount * r + principal, "interest": amount * r, "principal": principal})
    return rows


def evaluate_plan(inp: Dict[str, Any], *, own: float, short: float, long: float, long_years: Optional[float] = None,
                  short_months: Optional[int] = None, short_repayment: str = REPAY_BULLET,
                  short_rate: Optional[float] = None, long_rate: Optional[float] = None,
                  invest: bool = True, adjust: Optional[ScenarioAdjust] = None, key: str = "custom",
                  sim_months: Optional[int] = None) -> Dict[str, Any]:
    """評估一個資金配置。invest=False 代表暫緩投資：不支出、不借款、沒有增量營收。"""
    a = adjust or ScenarioAdjust()
    long_years = float(long_years if long_years is not None else inp["long_years"])
    short_months = int(short_months if short_months is not None else inp["short_months"])
    s_rate = (inp["short_rate"] if short_rate is None else short_rate) + a.rate_add
    l_rate = (inp["long_rate"] if long_rate is None else long_rate) + a.rate_add
    if not invest:
        own = short = long = 0.0
    need = inp["need"] if invest else 0.0
    funded = own + short + long
    long_sched = amortization_schedule(long, l_rate, long_years) if long > 0 else []
    short_sched = _short_schedule(short, s_rate, short_months, short_repayment)
    n_long, n_short = len(long_sched), len(short_sched)
    months = sim_months or max(int(DEFAULTS["sim_months"]), n_short + 12)

    m = a.margin(inp["gross_margin"])
    ebitda_full = (inp["delta_revenue"] * a.revenue_factor * m - inp["delta_fixed"] * a.cost_factor) if invest else 0.0
    rec_m = int(inp["recovery_months"] or 12)
    recovery = (inp["temporary_wc"] / rec_m) if invest and inp["temporary_wc"] > 0 else 0.0
    base_month = inp["existing_ocf"] * a.revenue_factor / 12 - inp["existing_monthly_payment"]

    def incr(t: int) -> float:
        if not invest:
            return 0.0
        # 新增固定成本從第 1 個月就發生；營收與毛利依爬坡
        gross = inp["delta_revenue"] * a.revenue_factor * m * ramp_factor(t, a.ramp_delay_months) / 12
        return gross - inp["delta_fixed"] * a.cost_factor / 12

    def debt(t: int) -> Dict[str, float]:
        lp = long_sched[t - 1] if t <= n_long else None
        sp = short_sched[t - 1] if t <= n_short else None
        return {"payment": (lp["payment"] if lp else 0.0) + (sp["payment"] if sp else 0.0),
                "interest": (lp["interest"] if lp else 0.0) + (sp["interest"] if sp else 0.0)}

    start = inp["cash"] - own if invest else inp["cash"]
    balances, flows = [], []
    bal = start
    for t in range(1, months + 1):
        f = base_month + incr(t) + (recovery if t <= rec_m else 0.0) - debt(t)["payment"]
        bal += f
        flows.append(f)
        balances.append(bal)
    points = [start] + balances
    min_cash = min(points)
    min_month = points.index(min_cash)
    below = [t for t, v in enumerate(points) if v < inp["safety"]]

    # DSCR：每一個有新借款還款的年度（至少第 1 年）
    years = max(1, math.ceil(max(n_long, n_short, 12) / 12))
    existing_ds = inp["existing_monthly_payment"] * 12
    dscr_by_year: List[Optional[float]] = []
    # 到期一次還本、且只支應暫時周轉金的短期借款屬「自償性」：本金由周轉金回收償還，不計入 DSCR 的還本付息；
    # 還本當月的資金是否足夠，由下方月度現金水位與到期風險檢查。攤還型或支應長期用途的短期借款，本金照常計入。
    self_liq = short > 0 and short_repayment == REPAY_BULLET and short <= inp["temporary_wc"] + 1

    def ds_month(t: int) -> float:
        d = debt(t)["payment"]
        if self_liq and t == n_short:
            d -= short
        return d

    for y in range(1, years + 1):
        rng = range((y - 1) * 12 + 1, y * 12 + 1)
        cfads = inp["existing_ocf"] * a.revenue_factor + sum(incr(t) for t in rng)
        ds = existing_ds + sum(ds_month(t) for t in rng)
        dscr_by_year.append(None if ds <= 0 else cfads / ds)
    valid = [d for d in dscr_by_year if d is not None]
    dscr_min = min(valid) if valid else None
    first_year_ds = sum(debt(t)["payment"] for t in range(1, 13))
    total_interest = sum(r["interest"] for r in long_sched) + sum(r["interest"] for r in short_sched)

    # 短期到期風險：到期月現金是否仍在安全水位以上（不假設可續借）
    maturity_risk = None
    if short > 0:
        mat = n_short
        cash_at = points[mat] if mat < len(points) else points[-1]
        if short_repayment == REPAY_BULLET:
            maturity_risk = {"month": mat, "cash_after": cash_at, "ok": cash_at >= inp["safety"],
                             "text": (f"第 {mat} 個月需一次償還短期本金，還款後現金仍高於安全水位。" if cash_at >= inp["safety"]
                                      else f"第 {mat} 個月需一次償還短期本金，還款後現金會低於安全水位；不能假設到期後一定可以續借。")}
        else:
            maturity_risk = {"month": mat, "cash_after": cash_at, "ok": cash_at >= inp["safety"],
                             "text": f"短期借款在 {mat} 個月內攤還完畢。"}

    reasons_bad: List[str] = []
    if invest and abs(funded - need) > 1:
        reasons_bad.append("資金來源與資金需求不一致" + ("（不足）" if funded < need else "（借款超過需求）"))
    if invest and own > inp["cash"] + 1:
        reasons_bad.append("自有資金超過可動用現金")
    if min_cash < inp["safety"]:
        reasons_bad.append(f"第 {min_month} 個月現金低於安全水位")
    if dscr_min is not None and dscr_min < DEFAULTS["dscr_yellow"]:
        reasons_bad.append(f"償債能力 DSCR {dscr_min:.2f} 低於 1.0")
    if invest and short > inp["temporary_wc"] + 1:
        reasons_bad.append("短期借款支應了長期用途（資本支出或常態周轉金），期限不匹配")
    if maturity_risk and not maturity_risk["ok"]:
        reasons_bad.append("短期借款到期還本會造成資金缺口")

    return {
        "key": key, "label": PLAN_LABELS.get(key, "自訂配置"), "invest": invest,
        "own": own, "short": short, "long": long, "need": need,
        "ratio": {k: (v / need if need else 0.0) for k, v in (("own", own), ("short", short), ("long", long))},
        "short_rate": s_rate if short > 0 else None, "long_rate": l_rate if long > 0 else None,
        "short_months": short_months if short > 0 else None, "long_years": long_years if long > 0 else None,
        "short_repayment": REPAY_LABEL[short_repayment] if short > 0 else None,
        "long_repayment": REPAY_LABEL[REPAY_AMORTIZE] if long > 0 else None,
        "monthly_payment_first": debt(1)["payment"], "monthly_payment_long": long_sched[0]["payment"] if long_sched else 0.0,
        "first_year_debt_service": first_year_ds, "total_interest": total_interest,
        "existing_monthly_payment": inp["existing_monthly_payment"],
        "total_monthly_debt_first": inp["existing_monthly_payment"] + debt(1)["payment"],
        "dscr": dscr_min, "dscr_by_year": dscr_by_year, "short_self_liquidating": self_liq,
        # 第 1 年 DSCR 的分子與分母組成（給進階分析卡片沿用同一口徑）
        "year1_incremental_ebitda": sum(incr(t) for t in range(1, 13)),
        "year1_new_debt_service_for_dscr": sum(ds_month(t) for t in range(1, 13)),
        "min_cash": min_cash, "min_month": min_month, "below_safety": bool(below),
        "first_below_month": below[0] if below else None, "safety": inp["safety"],
        "balances": balances, "start_cash": start,
        "maturity_risk": maturity_risk, "feasible": not reasons_bad, "not_ok_reasons": reasons_bad,
        "incremental_ebitda_full": ebitda_full,
    }


# ---------------------------------------------------------------------------
# 標準方案與推薦搜尋
# ---------------------------------------------------------------------------
def _split(inp: Dict[str, Any], own: float, short_cap: float) -> Dict[str, float]:
    """自有資金先支應資本支出（長期用途），短期借款最多支應暫時周轉金，其餘以長期借款支應。"""
    need = inp["need"]
    own = min(max(own, 0.0), need)
    remaining = need - own
    short = min(max(short_cap, 0.0), inp["temporary_wc"], remaining)
    return {"own": own, "short": short, "long": remaining - short}


def standard_plans(inp: Dict[str, Any], adjust: Optional[ScenarioAdjust] = None) -> List[Dict[str, Any]]:
    """規格中的五類方案（固定規則，不是最佳化結果）。"""
    need = inp["need"]
    rep = REPAY_BULLET if inp["recovery_months"] else REPAY_AMORTIZE
    out = [
        evaluate_plan(inp, own=0, short=0, long=need, key="long_only", adjust=adjust),
        evaluate_plan(inp, own=0, short=need, long=0, short_months=12, short_repayment=REPAY_AMORTIZE,
                      key="short_only", adjust=adjust),
    ]
    if inp["temporary_wc"] > 0:
        s = _split(inp, 0, inp["temporary_wc"])
        out.append(evaluate_plan(inp, **s, short_repayment=rep, key="mix", adjust=adjust))
    own_target = inp["own_funds"] if inp["own_funds"] is not None else max_own_funds(inp) / 2
    own_target = min(own_target, inp["cash"])
    if own_target > 0:
        s = _split(inp, own_target, inp["temporary_wc"])
        out.append(evaluate_plan(inp, **s, short_repayment=rep, key="own_mix", adjust=adjust))
    if inp["cash"] >= need:
        out.append(evaluate_plan(inp, own=need, short=0, long=0, key="self_fund", adjust=adjust))
    out.append(evaluate_plan(inp, own=0, short=0, long=0, invest=False, key="defer", adjust=adjust))
    return out


def _rank_key(p: Dict[str, Any]):
    """排序層級（數字小者優先），同層再比總利息、最低現金：
    0 穩健：DSCR ≥ 1.25 且最低現金 ≥ 安全水位 × 1.2
    1 現金緩衝足夠（≥ 安全水位 × 1.2），DSCR 介於 1.0–1.25
    2 DSCR ≥ 1.25，但現金只略高於安全水位
    3 其他可行方案"""
    dscr_ok = p["dscr"] is None or p["dscr"] >= DEFAULTS["dscr_green"]
    cash_ok = p["min_cash"] >= p["safety"] * 1.2
    tier = 0 if (dscr_ok and cash_ok) else 1 if cash_ok else 2 if dscr_ok else 3
    return (tier, p["total_interest"], -p["min_cash"])


def search(inp: Dict[str, Any]) -> Dict[str, Any]:
    """確定性候選配置搜尋：自有資金 × 短期比例 × 長期年限，排除不可行方案後依成本與流動性排序。

    排除：資金不足、現金低於安全水位、DSCR < 1.0、短期支應長期用途、短期到期造成缺口。
    排序：先依流動性與償債層級（見 _rank_key），同層再看總利息，最後看最低現金。
    """
    own_max = max_own_funds(inp)
    own_grid = sorted({round(own_max * f, -4) for f in (0, 0.25, 0.5, 0.75, 1.0)} |
                      ({min(inp["own_funds"], inp["cash"])} if inp["own_funds"] is not None else set()))
    short_grid = sorted({0.0, inp["temporary_wc"] / 2, inp["temporary_wc"]})
    life = inp["asset_life_years"]
    all_years = sorted({y for y in (3.0, 5.0, 7.0, inp["long_years"]) if life is None or y <= max(life, 3)})
    # 使用者有表達長期年限偏好時，先只在該年限內搜尋；找不到可行方案才放寬到其他年限（並說明）
    years_grid = [inp["long_years"]] if inp.get("long_years_given") else all_years
    rep = REPAY_BULLET if inp["recovery_months"] else REPAY_AMORTIZE
    candidates: List[Dict[str, Any]] = []
    for own in own_grid:
        for sc in short_grid:
            s = _split(inp, own, sc)
            for y in years_grid if s["long"] > 0 else [inp["long_years"]]:
                candidates.append(evaluate_plan(inp, **s, long_years=y, short_repayment=rep, key="candidate"))
    feasible = [c for c in candidates if c["feasible"]]
    relaxed = False
    if not feasible and inp.get("long_years_given") and years_grid != all_years:
        relaxed = True
        for own in own_grid:
            for sc in short_grid:
                s = _split(inp, own, sc)
                for y in all_years if s["long"] > 0 else []:
                    c = evaluate_plan(inp, **s, long_years=y, short_repayment=rep, key="candidate")
                    candidates.append(c)
                    if c["feasible"]:
                        feasible.append(c)
    feasible.sort(key=_rank_key)
    best = feasible[0] if feasible else None
    if best is not None and relaxed:
        best["term_relaxed"] = f"您偏好的 {inp['long_years']:g} 年期沒有可行配置，已改用 {best['long_years']:g} 年。"
    return {"candidates": len(candidates), "feasible": len(feasible), "best": best, "top": feasible[:3],
            "term_relaxed": relaxed}


def pessimistic(inp: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
    """同一配置在悲觀情境（沿用 SCENARIOS["pessimistic"]）下的結果。"""
    return evaluate_plan(inp, own=plan["own"], short=plan["short"], long=plan["long"],
                         long_years=plan["long_years"] or inp["long_years"],
                         short_months=plan["short_months"] or inp["short_months"],
                         short_repayment=REPAY_BULLET if plan["short_repayment"] == REPAY_LABEL[REPAY_BULLET] else REPAY_AMORTIZE,
                         invest=plan["invest"], adjust=SCENARIOS["pessimistic"], key=plan["key"])


def _same_structure(inp: Dict[str, Any], plan: Dict[str, Any], **over: Any) -> Dict[str, Any]:
    kw = dict(own=plan["own"], short=plan["short"], long=plan["long"],
              long_years=plan["long_years"] or inp["long_years"], short_months=plan["short_months"] or inp["short_months"],
              short_repayment=REPAY_BULLET if plan["short_repayment"] == REPAY_LABEL[REPAY_BULLET] else REPAY_AMORTIZE)
    kw.update(over)
    return evaluate_plan(inp, **kw)


def reverse(inp: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
    """反推（依目前假設計算的理論承受能力）：
    - 最高可負擔新增借款：維持長短期比例與年限，等比例放大／縮小借款，仍符合安全限制的最大值（資金需求同步調整）。
    - 最高可承受利率：長短期利率同時加碼，仍符合限制的最大加碼。
    - 最低自有資金：其餘以長期借款補足，仍符合限制的最低自有資金。
    - 最低新增營收：其他條件不變，仍符合限制的最低年度新增營收。"""
    out: Dict[str, Any] = {"note": THEORY_NOTE}
    borrow = plan["short"] + plan["long"]
    if borrow > 0:
        s_share = plan["short"] / borrow

        def ok_amount(x: float) -> bool:
            scaled = dict(inp, need=plan["own"] + x, temporary_wc=x * s_share if s_share else inp["temporary_wc"])
            return evaluate_plan(scaled, own=plan["own"], short=x * s_share, long=x * (1 - s_share),
                                 long_years=plan["long_years"] or inp["long_years"],
                                 short_months=plan["short_months"] or inp["short_months"]).get("feasible")

        out["max_borrowing"] = round(max_amount_passing(ok_amount, borrow * 3), -4)

        def ok_rate(add: float) -> bool:
            return _same_structure(inp, plan, short_rate=inp["short_rate"] + add, long_rate=inp["long_rate"] + add)["feasible"]

        if ok_rate(0.0):
            add = max_amount_passing(ok_rate, 0.20)
            out["max_rate_add"] = add
            out["max_short_rate"] = inp["short_rate"] + add if plan["short"] > 0 else None
            out["max_long_rate"] = inp["long_rate"] + add if plan["long"] > 0 else None
            out["rate_capped"] = add >= 0.199
        else:
            out["max_rate_add"] = None
    own_max = max_own_funds(inp)
    steps = 40
    min_own = None
    for i in range(steps + 1):
        own = own_max * i / steps
        s = _split(inp, own, plan["short"])
        if evaluate_plan(inp, **s, long_years=plan["long_years"] or inp["long_years"]).get("feasible"):
            min_own = own
            break
    out["min_own_funds"] = None if min_own is None else round(min_own, -4)

    def ok_rev(rev: float) -> bool:
        return _same_structure(dict(inp, delta_revenue=rev), plan)["feasible"]

    upper = max(inp["delta_revenue"] * 3, inp["need"] * 3, 1.0)
    if ok_rev(upper):
        lo, hi = 0.0, upper
        if ok_rev(0.0):
            out["min_revenue"] = 0.0
        else:
            for _ in range(40):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if ok_rev(mid) else (mid, hi)
            out["min_revenue"] = round(hi, -4)
    else:
        out["min_revenue"] = None
    return out


# ---------------------------------------------------------------------------
# 總結
# ---------------------------------------------------------------------------
def advise(inp: Dict[str, Any]) -> Dict[str, Any]:
    """回傳標準方案比較、推薦配置（或條件式建議）、悲觀情境與反推。"""
    plans = standard_plans(inp)
    for p in plans:
        p["pessimistic"] = {k: pessimistic(inp, p)[k] for k in ("dscr", "min_cash", "below_safety", "feasible")}
    s = search(inp)
    best = s["best"]
    conditional = bool(inp["missing"])
    if best is not None:
        best["label"] = "推薦配置"
        best["pessimistic"] = {k: pessimistic(inp, best)[k] for k in ("dscr", "min_cash", "below_safety", "feasible")}
        best["reasons"] = recommendation_reasons(inp, best)
        rev = reverse(inp, best)
        status = "conditional" if conditional else "ok"
    else:
        rev = None
        status = "none"
    direction = direction_text(inp, best)
    return {"inputs": {k: v for k, v in inp.items() if k not in ("sources",)}, "plans": plans, "search": s,
            "recommended": best, "status": status, "reverse": rev, "direction": direction,
            "assumptions": inp["assumptions"], "missing": inp["missing"], "notes": inp["notes"]}


def recommendation_reasons(inp: Dict[str, Any], p: Dict[str, Any]) -> List[str]:
    out = []
    if p["long"] > 0 and inp["capex"] > 0:
        out.append("資本支出以中長期借款支應，還款期間與設備效益期間相符。")
    if p["short"] > 0:
        out.append("暫時周轉金以短期借款支應，收回後即可償還，利息成本較低。")
    if p["own"] > 0:
        out.append("投入自有資金後，最低現金仍維持在安全水位以上。")
    if p["dscr"] is not None:
        out.append(f"各年度償債能力 DSCR 最低 {p['dscr']:.2f}（系統示意門檻 1.25）。")
    if p.get("term_relaxed"):
        out.append(p["term_relaxed"])
    elif p["long"] > 0 and inp.get("long_years_given"):
        out.append(f"長期借款年限採用您偏好的 {p['long_years']:g} 年。")
    return out


def direction_text(inp: Dict[str, Any], best: Optional[Dict[str, Any]]) -> List[str]:
    """資料不足或沒有可行方案時的條件式方向建議（不給精確比例）。"""
    out = []
    if inp["capex"] > 0:
        out.append("資本支出（設備、廠房）屬長期用途，原則上以中長期融資或自有資金支應。")
    if inp["permanent_wc"] > 0:
        out.append("常態周轉金會長期占用資金，不宜以 1 年內到期的短期借款支應。")
    if inp["temporary_wc"] > 0:
        out.append("暫時周轉金若能在 12 個月內收回，可評估短期週轉；回收期間越確定，短期借款越適合。")
    if "recovery_months" in inp["missing"]:
        out.append("補充「短期周轉金幾個月可以收回」後，才能計算短期借款到期還本的資金缺口。")
    if "own_funds" in inp["missing"]:
        out.append("補充「願意投入的自有資金」後，可試算自有資金與借款的最佳配置。")
    if best is None:
        out.append("目前所有融資方案都不符合現金安全水位或償債能力，建議降低投資金額、分階段執行、補充自有資金，或暫緩融資。")
    return out
