"""Phase 3 財務引擎：融資結構、資產取得四方案、租購交叉點、Benchmark、漸進式揭露、金融服務匹配。"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import benchmark, disclosure, services  # noqa: E402
from engine import financing_mix as fm  # noqa: E402
from engine.acquisition import acquisition_comparison, acquisition_decision, lease_vs_buy, premises_residual  # noqa: E402
from engine.common import annuity_payment, existing_operating_cash_flow  # noqa: E402


def mfg(**kw):
    base = dict(capex=7_000_000, temporary_wc=3_000_000, cash=6_000_000, monthly_fixed_cost=1_500_000,
                existing_ocf=existing_operating_cash_flow(40_000_000, 0.07), existing_monthly_payment=100_000,
                delta_revenue=12_000_000, gross_margin=0.25, delta_fixed=500_000, short_rate=0.03, long_rate=0.035,
                long_years=5, own_funds=2_000_000, recovery_months=6)
    base.update(kw)
    return fm.build_inputs(**base)


# ---------------------------------------------------------------- 融資結構
def test_pure_long_matches_annuity_and_identity():
    inp = mfg()
    p = fm.evaluate_plan(inp, own=0, short=0, long=10_000_000, key="long_only")
    assert p["monthly_payment_first"] == pytest.approx(annuity_payment(10_000_000, 0.035, 5), rel=1e-9)
    assert p["own"] + p["short"] + p["long"] == pytest.approx(inp["need"])
    assert p["feasible"]


def test_pure_short_flags_term_mismatch():
    p = fm.evaluate_plan(mfg(), own=0, short=10_000_000, long=0, short_months=12, short_repayment=fm.REPAY_AMORTIZE)
    assert not p["feasible"] and any("期限不匹配" in r for r in p["not_ok_reasons"])


def test_mix_integrates_both_schedules_and_bullet_is_interest_only():
    inp = mfg()
    p = fm.evaluate_plan(inp, own=0, short=3_000_000, long=7_000_000, short_repayment=fm.REPAY_BULLET)
    long_pay = annuity_payment(7_000_000, 0.035, 5)
    assert p["monthly_payment_first"] == pytest.approx(long_pay + 3_000_000 * 0.03 / 12)
    assert p["short_self_liquidating"] and p["maturity_risk"]["month"] == 6
    # 到期當月現金下降 = 本金（由現金流反推）
    assert p["balances"][5] < p["balances"][4]


def test_own_funds_cannot_exceed_cash_and_safety_breach_is_reported():
    inp = mfg()
    p = fm.evaluate_plan(inp, own=2_000_000, short=3_000_000, long=5_000_000)
    assert not p["feasible"] and p["min_month"] == 0      # 投入後只剩 400 萬 < 安全水位 450 萬
    assert fm.max_own_funds(inp) == pytest.approx(1_500_000)


def test_recommended_is_feasible_and_never_unsafe():
    r = fm.advise(mfg())
    best = r["recommended"]
    assert best and best["feasible"] and best["min_cash"] >= best["safety"]
    assert best["short"] <= mfg()["temporary_wc"] + 1                      # 不短借長用
    assert best["own"] + best["short"] + best["long"] == pytest.approx(mfg()["need"])


def test_no_new_debt_and_defer_plans_exist():
    r = fm.advise(mfg(cash=20_000_000))
    keys = [p["key"] for p in r["plans"]]
    assert "self_fund" in keys and "defer" in keys
    defer = next(p for p in r["plans"] if p["key"] == "defer")
    assert defer["short"] == defer["long"] == 0 and defer["total_interest"] == 0


def test_all_plans_unsafe_gives_no_recommendation():
    r = fm.advise(mfg(cash=4_600_000, existing_ocf=300_000, delta_revenue=500_000, existing_monthly_payment=300_000))
    assert r["recommended"] is None and r["status"] == "none"
    assert any("暫緩融資" in t for t in r["direction"])


def test_zero_rate_has_no_interest():
    p = fm.evaluate_plan(mfg(short_rate=0.0, long_rate=0.0), own=0, short=0, long=10_000_000)
    assert p["total_interest"] == pytest.approx(0.0, abs=1e-6)


def test_no_existing_debt_vs_high_existing_debt():
    a = fm.evaluate_plan(mfg(existing_monthly_payment=0), own=0, short=0, long=10_000_000)
    b = fm.evaluate_plan(mfg(existing_monthly_payment=300_000), own=0, short=0, long=10_000_000)
    assert a["dscr"] > b["dscr"]


def test_borrowing_more_than_need_is_rejected():
    p = fm.evaluate_plan(mfg(), own=0, short=0, long=12_000_000)
    assert not p["feasible"] and any("超過需求" in r for r in p["not_ok_reasons"])


def test_short_bullet_maturity_gap_detected():
    inp = mfg(cash=4_700_000, recovery_months=12, existing_ocf=1_200_000)
    p = fm.evaluate_plan(inp, own=0, short=3_000_000, long=7_000_000, short_months=3, short_repayment=fm.REPAY_BULLET)
    assert p["maturity_risk"] and not p["maturity_risk"]["ok"]


def test_reverse_rate_none_when_already_infeasible():
    inp = mfg(cash=4_600_000, existing_ocf=300_000, delta_revenue=500_000, existing_monthly_payment=300_000)
    plan = fm.evaluate_plan(inp, own=0, short=0, long=10_000_000)
    assert fm.reverse(inp, plan)["max_rate_add"] is None


def test_missing_data_gives_conditional_status():
    r = fm.advise(mfg(own_funds=None, recovery_months=None))
    assert r["status"] in ("conditional", "none") and "recovery_months" in r["missing"]
    assert any("12 個月" in a for a in r["assumptions"])


def test_reverse_values_are_consistent():
    inp = mfg()
    best = fm.advise(inp)["recommended"]
    rev = fm.reverse(inp, best)
    assert rev["max_borrowing"] >= best["short"] + best["long"] - 1e4
    assert rev["min_revenue"] is not None and rev["min_revenue"] <= inp["delta_revenue"]
    assert "理論承受能力" in rev["note"]


def test_pessimistic_is_worse_than_base():
    inp = mfg()
    base = fm.evaluate_plan(inp, own=0, short=0, long=10_000_000)
    pess = fm.pessimistic(inp, base)
    assert pess["dscr"] < base["dscr"] and pess["min_cash"] <= base["min_cash"]


# ---------------------------------------------------------------- 資產取得
def studio(**kw):
    base = dict(price=300_000, months=36, discount_rate=0.08, salvage=60_000, loan_amount=240_000, loan_rate=0.035,
                loan_years=3, lease={"monthly": 8000, "months": 36, "deposit": 16000}, monthly_revenue=25_000,
                gross_margin=0.95, monthly_extra_cost=5_000, start_cash=800_000,
                monthly_base_flow=existing_operating_cash_flow(3_000_000, 0.15) / 12, safety_level=360_000)
    base.update(kw)
    return acquisition_decision(**base)


def opt(d, key):
    return next(o for o in d["options"] if o["key"] == key)


def test_four_options_and_no_double_counting():
    d = studio()
    assert [o["key"] for o in d["options"]] == ["cash", "loan", "lease", "defer"]
    loan = opt(d, "loan")
    pay = annuity_payment(240_000, 0.035, 3)
    # 貸款方案的累計成本 = 自備款 + 本息 − 殘值，不會同時計入完整資產價格
    assert loan["cumulative_cost"] == pytest.approx(60_000 + pay * 36 - 60_000, rel=1e-6)
    # 專案 NPV（不含融資）現金與貸款相同
    assert opt(d, "cash")["project_npv"] == pytest.approx(loan["project_npv"])


def test_lease_deposit_refund_and_rent():
    d = studio()
    lease = opt(d, "lease")
    assert lease["cumulative_cost"] == pytest.approx(16_000 + 8000 * 36 - 16_000)


def test_defer_has_zero_cost_but_opportunity_cost():
    d = studio()
    defer = opt(d, "defer")
    assert defer["pv_cost"] == 0 and defer["opportunity_cost"] > 0 and defer["incremental_revenue"] == 0


def test_defer_recommended_when_unprofitable():
    d = studio(monthly_revenue=2_000)
    assert d["recommend"] == "defer"


def test_lease_term_shorter_than_horizon_renews():
    d = studio(lease={"monthly": 8000, "months": 12, "deposit": 0, "end": "續租到設備使用期滿"})
    assert opt(d, "lease")["complete"] and any("續租" in n for n in opt(d, "lease")["notes"])


def test_loan_longer_than_horizon_keeps_remaining_obligation():
    d = studio(loan_years=5)
    loan = opt(d, "loan")
    assert loan["residual_debt"] > 0 and any("剩餘義務" in n for n in loan["notes"])


def test_lease_missing_data_shows_placeholder():
    d = studio(lease=None)
    lease = opt(d, "lease")
    assert lease["complete"] is False and "補充每月租金與租期" in lease["notes"][0]


def test_discounting():
    d0 = studio(discount_rate=0.0)
    assert opt(d0, "cash")["pv_cost"] == pytest.approx(opt(d0, "cash")["cumulative_cost"])
    # 現金購買：期初付款不折現、期末殘值折現後變小 → 折現成本高於 0% 時
    expect = 300_000 - 60_000 / 1.08 ** 3
    assert opt(studio(), "cash")["pv_cost"] == pytest.approx(expect, rel=1e-9)
    assert opt(studio(), "cash")["pv_cost"] > opt(d0, "cash")["pv_cost"]


def test_crossover_and_max_rent():
    lv = lease_vs_buy(price=300_000, salvage=60_000, life_months=36, discount_rate=0.08, monthly_rent=8000, deposit=16000)
    assert lv["crossover_month"] is not None and 1 <= lv["crossover_month"] <= 36
    # 最高可接受租金 = 用滿 36 個月時租賃與購買成本相同
    lv2 = lease_vs_buy(price=300_000, salvage=60_000, life_months=36, discount_rate=0.08,
                       monthly_rent=lv["max_monthly_rent"], deposit=16000)
    last = lv2["curve"][35]
    assert last["buy"] == pytest.approx(last["lease"], rel=1e-6)


def test_equipment_vs_premises_residual():
    assert premises_residual(6_000_000, 4_000_000, 120) == pytest.approx(6_000_000 + 4_000_000 * (1 - 10 / 40))
    prem = acquisition_decision(asset_type="premises", price=10_000_000, months=120, discount_rate=0.08, salvage=None,
                                land_price=6_000_000, building_price=4_000_000, loan_amount=7_000_000, loan_years=20,
                                start_cash=12_000_000, safety_level=360_000)
    cash = opt(prem, "cash")
    assert cash["cumulative_cost"] == pytest.approx(10_000_000 - 9_000_000)   # 期末價值沒有被當成 0
    assert opt(prem, "loan")["residual_debt"] > 0                            # 20 年貸款在 10 年時仍有餘額


def test_old_acquisition_api_unchanged():
    out = acquisition_comparison(3_000_000, 5, 0.08, loan_amount=2_400_000)
    assert [o["key"] for o in out["options"]] == ["cash", "loan"] and "advice" in out


# ---------------------------------------------------------------- Benchmark
def test_generator_reproducible(tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import generate_benchmark_mock as gen
    a, b = gen.generate(42), gen.generate(42)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    stored = json.loads(Path(benchmark.DATA_FILE).read_text(encoding="utf-8"))
    assert stored["firms"][0] == json.loads(json.dumps(a["firms"][0]))


def test_metadata_and_no_real_names():
    d = benchmark.load()
    md = d["metadata"]
    assert md["synthetic"] is True and md["source"] == "synthetic_demo_data" and md["sample_size"] == 100
    assert md["random_seed"] == 42 and md["historical_years"] == [2023, 2024, 2025]
    assert all(f["name"].startswith("模擬企業") for f in d["firms"])
    revs = [f["years"]["2025"]["revenue"] for f in d["firms"]]
    assert min(revs) >= 30_000_000 and max(revs) <= 100_000_000


def test_metrics_are_derived_consistently():
    f = benchmark.load()["firms"][0]["years"]["2025"]
    m = benchmark.firm_metrics(benchmark.load()["firms"][0]["years"], "2025")
    assert m["operating_margin"] == pytest.approx(f["operating_income"] / f["revenue"])
    assert f["operating_income"] == pytest.approx(f["gross_profit"] - f["operating_expense"], abs=2)
    assert f["total_assets"] == pytest.approx(f["total_liabilities"] + f["total_equity"], abs=2)


def test_percentiles_from_sample():
    vals = [1, 2, 3, 4, 5]
    assert benchmark.percentile(vals, 0.5) == 3 and benchmark.percentile(vals, 0.25) == 2
    assert benchmark.rank_percent(vals, 3) == pytest.approx(50)
    p = benchmark.sample_percentiles("gross_margin")
    assert p["n"] == 100 and p["p25"] < p["p50"] < p["p75"]


def test_risk_direction_differs_by_metric():
    assert benchmark.interpret("debt_ratio", 90, 0.7)["light"] == "red"      # 負債比率高 → 風險高
    assert benchmark.interpret("gross_margin", 90, 0.3)["light"] == "green"
    assert benchmark.interpret("capacity_utilization", 99, 0.95)["light"] == "yellow"


def test_position_marks_missing_not_zero():
    rows = benchmark.position({"gross_margin": 0.25})
    gm = next(r for r in rows if r["metric"] == "gross_margin")
    roa = next(r for r in rows if r["metric"] == "roa")
    assert gm["status"] == "ok" and roa["status"] == "missing" and roa["rank"] is None


def test_projection_does_not_double_count_capacity_and_user_revenue():
    p = benchmark.revenue_projection({"2023": 34e6, "2024": 37e6, "2025": 40e6}, 12e6, capacity_revenue=20e6)
    assert p["incremental_revenue"] == 12e6 and p["consistency"]["ok"] is False
    assert p["invest"]["2026"]["base"] - p["status_quo"]["2026"] == pytest.approx(12e6 * 0.6)
    assert p["invest"]["2026"]["pessimistic"] < p["invest"]["2026"]["base"] < p["invest"]["2026"]["optimistic"]


# ---------------------------------------------------------------- 漸進式揭露
def test_disclosure_missing_and_unlock():
    v = {"capex": 7e6, "permanent_wc": 0, "temporary_wc": 3e6, "cash_balance": 6e6, "monthly_debt_service": 1e5}
    st = disclosure.status("mix", v)
    assert not st["complete"] and set(st["missing"]) == {"recovery_months", "own_funds"}
    v.update(recovery_months=6, own_funds=2e6)
    assert disclosure.status("mix", v)["complete"]
    cards = disclosure.evaluate_all(v, compute={"mix": lambda: "x", "ccc": lambda: "should-not-run"})
    assert next(c for c in cards if c["id"] == "mix")["result"] == "x"
    assert "result" not in next(c for c in cards if c["id"] == "ccc")         # 資料不完整就不產生結果


def test_disclosure_trend_requires_positive_finite_history():
    for history in ({"2023": 0, "2024": 10}, {"2023": -1, "2024": 10},
                    {"2023": float("nan"), "2024": 10}, {"2023": float("inf"), "2024": 10},
                    {"2023": 10}):
        assert not disclosure.status("trend", {"fs_history_3y": history})["complete"]
    assert disclosure.status("trend", {"fs_history_3y": {"2023": 10, "2024": 12}})["complete"]


def test_ccc_from_days_and_from_statements():
    assert disclosure.ccc({"receivable_days": 60, "inventory_days": 45, "payable_days": 50}, 1, 0.3)["ccc"] == 55
    r = disclosure.ccc({"accounts_receivable": 6_000_000, "inventory": 4_200_000, "accounts_payable": 3_000_000},
                       36_500_000, 0.3)
    assert r["dso"] == pytest.approx(60) and r["ccc"] == pytest.approx(r["dso"] + r["dio"] - r["dpo"])
    assert r["proxies"]                                                       # 以營收、銷貨成本代替時要揭露


# ---------------------------------------------------------------- 金融服務
def test_services_amounts_equal_recommended_plan():
    r = fm.advise(mfg())
    best = r["recommended"]
    m = services.match_financing(best, r["status"])
    amounts = {c["product_id"]: c["amount"] for c in m["cards"]}
    assert amounts.get("hn_working_capital") == best["short"] and amounts.get("hn_equipment_loan") == best["long"]
    assert all(c["official_url"].startswith("https://") for c in m["cards"])


def test_services_neutral_when_no_finance_needed():
    assert services.match_financing(None, "none")["cards"] == []
    d = studio(monthly_revenue=2_000)
    matched = services.match_acquisition(d)
    assert matched["stance"] == "defer" and matched["cards"] == []
    assert matched["plans"][0]["key"] == "defer" and not matched["plans"][0]["can_book"]


def test_acquisition_services_return_recommendation_and_second_feasible_option():
    d = studio()
    matched = services.match_acquisition(d)
    recommended, alternative = matched["plans"]
    feasible = sorted((o for o in d["options"] if o["key"] != "defer" and o.get("complete")
                       and not o["below_safety"] and o["project_npv"] > 0), key=lambda o: o["pv_cost"])
    expected_alternative = next(o for o in feasible if o["key"] != d["recommend"])

    assert recommended["key"] == d["recommend"] and recommended["is_system_recommendation"]
    assert alternative["key"] == expected_alternative["key"] and not alternative["is_system_recommendation"]
    for plan in (recommended, alternative):
        source = opt(d, plan["key"])
        assert plan["upfront"] == source["upfront"]
        assert plan["monthly_payment"] == source["monthly_payment"]
        assert plan["pv_cost"] == source["pv_cost"]
        assert plan["min_cash"] == source["min_cash"]


def test_acquisition_services_do_not_invent_an_unavailable_alternative():
    d = studio(start_cash=380_000)  # 只有租賃不會低於安全水位
    matched = services.match_acquisition(d)
    recommended, alternative = matched["plans"]
    assert recommended["key"] == "lease"
    assert alternative["key"] == "no_alternative" and not alternative["available"]
    assert all(alternative[k] is None for k in ("upfront", "monthly_payment", "pv_cost", "min_cash"))
    assert not alternative["can_book"] and "安全水位" in alternative["summary_reason"]


def test_leasing_card_has_no_quote():
    s = services.load_services()["hn_leasing"]
    assert "不同法人" in s["provider"] and s["verification_status"] == "provider_verified_terms_unverified"


def test_user_term_preference_is_respected_then_relaxed_only_if_needed():
    best = fm.advise(mfg(long_years=5))["recommended"]
    assert best["long_years"] == 5 and not best.get("term_relaxed")
    # 1 年期長期借款不可行時，才放寬到其他年限並說明
    r = fm.advise(mfg(long_years=1, existing_ocf=1_500_000))
    if r["recommended"] is not None and r["recommended"]["long"] > 0:
        assert r["recommended"]["long_years"] != 1 and "已改用" in r["recommended"]["term_relaxed"]


def test_ranking_prefers_cash_cushion_over_draining_to_safety_line():
    inp = mfg(own_funds=None, recovery_months=None, existing_ocf=existing_operating_cash_flow(40_000_000, 0.07))
    best = fm.advise(inp)["recommended"]
    assert best["min_cash"] >= best["safety"] * 1.2 or (best["dscr"] or 0) >= 1.25
