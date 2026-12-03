"""同業 Benchmark（合成示意資料）：樣本百分位、企業相對位置、維持現況／執行投資的情境預測。

資料：data/benchmark/manufacturing_mock.json（scripts/generate_benchmark_mock.py 以 seed 42 產生）。
規則：
- 百分位一律由實際樣本計算（線性內插），不使用目標分布、不交給 LLM。
- 「原始百分位」與「風險解讀」分開：負債比率、現金轉換週期越高風險越高；產能利用率過高（> 90%）代表產能吃緊。
- 營收成長的驅動：融資 → 設備／產能 → 增量訂單與產出 → 營收；融資金額本身不當作營收驅動。
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.common import DEFAULTS, annual_ramp
from engine.scenarios import SCENARIOS

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "benchmark" / "manufacturing_mock.json"
DISCLAIMER = "本同業比較使用合成示意資料，非華南銀行內部資料或實際產業排名。"
COVERED_INDUSTRIES = {"金屬製品／機械零件製造"}

# metric → (名稱, 單位, 風險方向)：higher＝越高越好、lower＝越低越好、band＝在區間內最好
METRICS: Dict[str, tuple] = {
    "revenue_growth": ("營收成長率", "%", "higher"),
    "gross_margin": ("毛利率", "%", "higher"),
    "operating_margin": ("營業利益率", "%", "higher"),
    "roa": ("資產報酬率 ROA", "%", "higher"),
    "roe": ("股東權益報酬率 ROE", "%", "higher"),
    "dscr": ("償債能力 DSCR", "倍", "higher"),
    "current_ratio": ("流動比率", "倍", "higher"),
    "debt_ratio": ("負債比率", "%", "lower"),
    "capacity_utilization": ("產能利用率", "%", "band"),
    "ccc_days": ("現金轉換週期", "天", "lower"),
}


@lru_cache(maxsize=1)
def load(path: str = str(DATA_FILE)) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def firm_metrics(year_rows: Dict[str, Dict[str, float]], year: str) -> Dict[str, Optional[float]]:
    """由一致的財報科目計算一家企業某年度的指標（樣本與使用者用同一套公式）。"""
    r = year_rows[year]
    prev = year_rows.get(str(int(year) - 1))
    rev = r["revenue"]
    cogs = r.get("cogs")
    out: Dict[str, Optional[float]] = {
        "revenue_growth": (rev / prev["revenue"] - 1) if prev else None,
        "gross_margin": r["gross_profit"] / rev if rev else None,
        "operating_margin": r["operating_income"] / rev if rev else None,
        "roa": r["net_income"] / r["total_assets"] if r.get("total_assets") else None,
        "roe": r["net_income"] / r["total_equity"] if r.get("total_equity", 0) > 0 else None,
        "dscr": (r["operating_income"] + r["depreciation"]) / r["debt_service"] if r.get("debt_service") else None,
        "current_ratio": r["current_assets"] / r["current_liabilities"] if r.get("current_liabilities") else None,
        "debt_ratio": r["total_liabilities"] / r["total_assets"] if r.get("total_assets") else None,
        "capacity_utilization": r.get("capacity_utilization"),
        "ccc_days": None,
    }
    if cogs and rev:
        out["ccc_days"] = (r["accounts_receivable"] / rev * 365 + r["inventory"] / cogs * 365
                           - r["accounts_payable"] / cogs * 365)
    return out


def percentile(values: List[float], q: float) -> float:
    """線性內插百分位（與 numpy 預設相同）。"""
    v = sorted(values)
    if not v:
        raise ValueError("沒有樣本")
    pos = (len(v) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def rank_percent(values: List[float], x: float) -> float:
    """x 在樣本中的百分位等級（0–100，小於 x 的比例＋等於 x 的一半）。"""
    below = sum(1 for v in values if v < x)
    equal = sum(1 for v in values if v == x)
    return 100 * (below + equal / 2) / len(values)


def sample(metric: str, year: str = "2025", data: Optional[Dict[str, Any]] = None) -> List[float]:
    data = data or load()
    out = []
    for f in data["firms"]:
        v = firm_metrics(f["years"], year).get(metric)
        if v is not None:
            out.append(v)
    return out


def sample_percentiles(metric: str, year: str = "2025", data: Optional[Dict[str, Any]] = None) -> Dict[str, float]:
    vals = sample(metric, year, data)
    return {f"p{int(q * 100)}": percentile(vals, q) for q in (0.25, 0.50, 0.75, 0.90)} | {"n": len(vals)}


def distribution_report(data: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """實際樣本百分位 vs 目標分布（生成資料的檢查用）。"""
    data = data or load()
    rows = []
    for m, t in data["metadata"]["target_distribution"].items():
        a = sample_percentiles(m, "2025", data)
        rows.append({"metric": m, "target": [t["p25"], t["p50"], t["p75"], t["p90"]],
                     "actual": [round(a["p25"], 4), round(a["p50"], 4), round(a["p75"], 4), round(a["p90"], 4)],
                     "abs_diff_p50": round(abs(a["p50"] - t["p50"]), 4), "n": a["n"]})
    return rows


def interpret(metric: str, rank: float, value: float) -> Dict[str, str]:
    """把原始百分位轉成風險解讀（不同指標方向不同）。"""
    direction = METRICS[metric][2]
    if direction == "band":
        if value > 0.90:
            return {"light": "yellow", "text": "產能接近滿載，擴產或外包需求高；但也代表交期與設備故障風險較高。"}
        if value < 0.60:
            return {"light": "yellow", "text": "產能利用率偏低，新增產能前應先確認訂單。"}
        return {"light": "green", "text": "產能利用率落在合理區間。"}
    good = rank if direction == "higher" else 100 - rank
    if good >= 50:
        return {"light": "green", "text": "優於模擬同業中位數。"}
    if good >= 25:
        return {"light": "yellow", "text": "低於模擬同業中位數，但在 P25 以上。"}
    return {"light": "red", "text": "落在模擬同業較弱的四分之一，需要留意。"}


def position(company: Dict[str, Optional[float]], year: str = "2025") -> List[Dict[str, Any]]:
    """企業各指標在模擬同業中的位置；企業沒有的指標標示資料不足（不當成 0）。"""
    data = load()
    out = []
    for m, (name, unit, direction) in METRICS.items():
        vals = sample(m, year, data)
        pct = {f"p{int(q * 100)}": percentile(vals, q) for q in (0.25, 0.50, 0.75)}
        v = company.get(m)
        row = {"metric": m, "name": name, "unit": unit, "direction": direction, "value": v, **pct, "n": len(vals)}
        if v is None:
            row.update(status="missing", rank=None, light="neutral", text="資料不足，暫不比較。")
        elif len(vals) < 30:
            row.update(status="locked", rank=None, light="neutral", text="可比較樣本不足，停用此指標。")
        else:
            rank = rank_percent(vals, v)
            row.update(status="ok", rank=rank, **interpret(m, rank, v))
        out.append(row)
    return out


def peer_revenue_index() -> Dict[str, Dict[str, float]]:
    """模擬同業營收指數（2023 = 100）的中位數與 P25–P75；2026–2028 以樣本 2024–2025 成長率百分位延伸（情境）。"""
    data = load()
    idx: Dict[str, List[float]] = {y: [] for y in ("2023", "2024", "2025")}
    growth: List[float] = []
    for f in data["firms"]:
        base = f["years"]["2023"]["revenue"]
        for y in idx:
            idx[y].append(f["years"][y]["revenue"] / base * 100)
        growth.append((f["years"]["2025"]["revenue"] / f["years"]["2023"]["revenue"]) ** 0.5 - 1)
    out = {y: {"p25": percentile(v, 0.25), "p50": percentile(v, 0.5), "p75": percentile(v, 0.75)} for y, v in idx.items()}
    g = {k: percentile(growth, q) for k, q in (("p25", 0.25), ("p50", 0.5), ("p75", 0.75))}
    for i, y in enumerate(("2026", "2027", "2028"), start=1):
        out[y] = {k: out["2025"][k] * (1 + g[k]) ** i for k in ("p25", "p50", "p75")}
    return out


def revenue_projection(history: Dict[str, float], delta_revenue: float, *, base_growth: Optional[float] = None,
                       capacity_revenue: Optional[float] = None) -> Dict[str, Any]:
    """維持現況與執行投資的營收情境（2026–2028）。

    增量營收來源：有完整產能資料時用 capacity_revenue（新增產能 × 稼動 × 售價，與需求取小值）；
    只有使用者填的增量營收時用 delta_revenue；兩者都有時以使用者填的為準，並做一致性檢查（不相加）。
    爬坡沿用 annual_ramp（第 1 年 60%）；樂觀／悲觀沿用 SCENARIOS 的營收倍數與延後月數。
    """
    years = sorted(history)
    last = history[years[-1]]
    if base_growth is None:
        if len(years) >= 2:
            base_growth = (last / history[years[0]]) ** (1 / (len(years) - 1)) - 1
        else:
            base_growth = 0.0
    check = None
    incr = delta_revenue
    if capacity_revenue is not None and delta_revenue:
        gap = capacity_revenue / delta_revenue - 1
        check = {"capacity_revenue": capacity_revenue, "user_revenue": delta_revenue, "gap": gap,
                 "ok": abs(gap) <= 0.2,
                 "text": ("產能推算與您填寫的新增營收一致。" if abs(gap) <= 0.2 else
                          f"依產能與訂單推算的新增營收比您填寫的{'高' if gap > 0 else '低'} {abs(gap):.0%}，請確認訂單或產能假設；報告以您填寫的數字為準，未重複加總。")}
    elif capacity_revenue is not None:
        incr = capacity_revenue
    status_quo, invest = {}, {}
    for i, y in enumerate(("2026", "2027", "2028"), start=1):
        sq = last * (1 + base_growth) ** i
        status_quo[y] = sq
        invest[y] = {name: sq + incr * adj.revenue_factor * annual_ramp(i, adj.ramp_delay_months)
                     for name, adj in SCENARIOS.items()}
    gain = {y: invest[y]["base"] - status_quo[y] for y in status_quo}
    return {"history": history, "base_growth": base_growth, "incremental_revenue": incr, "status_quo": status_quo,
            "invest": invest, "gain": gain,
            "gain_pct": {y: gain[y] / status_quo[y] if status_quo[y] else None for y in gain},
            "consistency": check, "ramp_first_year": DEFAULTS["ramp_first_year"]}


def applies(industry: Optional[str]) -> bool:
    return industry in COVERED_INDUSTRIES
