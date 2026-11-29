"""規則式報告文字（LLM 失敗或尚未接上時使用）。

輸出結構與第 6.5 節 LLM 白話報告相同，畫面只需處理一種格式：
  headline, overall_light, metric_explanations[{metric_id, plain_text}],
  scenario_notes{optimistic, base, pessimistic}, strategies[{title, detail}], product_reasons[{product_id, reason}]
所有數字皆取自計算結果，不另行推算。
"""
from __future__ import annotations

from typing import Any, Dict, List

from content.formatting import fmt_metric, fmt_money, fmt_months, fmt_pct, fmt_ratio, fmt_years, metric_name

Lit = str  # 完全不懂／略懂／熟悉


# ---------------------------------------------------------------------------
# 一句話結論
# ---------------------------------------------------------------------------
def headline(result: Dict[str, Any]) -> str:
    kind, light = result["kind"], result["overall_light"]
    base = result["base"]
    m = base["metrics"]
    term = result.get("loan_term_suggestion")
    cash_tight = base["cash"]["first_below_month"] is not None

    if kind == "investment":
        if m["npv"] <= 0:
            return "以目前的假設，這筆投資賺回來的錢還不足以彌補成本，建議先重新評估投資規模或營收預估。"
        if light == "red":
            return "這筆投資長期划算，但目前的還款與現金壓力過大，建議調整貸款成數或分期投入。"
        if term and term.get("reaches_target"):
            return f"這筆投資值得做，但建議把貸款年限拉長到 {term['years']} 年，萬一營收不如預期，還款壓力會小很多。"
        if light == "yellow":
            if cash_tight:
                return "這筆投資值得做，但投入後現金會變緊，建議先準備好週轉額度再進行。"
            return "這筆投資值得做，但在營收不如預期時還款會偏緊，建議保留緩衝。"
        return "這筆投資划算，還款能力與現金水位都在安全範圍內。"

    if kind == "hiring":
        if base["details"]["steady_monthly_net"] < 0:
            return "以目前的預估，新人帶來的毛利不足以支付人事成本，建議先重新規劃職務內容或業績目標。"
        if m["one_year_net"] < 0:
            return f"長期來看增聘是划算的，但第一年會先多花約 {fmt_money(-m['one_year_net'])}，要預留現金撐過新人上手期。"
        if light == "yellow":
            return "增聘划算，但現金餘裕不多，建議先確認接案量再到職。"
        return "增聘划算，第一年就能打平，現金也撐得住。"

    # financing
    cmp = result.get("comparison")
    if cmp:
        choice = "短期週轉金" if cmp["recommend"] == "short" else f"{cmp['long']['years']:.0f} 年期的中長期貸款"
        if light == "green":
            return f"建議用{choice}支應這筆資金，還款能力與現金水位都在安全範圍內。"
        if term and term.get("reaches_target") and cmp["recommend"] == "short":
            return f"建議用{choice}支應，但若旺季營收不如預期還款會變緊，可考慮拉長到 {term['years']} 年攤還。"
        return f"建議用{choice}支應，但要留意營收不如預期時的還款壓力。"
    if light == "red":
        return "以目前的現金流，這筆貸款的還款壓力偏大，建議降低金額或拉長年限。"
    if light == "yellow":
        return "這筆貸款付得起，但緩衝不多，建議拉長年限或保留備用額度。"
    return "這筆貸款付得起，還款能力與現金水位都在安全範圍內。"


# ---------------------------------------------------------------------------
# 指標白話解讀
# ---------------------------------------------------------------------------
def _metric_text(metric_id: str, result: Dict[str, Any], lit: Lit) -> str:
    base = result["base"]
    m, d = base["metrics"], base["details"]
    v = m.get(metric_id)
    simple, mid = lit == "完全不懂", lit == "略懂"
    params = result["params"]

    if metric_id == "npv":
        horizon = params["horizon_years"]
        if simple:
            return (f"把未來 {horizon} 年多賺的錢換算成今天的價值，扣掉投資後還多出 {fmt_money(v)}，代表這筆投資划算。"
                    if v > 0 else f"把未來 {horizon} 年多賺的錢換算成今天的價值，還不夠付投資的錢，差了 {fmt_money(-v)}。")
        if mid:
            return f"淨現值為 {fmt_money(v)}：把未來現金流以 8% 資金成本折現後扣除投資，{'仍為正，代表報酬高於資金成本' if v > 0 else '為負，代表報酬低於資金成本'}。"
        return f"NPV {fmt_money(v)}（折現率 8%、分析期 {horizon} 年、無殘值）。"
    if metric_id == "irr":
        if v is None:
            return "這筆投資在分析期間內賺不回本金，無法計算報酬率。"
        if simple:
            return f"這筆投資每年大約能帶來 {fmt_pct(v)} 的報酬，{'比一般借錢的成本高' if v > 0.08 else '跟借錢的成本差不多或更低'}。"
        if mid:
            return f"內部報酬率 {fmt_pct(v)}，{'高於' if v > 0.08 else '低於'} 8% 的資金成本。"
        return f"IRR {fmt_pct(v)}，相對 8% 折現率的超額報酬約 {fmt_pct(v - 0.08)}。"
    if metric_id == "payback":
        life = params.get("life_years")
        if v is None:
            return "在分析期間內無法回收投資成本。"
        if simple:
            return f"大約 {v:.1f} 年可以把投資的錢賺回來，設備可以用 {life:.0f} 年。"
        if mid:
            return f"回收期 {fmt_years(v)}，短於 {life:.0f} 年耐用年限；考慮資金時間價值則約 {fmt_years(m.get('discounted_payback'))}。"
        return f"一般回收期 {fmt_years(v)}／折現回收期 {fmt_years(m.get('discounted_payback'))}，耐用年限 {life:.0f} 年。"
    if metric_id == "dscr":
        if v is None:
            return "目前沒有需要償還的貸款。"
        status = "還款能力充足" if v >= 1.25 else ("剛好付得起，緩衝不多" if v >= 1.0 else "賺的錢不夠付貸款")
        if simple:
            return f"DSCR 就是「賺的錢夠不夠付貸款」：{fmt_ratio(v)} 代表每要還 1 元，手上有 {v:.2f} 元可以付，{status}。"
        if mid:
            return f"DSCR（償債保障倍數）{fmt_ratio(v)}，銀行通常希望至少 1.25；{status}。"
        return f"DSCR {fmt_ratio(v)}（貸款期間最低年度，門檻 1.25）；悲觀情境 {fmt_ratio(result['scenarios']['pessimistic']['metrics'].get('dscr'))}。"
    if metric_id == "monthly_cost":
        per = d["cost_per_person"]
        if simple:
            return f"每個月要多付 {fmt_money(v)}，已經包含勞健保、勞退等老闆要負擔的費用。"
        return f"每人月成本 {fmt_money(per)}（月薪 × 1.2 雇主負擔），合計每月 {fmt_money(v)}。"
    if metric_id == "breakeven_revenue":
        exp = d["expected_revenue_per_person"]
        if simple:
            return f"每位新人每個月至少要帶來 {fmt_money(v)} 的生意才不會虧；您預估是 {fmt_money(exp)}。"
        return f"每人每月損益兩平營收 {fmt_money(v)}（月成本 ÷ 毛利率），預估值 {fmt_money(exp)}，{'高於' if exp >= v else '低於'}兩平點。"
    if metric_id == "runway_months":
        if v is None:
            return "未來 24 個月內，現金都不會低於安全水位（3 個月固定支出）。"
        return f"約 {fmt_months(v)}後，現金會低於安全水位（3 個月固定支出），要提早準備資金。"
    if metric_id == "one_year_net":
        start = d["contribution_start_month"]
        if simple:
            return (f"第一年算下來會多賺 {fmt_money(v)}。" if v >= 0 else
                    f"新人前幾個月還在學習，第一年算下來會先少賺 {fmt_money(-v)}，第 {start} 個月起開始有貢獻。")
        return f"第一年增量毛利扣除人事成本為 {fmt_money(v)}；新人自第 {start} 個月起貢獻，之後每月淨效益 {fmt_money(d['steady_monthly_net'])}。"
    if metric_id == "monthly_payment":
        if simple:
            return f"每個月要還銀行約 {fmt_money(v)}，共 {d['years']:.0f} 年。"
        return f"本息平均攤還，年利率 {fmt_pct(d['rate'])}、{d['years']:.0f} 年，每月 {fmt_money(v)}。"
    if metric_id == "total_interest":
        if simple:
            return f"借這筆錢總共要多付 {fmt_money(v)} 的利息。"
        return f"總利息 {fmt_money(v)}，約為借款金額的 {fmt_pct(v / d['amount'])}。"
    if metric_id == "min_cash":
        safety = base["cash"]["safety_level"]
        ok = v >= safety
        if simple:
            return f"未來 24 個月，戶頭最少時還有 {fmt_money(v)}，{'還在安全範圍' if ok else '低於建議保留的金額'}（建議至少保留 {fmt_money(safety)}）。"
        return f"24 個月最低現金 {fmt_money(v)}，安全水位 {fmt_money(safety)}（3 個月固定支出），{'高於' if ok else '低於'}安全水位。"
    return ""


def metric_explanations(result: Dict[str, Any], lit: Lit) -> List[Dict[str, str]]:
    return [{"metric_id": mid, "plain_text": _metric_text(mid, result, lit)} for mid in result["main_metrics"]]


# ---------------------------------------------------------------------------
# 三情境說明
# ---------------------------------------------------------------------------
def scenario_notes(result: Dict[str, Any]) -> Dict[str, str]:
    kind = result["kind"]
    prefix = {
        "optimistic": "營收比預期多 15%、成本少 5%",
        "base": "依照您提供的假設",
        "pessimistic": "營收少 20%、成本多 10%、營收晚 6 個月到位、利率加 1%",
    }
    notes = {}
    for name, res in result["scenarios"].items():
        m = res["metrics"]
        if kind == "financing":
            body = f"DSCR {fmt_ratio(m['dscr'])}、最低現金 {fmt_money(m['min_cash'])}"
        elif kind == "hiring":
            body = f"第一年淨效益 {fmt_money(m['one_year_net'])}、最低現金 {fmt_money(m['min_cash'])}"
        else:
            body = f"NPV {fmt_money(m['npv'])}" + (f"、DSCR {fmt_ratio(m['dscr'])}" if m.get("dscr") is not None else "")
        notes[name] = f"{prefix[name]}：{body}。"
    return notes


# ---------------------------------------------------------------------------
# 財務策略
# ---------------------------------------------------------------------------
def strategies(result: Dict[str, Any]) -> List[Dict[str, str]]:
    kind = result["kind"]
    base = result["base"]
    m, cash = base["metrics"], base["cash"]
    pess = result["scenarios"]["pessimistic"]
    out: List[Dict[str, str]] = []

    term = result.get("loan_term_suggestion")
    if term:
        out.append({
            "title": f"把還款年限拉長到 {term['years']} 年",
            "detail": f"悲觀情境下 DSCR 可由 {fmt_ratio(term['current_dscr_pess'])} 提升到 {fmt_ratio(term['dscr_pess'])}，"
                      f"每月還款降為約 {fmt_money(term['monthly_payment'])}。",
        })

    cmp = result.get("comparison")
    if cmp:
        s, l = cmp["short"], cmp["long"]
        out.append({
            "title": "短期週轉 vs. 長期貸款" if cmp["recommend"] == "short" else "選擇中長期貸款",
            "detail": f"{cmp['reason']}（短期月付 {fmt_money(s['monthly_payment'])}、DSCR {fmt_ratio(s['dscr'])}；"
                      f"{l['years']:.0f} 年期月付 {fmt_money(l['monthly_payment'])}、DSCR {fmt_ratio(l['dscr'])}）",
        })

    if "credit_guarantee_loan" in result.get("products", []):
        out.append({
            "title": "搭配信用保證",
            "detail": f"悲觀情境 DSCR 約 {fmt_ratio(pess['metrics'].get('dscr'))}，搭配信用保證可提高核貸機會，降低擔保品壓力。",
        })

    if kind == "hiring":
        out.append({
            "title": "設定新人的業績門檻",
            "detail": f"每位新人每月至少要帶來 {fmt_money(m['breakeven_revenue'])} 營收才打平，建議在試用期就以此追蹤。",
        })

    safety = cash["safety_level"]
    pess_min = pess["cash"]["min_cash"]
    if cash["first_below_month"] is not None or pess_min < safety * 1.1:
        out.append({
            "title": "守住現金安全水位",
            "detail": f"建議帳上至少保留 {fmt_money(safety)}（3 個月固定支出）；悲觀情境最低現金約 {fmt_money(pess_min)}，可先申請備用週轉額度。",
        })

    rows = result["sensitivity"]["rows"]
    if rows and rows[0]["impact"] > 0:
        top = rows[0]
        target_name = metric_name(result["sensitivity"]["target"])
        out.append({
            "title": f"最需要盯緊的是「{top['variable']}」",
            "detail": f"這個數字變動 20%，{target_name}會變動約 {fmt_metric(result['sensitivity']['target'], top['impact'])}，影響最大。",
        })

    defaults = result["credibility"]["default_fields"]
    if defaults:
        out.append({
            "title": "補齊關鍵數字",
            "detail": f"有 {len(defaults)} 項使用系統預設值（{'、'.join(defaults[:3])}），補上實際數字可讓結果更準確。",
        })
    return out[:4]


# ---------------------------------------------------------------------------
# 產品推薦理由
# ---------------------------------------------------------------------------
class _SafeDict(dict):
    def __missing__(self, key):
        return "—"


def product_reasons(result: Dict[str, Any], products: Dict[str, Dict[str, Any]]) -> List[Dict[str, str]]:
    base = result["base"]
    params = result["params"]
    values = _SafeDict(
        life=f"{params.get('life_years', 0):.0f}" if params.get("life_years") else "—",
        dscr_pess=fmt_ratio(result["scenarios"]["pessimistic"]["metrics"].get("dscr")),
        monthly_cost=fmt_money(base["metrics"].get("monthly_cost")),
    )
    cmp = result.get("comparison")
    if cmp:
        values["years"] = f"{cmp['long']['years']:.0f}"
        values["payment"] = fmt_money(cmp["long"]["monthly_payment"])
    elif result["kind"] == "financing":
        values["years"] = f"{params['years']:.0f}"
        values["payment"] = fmt_money(base["metrics"]["monthly_payment"])
    out = []
    for pid in result.get("products", []):
        tpl = products.get(pid, {}).get("fit_reason_template", "")
        out.append({"product_id": pid, "reason": tpl.format_map(values)})
    return out


def build_report(result: Dict[str, Any], lit: Lit, products: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """組出與 LLM 報告相同結構的規則式報告。"""
    return {
        "headline": headline(result),
        "overall_light": result["overall_light"],
        "metric_explanations": metric_explanations(result, lit),
        "scenario_notes": scenario_notes(result),
        "strategies": strategies(result),
        "product_reasons": product_reasons(result, products),
        "source": "template",
    }


FORMULAS = {
    "npv": "NPV = Σ CFₜ ÷ (1 + 8%)ᵗ，CF₀ = −投資金額；CFₜ = EBITₜ × (1 − 20%) + 折舊，EBITₜ = 增量營收ₜ × 毛利率 − 新增固定成本 − 折舊",
    "irr": "IRR：使 NPV = 0 的折現率",
    "payback": "回收期：累積現金流由負轉正的年數（年內線性內插）",
    "dscr": "DSCR = (現有營業現金流 + EBITDA 增量) ÷ (現有年還款 + 新貸款年還本付息)；現有營業現金流 = 年營收 × 產業淨利率",
    "monthly_cost": "每月新增成本 = 人數 × 月薪 × 1.2",
    "breakeven_revenue": "每人每月損益兩平營收 = 每人月成本 ÷ 毛利率",
    "runway_months": "逐月模擬：期末現金 = 期初現金 + 現有月營業現金流 − 現有月還款 − 新增人事成本 + 新增毛利；找出跌破 3 個月固定支出的月份",
    "one_year_net": "一年淨效益 = 12 個月增量毛利 − 12 個月新增人事成本",
    "monthly_payment": "本息平均攤還：P × r ÷ (1 − (1 + r)⁻ⁿ)，r = 年利率 ÷ 12，n = 年限 × 12",
    "total_interest": "總利息 = Σ 每期利息（每期利息 = 期初餘額 × 月利率）",
    "min_cash": "未來 24 個月每月期末現金的最小值",
}
