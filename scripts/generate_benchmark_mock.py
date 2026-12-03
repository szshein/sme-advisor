"""產生同業 Benchmark 合成示意資料：100 家虛構台灣金屬製品／機械零件製造企業，2023–2025 年。

執行：python scripts/generate_benchmark_mock.py   （固定 random seed = 42，結果可重現）
輸出：data/benchmark/manufacturing_mock.json

這不是實際產業統計。生成方式（指標由一致的財報科目推導，而不是各自獨立抽樣）：
1. 抽樣「驅動因子」：2023 營收、各年成長率、毛利率、營業費用率、資產週轉率、負債比率、
   應收／存貨／應付天數、產能利用率、借款平均年限。各因子的邊際分布以目標百分位（P10/P25/P50/P75/P90）
   做分段線性反函數抽樣；毛利率與營業利益率、成長率與產能利用率以排序相關（Gaussian copula）連動。
2. 由驅動因子推導財報科目：營收、毛利、營業費用、營業利益、利息、淨利、資產、負債、權益、
   流動資產（現金＋應收＋存貨）、流動負債（應付＋短期借款＋其他）、折舊、還本付息。
3. 再由科目計算指標：營收成長率、毛利率、營業利益率、ROA、ROE、DSCR、流動比率、負債比率、
   產能利用率、現金轉換週期（DSO + DIO − DPO）。
4. 輸出實際樣本百分位與目標分布的差異（只用來檢查，engine/benchmark.py 一律從樣本重新計算百分位）。
"""
from __future__ import annotations

import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "benchmark" / "manufacturing_mock.json"
SEED = 42
N = 100
YEARS = [2023, 2024, 2025]
FORECAST_YEARS = [2026, 2027, 2028]
TAX = 0.20
RATE = 0.03

# 目標分布（合成資料生成目標，不是實際產業統計）
TARGETS = {
    "revenue_growth": (0.01, 0.05, 0.09, 0.15),
    "gross_margin": (0.17, 0.23, 0.29, 0.35),
    "operating_margin": (0.03, 0.07, 0.11, 0.15),
    "roa": (0.02, 0.05, 0.08, 0.12),
    "roe": (0.04, 0.09, 0.14, 0.20),
    "dscr": (1.0, 1.4, 1.9, 2.5),
    "current_ratio": (1.0, 1.4, 1.8, 2.3),
    "debt_ratio": (0.35, 0.48, 0.60, 0.72),
    "capacity_utilization": (0.60, 0.73, 0.84, 0.92),
    "ccc_days": (35, 55, 80, 105),
}


def _z_quantile(p: float) -> float:
    """標準常態分位數（Acklam 近似），用於 copula。"""
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02,
         -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01,
         -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00,
         4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    pl = 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - pl:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _phi(z: float) -> float:
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _inv(u: float, p25: float, p50: float, p75: float, p90: float, lo: float, hi: float) -> float:
    """以目標百分位做分段線性反函數；P10 以 P25 − (P50 − P25) × 0.9 推估，兩端以 lo／hi 截斷。"""
    p10 = p25 - (p50 - p25) * 0.9
    pts = [(0.0, lo), (0.10, p10), (0.25, p25), (0.50, p50), (0.75, p75), (0.90, p90), (1.0, hi)]
    for (u0, v0), (u1, v1) in zip(pts, pts[1:]):
        if u <= u1:
            return v0 + (v1 - v0) * (u - u0) / (u1 - u0)
    return hi


def _corr_u(rng: random.Random, base_z: float, rho: float) -> float:
    """與 base_z 相關係數約 rho 的均勻分布值（Gaussian copula）。"""
    z = rho * base_z + math.sqrt(1 - rho * rho) * rng.gauss(0, 1)
    return min(max(_phi(z), 1e-6), 1 - 1e-6)


def generate(seed: int = SEED, n: int = N) -> dict:
    rng = random.Random(seed)
    firms = []
    for i in range(1, n + 1):
        z_profit = rng.gauss(0, 1)              # 獲利能力潛在因子
        z_growth = rng.gauss(0, 1)              # 成長潛在因子
        gm = _inv(_corr_u(rng, z_profit, 0.6), *TARGETS["gross_margin"], 0.10, 0.45)
        opm = _inv(_corr_u(rng, z_profit, 0.85), *TARGETS["operating_margin"], -0.02, 0.22)
        opm = min(opm, gm - 0.06)               # 營業費用率至少 6%
        turnover = _inv(rng.random(), 0.90, 1.10, 1.35, 1.60, 0.60, 2.1)   # 資產週轉率
        debt_ratio = _inv(rng.random(), *TARGETS["debt_ratio"], 0.15, 0.85)
        dso = _inv(rng.random(), 45, 60, 75, 90, 25, 120)
        dio = _inv(rng.random(), 30, 45, 65, 85, 10, 130)
        dpo = _inv(rng.random(), 35, 50, 62, 75, 20, 100)
        util = _inv(_corr_u(rng, z_growth, 0.5), *TARGETS["capacity_utilization"], 0.40, 0.98)
        debt_years = _inv(rng.random(), 3, 4, 5, 6, 2, 7.5)
        growth_firm = _inv(_corr_u(rng, z_growth, 0.8), *TARGETS["revenue_growth"], -0.10, 0.28)
        # 2025 營收落在 3,000 萬–1 億：先抽 2025，再依成長率回推 2023、2024
        rev25 = math.exp(rng.uniform(math.log(32e6), math.log(98e6)))
        g = {2024: growth_firm + rng.gauss(0, 0.012), 2025: growth_firm + rng.gauss(0, 0.012)}
        rev = {2025: rev25}
        rev[2024] = rev25 / (1 + g[2025])
        rev[2023] = rev[2024] / (1 + g[2024])
        years = {}
        for y in YEARS:
            r = rev[y]
            gm_y = min(max(gm + rng.gauss(0, 0.01), 0.08), 0.48)
            opm_y = min(opm + rng.gauss(0, 0.008), gm_y - 0.05)
            cogs = r * (1 - gm_y)
            gross = r - cogs
            opex = gross - r * opm_y
            op_income = gross - opex
            assets = r / turnover
            liabilities = assets * debt_ratio
            bearing = liabilities * 0.62                     # 有息負債約占負債 62%
            interest = bearing * RATE
            pretax = op_income - interest
            net = pretax * (1 - TAX) if pretax > 0 else pretax
            equity = assets - liabilities
            dep = assets * 0.05
            principal = bearing / debt_years
            ar = r * dso / 365
            inv = cogs * dio / 365
            ap = cogs * dpo / 365                             # 進貨額以銷貨成本近似
            short_debt = bearing * 0.38
            cash = assets * rng.uniform(0.05, 0.12)
            ca = cash + ar + inv
            other_cl = r * rng.uniform(0.02, 0.07)
            cl = ap + short_debt + other_cl
            years[str(y)] = {
                "revenue": round(r), "cogs": round(cogs), "gross_profit": round(gross), "operating_expense": round(opex),
                "operating_income": round(op_income), "interest_expense": round(interest), "net_income": round(net),
                "depreciation": round(dep), "total_assets": round(assets), "total_liabilities": round(liabilities),
                "total_equity": round(equity), "current_assets": round(ca), "current_liabilities": round(cl),
                "accounts_receivable": round(ar), "inventory": round(inv), "accounts_payable": round(ap),
                "debt_service": round(interest + principal), "capacity_utilization": round(min(max(util + rng.gauss(0, 0.02), 0.35), 0.99), 4),
            }
        firms.append({"id": f"SIM-{i:03d}", "name": f"模擬企業 {i:03d}", "years": years})
    return {
        "metadata": {
            "synthetic": True, "source": "synthetic_demo_data",
            "industry": "金屬製品／機械零件製造", "geography": "台灣（虛構）", "sample_size": n,
            "revenue_range": [30_000_000, 100_000_000], "random_seed": seed,
            "generation_method": "目標百分位分段線性反函數抽樣＋Gaussian copula 排序相關；指標由一致的財報科目推導",
            "data_version": "2026-12-03.v1", "historical_years": YEARS, "forecast_years": FORECAST_YEARS,
            "target_distribution": {k: {"p25": v[0], "p50": v[1], "p75": v[2], "p90": v[3]} for k, v in TARGETS.items()},
            "disclaimer": "本同業比較使用合成示意資料，非華南銀行內部資料或實際產業排名。",
        },
        "firms": firms,
    }


def main() -> None:
    import sys
    sys.path.insert(0, str(ROOT))
    data = generate()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    from engine.benchmark import distribution_report
    print(f"寫入 {OUT}（{len(data['firms'])} 家）")
    print("指標 | 目標 P25/P50/P75/P90 | 實際 P25/P50/P75/P90")
    for row in distribution_report(data):
        t, a = row["target"], row["actual"]
        print(f"{row['metric']} | {t} | {a}")


if __name__ == "__main__":
    main()
