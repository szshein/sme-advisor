"""互動敏感度試算：「如果情況變了」×「您可以怎麼做」（Excel 工作表 6 sensitivity_analysis／stress_test）。

- 一律用既有計算引擎重算（與三情境、龍捲風圖同一套公式），不新增財務公式。
- 外部風險用 ScenarioAdjust（營收倍數、起量延後、利率加碼）與毛利率、固定開銷的相對變動表示。
- 安全邊際：在目前設定下，營收最多能比預期少多少、利率最多能升多少，仍然「划算／還得起」。
- 建議：依規則以引擎試算（例如拉長年限到幾年 DSCR 才回到 1.25），不由 AI 產生數字。
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from engine.capacity import max_amount_passing
from engine.common import DEFAULTS
from engine.credibility import metric_light, overall_light
from engine.scenarios import MAIN_METRICS, SCENARIOS, _analyze
from models.schemas import FinancingParams, HiringParams, InvestmentParams, ScenarioAdjust

PARAM_CLASS = {"investment": InvestmentParams, "hiring": HiringParams, "financing": FinancingParams}
RISK_DEFAULT = {"revenue": 0.0, "margin": 0.0, "fixed": 0.0, "delay": 0, "rate_add": 0.0}
TARGET_DSCR = DEFAULTS["dscr_green"]


def to_params(kind: str, params: Dict[str, Any]):
    return PARAM_CLASS[kind](**params)


def has_loan(kind: str, p) -> bool:
    return (kind == "investment" and p.loan_amount > 0) or kind == "financing"


def apply(kind: str, base, risk: Dict[str, Any], levers: Dict[str, Any]):
    """把風險與對策套到原本的參數上（回傳新的參數，含 ScenarioAdjust）。"""
    r = {**RISK_DEFAULT, **(risk or {})}
    lv = levers or {}
    upd: Dict[str, Any] = {"gross_margin": min(max(base.gross_margin * (1 + r["margin"]), 0.01), 0.95)}
    if kind == "investment":
        scale = 1 + lv.get("scale", 0.0)
        capex = base.capex * scale
        upd.update(capex=capex, delta_revenue=base.delta_revenue * scale,
                   delta_fixed=base.delta_fixed * scale * (1 + r["fixed"]),
                   loan_amount=min(lv.get("loan_amount", base.loan_amount), capex),
                   loan_years=lv.get("loan_years", base.loan_years))
    elif kind == "hiring":
        upd.update(headcount=int(lv.get("headcount", base.headcount)),
                   monthly_salary=lv.get("monthly_salary", base.monthly_salary))
    else:
        upd.update(amount=lv.get("amount", base.amount), years=lv.get("years", base.years))
    upd["adjust"] = ScenarioAdjust(revenue_factor=max(1 + r["revenue"], 0.0), ramp_delay_months=int(r["delay"]),
                                   rate_add=r["rate_add"])
    return base.model_copy(update=upd)


def _with_pessimistic(p):
    """在目前的試算情境上，再疊加悲觀情境（用於整體燈號）。"""
    a, pes = p.adjust, SCENARIOS["pessimistic"]
    return p.model_copy(update={"adjust": ScenarioAdjust(
        revenue_factor=a.revenue_factor * pes.revenue_factor, cost_factor=a.cost_factor * pes.cost_factor,
        ramp_delay_months=a.ramp_delay_months + pes.ramp_delay_months, rate_add=a.rate_add + pes.rate_add)})


def evaluate(kind: str, p) -> Dict[str, Any]:
    base = _analyze(kind, p)
    result = {"base": base, "scenarios": {"pessimistic": _analyze(kind, _with_pessimistic(p))}}
    metrics = dict(base["metrics"])
    extra: Dict[str, Optional[float]] = {}
    if kind == "investment" and p.loan_amount > 0:
        extra = {"monthly_payment": base["details"].get("monthly_payment"),
                 "total_interest": base["details"].get("total_interest")}
    if kind != "financing":
        extra["min_cash"] = base["cash"]["min_cash"]
    return {
        "metrics": metrics,
        "lights": {m: metric_light(kind, m, metrics.get(m), result, p) for m in MAIN_METRICS[kind]},
        "overall": overall_light(kind, result),
        "extra": extra,
        "ok": is_ok(kind, base),
        "raw": base,
    }


def is_ok(kind: str, r: Dict[str, Any]) -> bool:
    """底線：投資案划算且還得起；增聘每月打平且現金不見底；融資還得起且現金不見底。"""
    m = r["metrics"]
    dscr = m.get("dscr")
    pays = dscr is None or dscr >= DEFAULTS["dscr_yellow"]
    if kind == "investment":
        return m["npv"] >= 0 and pays
    if kind == "hiring":
        return r["details"]["steady_monthly_net"] >= 0 and r["cash"]["min_cash"] >= 0
    return pays and r["cash"]["min_cash"] >= 0


def _limit(ok: Callable[[float], bool], upper: float) -> Dict[str, Any]:
    """在 [0, upper] 找出仍通過底線的最大變動量。"""
    if not ok(0.0):
        return {"status": "fail_now", "value": 0.0}
    if ok(upper):
        return {"status": "always", "value": upper}
    return {"status": "limit", "value": max_amount_passing(ok, upper, iterations=30)}


def safety_margins(kind: str, base, risk: Dict[str, Any], levers: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """在目前的試算設定下，營收還能再少多少、利率還能再升多少，仍通過底線。"""
    r = {**RISK_DEFAULT, **(risk or {})}

    def ok_rev(drop: float) -> bool:
        return is_ok(kind, _analyze(kind, apply(kind, base, {**r, "revenue": r["revenue"] - drop}, levers)))

    out = {"revenue": _limit(ok_rev, 0.9 + r["revenue"] if r["revenue"] > -0.9 else 0.0)}
    p = apply(kind, base, r, levers)
    if has_loan(kind, p):
        def ok_rate(add: float) -> bool:
            return is_ok(kind, _analyze(kind, apply(kind, base, {**r, "rate_add": r["rate_add"] + add}, levers)))
        out["rate"] = _limit(ok_rate, 0.05)
    return out


def suggestions(kind: str, base, risk: Dict[str, Any], levers: Dict[str, Any]) -> List[str]:
    """依試算結果，用引擎找出可行的調整（規則式文字，數字都由程式計算）。"""
    from content.formatting import fmt_money
    p = apply(kind, base, risk, levers)
    r = _analyze(kind, p)
    m, out = r["metrics"], []
    dscr = m.get("dscr")
    if has_loan(kind, p) and dscr is not None and dscr < TARGET_DSCR:
        years_field = "loan_years" if kind == "investment" else "years"
        current = getattr(p, years_field)
        for years in range(int(current) + 1, 21):
            trial = _analyze(kind, p.model_copy(update={years_field: years}))
            d = trial["metrics"].get("dscr")
            if d is not None and d >= TARGET_DSCR:
                pay = trial["details"].get("monthly_payment", trial["metrics"].get("monthly_payment"))
                out.append(f"把還款年限拉長到 {years} 年，DSCR 可回到 {TARGET_DSCR:.2f} 倍以上（月付約 {fmt_money(pay)}）。")
                break
        amount_field = "loan_amount" if kind == "investment" else "amount"
        amount = getattr(p, amount_field)

        def ok_amount(a: float) -> bool:
            d2 = _analyze(kind, p.model_copy(update={amount_field: a}))["metrics"].get("dscr")
            return d2 is None or d2 >= TARGET_DSCR
        safe = max_amount_passing(ok_amount, amount, iterations=30)
        if 10_000 <= safe < amount * 0.995:
            out.append(f"或把借款降到約 {fmt_money(round(safe, -4))} 以內，維持目前年限也能達到 {TARGET_DSCR:.2f} 倍。")
    if kind == "investment" and m["npv"] < 0:
        def ok_rev(f: float) -> bool:
            return _analyze(kind, p.model_copy(update={"delta_revenue": p.delta_revenue * (1 + f)}))["metrics"]["npv"] >= 0
        if p.delta_revenue > 0 and ok_rev(3.0):
            need = max_amount_passing(lambda f: not ok_rev(f), 3.0, iterations=30)
            out.append(f"每年新增營收至少要達到約 {fmt_money(round(p.delta_revenue * (1 + need), -4))}，這筆投資才划算。")
        else:
            out.append("在這個情境下，即使營收大幅提高也難以回本，建議重新評估投資規模或分階段投資。")
    if kind == "hiring" and r["details"]["steady_monthly_net"] < 0 and m.get("breakeven_revenue"):
        out.append(f"每位新人每月營收至少要約 {fmt_money(m['breakeven_revenue'])}，增聘才不會虧損。")
    if not out and r["cash"]["min_cash"] < r["cash"]["safety_level"]:
        out.append("現金會低於安全水位（3 個月固定支出），建議預留週轉額度或分批動用資金。")
    return out
