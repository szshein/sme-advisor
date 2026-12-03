"""Phase 3 畫面驗收：三個新 Demo 報告頁（1440／768／390）、溢出、錯誤、巢狀 expander、互動重算。"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = __import__("os").environ.get("QA_BASE", "http://localhost:8503")
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
WIDTHS = [int(x) for x in (sys.argv[2] if len(sys.argv) > 2 else "1440,768,390").split(",")]
checks, issues = [], []


def ok(label, cond, note=""):
    checks.append((label, bool(cond), note))


def settle(page, ms=1200):
    page.wait_for_timeout(ms)
    for _ in range(80):
        if page.locator('[data-stale="true"]').count() == 0:
            break
        page.wait_for_timeout(500)


def audit(page, name, w):
    ov = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
    if ov > 2:
        issues.append(f"{name}@{w}: horizontal overflow {ov}px")
    n = page.locator('[data-testid="stException"]').count()
    if n:
        issues.append(f"{name}@{w}: exception " + page.locator('[data-testid="stException"]').first.inner_text()[:300])
    nested = page.evaluate("() => document.querySelectorAll('[data-testid=\"stExpander\"] [data-testid=\"stExpander\"]').length")
    if nested:
        issues.append(f"{name}@{w}: nested expander x{nested}")
    # 文字溢出：表格以外的元素寬度超過容器
    over = page.evaluate("""() => [...document.querySelectorAll('.p3-card-h, .hn-plan-trial, .p3-done, .warn')]
        .filter(e => e.scrollWidth > e.clientWidth + 2).length""")
    if over:
        issues.append(f"{name}@{w}: {over} element(s) with text overflow")


def shot(page, name, w):
    audit(page, name, w)
    h = page.evaluate("() => Math.max((document.querySelector('[data-testid=\"stMain\"]')||document.body).scrollHeight, document.body.scrollHeight)")
    page.set_viewport_size({"width": w, "height": min(max(h, 800), 16000)})
    page.wait_for_timeout(700)
    page.screenshot(path=str(OUT / f"p3_{name}_{w}.png"), full_page=True)
    page.set_viewport_size({"width": w, "height": 900})


def demo(page, i):
    prev = page.locator(".hn-meta").first.inner_text() if page.locator(".hn-meta").count() else ""
    t = page.locator(f".st-key-demo_report_{i} button").first
    if not t.is_visible():
        page.get_by_role("button", name="展示工具").first.click(); page.wait_for_timeout(900)
    t.click()
    for _ in range(40):
        settle(page, 800)
        if page.locator(".st-key-hn_notice").count() and page.locator(".hn-meta").count() and page.locator(".hn-meta").first.inner_text() != prev:
            break
    settle(page, 2500)


def text(page):
    return page.locator('[data-testid="stMain"]').inner_text()


with sync_playwright() as p:
    for w in WIDTHS:
        page = p.chromium.launch().new_context(viewport={"width": w, "height": 900}).new_page()
        page.goto(BASE); settle(page, 3500)
        W = f"@{w}"
        # 製造業：資料完整
        demo(page, 3)
        t = text(page)
        for s in ("推薦資金配置", "融資方案比較", "互動融資敏感度", "目前可提供的分析", "同業比較（合成示意資料）", "華南金融服務匹配"):
            ok(f"製造業完整：{s}{W}", s in t)
        ok(f"製造業完整：同業比較已解鎖{W}", "原始百分位" in t)
        ok(f"製造業完整：合成資料聲明{W}", "非華南銀行內部資料" in t)
        fin_ai = page.locator('[class*="st-key-p3_ai_run_financing_"] button').first
        ok(f"製造業完整：AI 解釋按鈕{W}", fin_ai.is_visible())
        ok(f"製造業完整：AI 未自動呼叫{W}", "只有按下按鈕時才會呼叫 AI" in t)
        shot(page, "mfg_full", w)
        # 互動敏感度：調整第一個拉桿，KPI 應改變
        before = page.locator(".st-key-p3_fin_whatif .kpi").first.inner_text()
        sl = page.locator('.st-key-p3_fin_whatif [role="slider"]').nth(4)   # 短期利率
        sl.focus(); [page.keyboard.press("ArrowRight") for _ in range(20)]; settle(page, 2000)
        after = page.locator(".st-key-p3_fin_whatif .kpi").first.inner_text()
        ok(f"製造業：敏感度拉桿重算{W}", before != after, f"{before} -> {after}")
        # 製造業：資料不完整
        demo(page, 4)
        t = text(page)
        ok(f"製造業不完整：條件式建議{W}", "條件式建議" in t)
        ok(f"製造業不完整：解鎖卡片{W}", page.locator('[class*="st-key-p3_card_"]').count() >= 5)
        ok(f"製造業不完整：模糊占位無數字{W}", all(not any(ch.isdigit() for ch in b.inner_text())
                                                for b in page.locator(".p3-blur").all()))
        shot(page, "mfg_partial", w)
        # 補充資料：開啟最佳配置卡片
        page.locator(".st-key-p3_open_mix button").click(); settle(page, 1500)
        ok(f"補充資料表單{W}", page.locator('[data-testid="stForm"]').count() > 0)
        shot(page, "mfg_partial_form", w)
        # 一人公司
        demo(page, 5)
        t = text(page)
        for s in ("現金購買", "貸款購買", "租賃", "暫緩投資", "推薦決策", "租購敏感度與成本交叉點", "華南金融服務匹配"):
            ok(f"一人公司：{s}{W}", s in t)
        acq_ai = page.locator('[class*="st-key-p3_ai_run_acquisition_"] button').first
        ok(f"一人公司：AI 解釋按鈕{W}", acq_ai.is_visible())
        ok(f"一人公司：AI 未自動呼叫{W}", "只有按下按鈕時才會呼叫 AI" in t)
        shot(page, "solo_equipment", w)
        page.get_by_text("營業場所／廠房", exact=True).click(); settle(page, 1500)
        ok(f"一人公司：營業場所表單{W}", page.get_by_text("營業場所／廠房條件").count() > 0)
        shot(page, "solo_premises_form", w)
        page.context.close()

for label, good, note in checks:
    if not good:
        print("FAIL", label, note)
print(f"CHECKS: {sum(c[1] for c in checks)}/{len(checks)} passed")
print("ISSUES:", issues or "none")
