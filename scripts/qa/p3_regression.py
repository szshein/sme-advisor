"""最終整合驗收：既有客戶／非既有客戶完整流程、三個 Demo 案例、What-if、進階分析、預約、返回修改、對話視窗、理專後台。
Usage: python qa_final.py SHOT_DIR
截圖命名：after_<頁面>_<寬度>.png
"""
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE = __import__("os").environ.get("QA_BASE", "http://localhost:8503")
OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
checks, issues = [], []
SHOT_WIDTHS = {1440, 390}


def ok(label, cond, note=""):
    checks.append((label, bool(cond), note))
    return cond


def settle(page, ms=1200):
    page.wait_for_timeout(ms)
    for _ in range(80):  # 等 Streamlit 這次執行結束：畫面上不再有上一輪殘留（data-stale）的元件
        if page.locator('[data-stale="true"]').count() == 0:
            break
        page.wait_for_timeout(500)
    for sel in ('[data-testid="stSpinner"]', '[data-testid="stStatusWidget"]'):
        try:
            page.wait_for_selector(sel, state="detached", timeout=40000)
        except Exception:
            pass


def wait_report(page):
    for _ in range(20):
        if page.locator('.hn-banner h1:has-text("財務分析建議報告")').count() and page.locator(".st-key-hn_notice").count():
            settle(page, 1200)  # 打字動畫結束、頁尾出現後再檢查
            return True
        settle(page, 1500)
    return False


def audit(page, name, width):
    ov = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
    if ov > 2:
        issues.append(f"{name}@{width}: horizontal overflow {ov}px")
    n = page.locator('[data-testid="stException"]').count()
    if n:
        issues.append(f"{name}@{width}: exception " + page.locator('[data-testid="stException"]').first.inner_text()[:300])


def shot(page, name, width):
    audit(page, name, width)
    if width not in SHOT_WIDTHS:
        return
    h = page.evaluate("""() => { const m = document.querySelector('[data-testid="stMain"]') || document.body;
        return Math.max(m.scrollHeight, document.body.scrollHeight); }""")
    page.set_viewport_size({"width": width, "height": min(max(h, 800), 12000)})
    page.wait_for_timeout(600)
    page.screenshot(path=str(OUT / f"after_{name}_{width}.png"), full_page=True)
    page.set_viewport_size({"width": width, "height": 900})
    page.wait_for_timeout(300)


def click(page, name, exact=False):
    page.get_by_role("button", name=name, exact=exact).first.click()
    settle(page)


def menu(page, key):
    settle(page, 800)
    target = page.locator(f".st-key-{key} button").first
    if not target.is_visible():
        page.get_by_role("button", name="展示工具").first.click(); page.wait_for_timeout(900)
    target.click(); settle(page, 2000)


def fill_required(page):
    """依畫面上的欄位逐一填入合理的示範值（不確定框不勾，除非欄位無法用數字回答），直到可以產生報告。"""
    for _ in range(4):
        # 沒有借款
        for radio in page.locator('[data-testid="stRadio"]').all():
            if "目前有借款嗎" in radio.inner_text() and not radio.locator("input:checked").count():
                radio.get_by_text("無", exact=True).click(); settle(page, 800)
        for sb in page.locator('[data-testid="stSelectbox"]').all():
            if "請選擇" in sb.inner_text() and sb.is_visible():
                inp = sb.locator("input").first
                if not inp.is_enabled():
                    continue
                sb.locator('[data-baseweb="select"] > div').first.click(); page.wait_for_timeout(600)
                opt = page.locator('[data-baseweb="popover"] li[role="option"], [role="listbox"] [role="option"]')
                if opt.count():
                    opt.first.click()
                else:
                    page.keyboard.press("ArrowDown"); page.keyboard.press("Enter")
                settle(page, 900)
        for box in page.locator('[data-testid="stNumberInput"]').all():
            inp = box.locator("input")
            if not inp.is_visible() or not inp.is_enabled() or inp.input_value() or inp.get_attribute("placeholder") == "元":
                continue  # 收合的「不會算？」計算機輸入框不是題目
            label = box.inner_text()
            if "不會算" in label:
                continue
            if "利率" in label:
                val = "3"
            elif "%" in label or "率" in label:
                val = "30"
            elif "人" in label and "營收" not in label:
                val = "2"
            elif "月" in label and ("幾" in label or "個月" in label) and "元" not in label:
                val = "3"
            elif "年" in label and ("幾年" in label or "（年）" in label):
                val = "5"
            else:
                val = "800000"
            inp.fill(val); inp.press("Tab"); settle(page, 600)
        if page.locator(".st-key-s3_run button").is_enabled():
            return True
    w = page.locator('[data-testid="stAlert"]:has-text("還有必填資料沒填")')
    issues.append("必填未完成：" + (w.first.inner_text()[:400] if w.count() else "?"))
    return False


def report_checks(page, tag, mfg=False):
    t = page.locator('[data-testid="stMain"]').inner_text()
    common = ("關鍵指標", "三情境比較", "未來 24 個月現金水位", "接下來，讓我們幫您", "貼心提醒")
    extra = (("推薦資金配置", "融資方案比較", "互動融資敏感度", "華南金融服務匹配") if mfg
             else ("如果……會怎樣？動手試試看", "適合您的華南方案"))
    for s in common + extra:
        ok(f"{tag}：{s}", s in t)
    ok(f"{tag}：名詞底線", page.locator(".hn-term").count() > 0)
    ok(f"{tag}：方案／服務卡", page.locator('[class*="st-key-plan_"], [class*="st-key-p3_svc_"]').count() > 0 or mfg)
    ok(f"{tag}：下載按鈕 2 個", page.locator('[data-testid="stDownloadButton"]').count() == 2)
    ok(f"{tag}：圖表", page.locator('[data-testid="stPlotlyChart"]').count() >= 3)
    if mfg:
        # 此流程可能推薦全額自有資金；此時調整利率不應改變結果。降低自有資金，
        # 讓引擎改以借款補足缺口，才能穩定驗證敏感度面板確實有重算。
        sl = page.locator('.st-key-p3_fin_whatif [role="slider"]').first
        before = page.locator(".st-key-p3_fin_whatif .kpi").first.inner_text()
        sl.focus()
        for _ in range(20):
            page.keyboard.press("ArrowLeft")
        settle(page, 2200)
        ok(f"{tag}：融資敏感度重算", page.locator(".st-key-p3_fin_whatif .kpi").first.inner_text() != before)
        return t
    before = page.locator(".hn-wi-table").first.inner_text()
    sl = page.locator('.st-key-whatif_panel [role="slider"]').first
    sl.focus()
    for _ in range(3):
        page.keyboard.press("ArrowLeft")
    settle(page, 2200)
    after = page.locator(".hn-wi-table").first.inner_text()
    ok(f"{tag}：What-if 拉桿重算", before != after)
    page.locator('.st-key-whatif_panel button:has-text("回到原本規劃")').first.click(); settle(page, 2000)
    ok(f"{tag}：What-if 回到原本規劃", page.locator(".hn-wi-table").first.inner_text() == before)
    return t


def run(p, width):
    ctx = p.chromium.launch().new_context(viewport={"width": width, "height": 900}, device_scale_factor=1)
    page = ctx.new_page()
    W = f"@{width}"

    # ===== A. 既有客戶：授權帶入 → 購買設備 → 公司背景 → 財務數據 → 報告 =====
    page.goto(BASE); settle(page, 3500)
    shot(page, "s0_welcome", width)
    page.locator(".st-key-entry_login button").click(); settle(page)
    shot(page, "s0_login_panel", width)
    page.get_by_role("button", name="選這間").first.click(); settle(page)
    page.get_by_text("我已了解上述內容").click(); settle(page, 600)
    click(page, "授權並帶入資料"); settle(page, 2500)
    ok("既有客戶：授權帶入" + W, page.get_by_text("已授權帶入").count() > 0)
    shot(page, "s0_logged_in", width)
    click(page, "確認使用資料，選擇諮詢項目")
    ok("既有客戶：進入諮詢項目" + W, page.locator('.hn-banner h1:has-text("選擇諮詢項目")').count() > 0)
    shot(page, "s1_category", width)
    page.locator('button:has-text("選擇")').nth(1).click(); settle(page)  # 購買設備
    click(page, "下一步：確認公司背景")
    ok("既有客戶：公司背景帶入 badge" + W, page.get_by_text("已由帳戶資料帶入").count() > 0)
    shot(page, "s2_company_customer", width)
    click(page, "確認資料，填寫財務數據"); settle(page, 2500)
    ok("既有客戶：財務數據帶入現金" + W, page.get_by_text("已由帳戶資料帶入").count() > 0)
    ok("必填未填時阻擋" + W, not page.locator(".st-key-s3_run button").is_enabled())
    shot(page, "s3_financials_empty", width)
    # 「不會算？」計算機
    page.get_by_text("不會算？看算法與要準備的資料").first.click(); settle(page)
    ins = page.locator('[data-testid="stExpanderDetails"] input')
    for i, v in enumerate(("2400000", "400000", "200000")):
        if i < ins.count():
            ins.nth(i).fill(v); ins.nth(i).press("Tab"); settle(page, 500)
    ok("計算機算出結果" + W, page.get_by_text("計算結果").count() > 0)
    shot(page, "s3_calculator", width)
    page.get_by_role("button", name=re.compile("^帶入 ")).first.click(); settle(page)
    # 補充財務數據開關：填一題 → 關 → 開，答案仍在
    tog = page.get_by_text(re.compile("顯示補充財務數據"))
    tog.click(); settle(page, 1500)
    shot(page, "s3_financials_extra_open", width)
    extra_inputs = page.locator('.st-key-fin_extra [data-testid="stNumberInput"] input')
    kept = None
    if extra_inputs.count():
        extra_inputs.first.fill("123456"); extra_inputs.first.press("Tab"); settle(page, 800)
        kept = extra_inputs.first.input_value()
        tog.click(); settle(page, 1200); tog.click(); settle(page, 1500)
        ok("補充財務數據關閉再打開答案仍在" + W,
           page.locator('.st-key-fin_extra [data-testid="stNumberInput"] input').first.input_value() == kept, kept)
        tog.click(); settle(page, 1000)
    ok("填寫必填後可產生報告" + W, fill_required(page))
    page.locator(".st-key-s3_run button").click(); settle(page, 3000)
    ok("既有客戶：產生報告" + W, wait_report(page))
    t = report_checks(page, "既有客戶報告" + W, mfg=True)   # 精準機械＝製造業＋設備貸款 → 製造業融資模組
    ok("既有客戶：近 12 個月存款（授權後才有）" + W, "近 12 個月存款餘額" in t)
    shot(page, "s5_report_customer", width)
    # 返回修改：資料保留
    click(page, "← 修改財務數據"); settle(page, 2500)
    ok("返回財務數據資料保留" + W, page.locator('.st-key-s3_run button').is_enabled())
    page.locator(".st-key-s3_run button").click(); settle(page, 3000)
    ok("重新產生報告" + W, wait_report(page))
    # 進階分析（製造業融資：逐項解鎖）
    page.locator(".st-key-p3_decline_ccc button").click(); settle(page, 1500)
    ok("逐項解鎖：暫時不提供" + W, page.get_by_text("您已選擇暫時不提供").count() > 0)
    page.locator(".st-key-p3_open_debt button").click(); settle(page, 1500)
    for fid, v in (("operating_income", "3200000"), ("depreciation", "900000")):
        loc = page.locator(f".st-key-p3_in_debt_{fid} input")
        if loc.count():
            loc.fill(v); loc.press("Tab"); page.wait_for_timeout(300)
    click(page, "儲存並重新計算"); settle(page, 2500)
    ok("逐項解鎖：償債能力已計算" + W, page.get_by_text("推薦配置第 1 年").count() > 0)
    shot(page, "s5_advanced", width)
    # 預約
    page.get_by_role("button", name="預約顧問", exact=True).first.click(); settle(page)
    shot(page, "s5_booking_form", width)
    form = page.locator('[data-testid="stForm"]').last
    form.get_by_label("聯絡人姓名").fill("測試聯絡人")
    form.get_by_label("聯絡電話").fill("0912345678")
    form.locator('[data-testid="stCheckbox"]').first.click()
    form.get_by_role("button", name="確認預約").click(); settle(page, 4000)
    ok("預約成功並顯示編號" + W, page.get_by_text("預約編號").count() > 0)
    # 浮動工具
    page.locator(".st-key-fab_ai_btn button").click(); settle(page)
    page.get_by_role("button", name="DSCR 是什麼？").click(); settle(page, 2500)
    ok("線上助理回答" + W, page.locator('[data-testid="stChatMessage"]').count() >= 3)
    shot(page, "assistant_dialog", width)
    page.keyboard.press("Escape"); settle(page)
    page.locator(".st-key-fab_human_btn button").click(); settle(page)
    ok("真人客服視窗" + W, page.get_by_text("華南銀行官方客服").count() > 0)
    shot(page, "human_dialog", width)
    page.keyboard.press("Escape"); settle(page)

    # ===== B. 非既有客戶：手動 → 增聘人員 → 公司背景 → 財務數據 → 報告 =====
    menu(page, "s5_restart") if False else None
    page.goto(BASE); settle(page, 3500)
    page.locator(".st-key-entry_guest button").click(); settle(page)
    shot(page, "s0_guest_panel", width)
    click(page, "下一步：選擇諮詢項目")
    page.locator('button:has-text("選擇")').nth(2).click(); settle(page)  # 增聘人員
    click(page, "下一步：確認公司背景")
    ok("非客戶：公司背景無帶入 badge" + W, page.get_by_text("已由帳戶資料帶入").count() == 0)
    shot(page, "s2_company_guest", width)
    click(page, "確認資料，填寫財務數據"); settle(page, 2500)
    ok("非客戶：財務數據空白開始" + W, all(not i.input_value() for i in page.locator('[data-testid="stNumberInput"] input').all()[:3]))
    ok("非客戶：填寫必填後可產生報告" + W, fill_required(page))
    shot(page, "s3_financials_filled", width)
    page.locator(".st-key-s3_run button").click(); settle(page, 3000)
    ok("非客戶：產生報告" + W, wait_report(page))
    t = report_checks(page, "非客戶報告" + W)
    ok("非客戶：無授權存款走勢" + W, "近 12 個月存款餘額" not in t)

    # ===== C. 三個 Demo 案例 =====
    for i, name in enumerate(["equipment", "hiring", "financing"]):
        prev = page.locator(".hn-meta").first.inner_text() if page.locator(".hn-meta").count() else ""
        menu(page, f"demo_report_{i}")
        for _ in range(30):  # 等到新的案例報告出現（公司名稱改變）
            if page.locator(".hn-meta").count() and page.locator(".hn-meta").first.inner_text() != prev:
                break
            settle(page, 1000)
        ok(f"Demo[{name}]：產生報告" + W, wait_report(page))
        ok(f"Demo[{name}]：選單已收合" + W, not page.locator(f".st-key-demo_report_{i} button").first.is_visible())
        ok(f"Demo[{name}]：只有一個展示工具選單" + W, page.locator('[data-testid="stPopover"]').count() == 1,
           str(page.locator('[data-testid="stPopover"]').count()))
        t = report_checks(page, f"Demo[{name}]" + W, mfg=(name == "equipment"))
        if name == "financing":
            ok("Demo 融資：借款負擔能力" + W, "可負擔新增月付額" in t)
            ok("Demo 融資：短期 vs 長期" + W, "短期週轉 vs. 長期貸款" in t)
            sl = page.locator(".st-key-capacity_panel [role='slider']").first
            big0 = page.locator(".cap-big").inner_text()
            sl.focus(); [page.keyboard.press("ArrowRight") for _ in range(5)]; settle(page, 1500)
            ok("Demo 融資：負擔能力拉桿重算" + W, page.locator(".cap-big").inner_text() != big0)
        ok(f"Demo[{name}]：浮動按鈕單行" + W, page.evaluate("""() => [...document.querySelectorAll('.st-key-hn_fab button p')]
            .every(p => p.getBoundingClientRect().height < parseFloat(getComputedStyle(p).lineHeight) * 1.6)"""))
        shot(page, f"s5_report_demo_{name}", width)
    # 帶入資料：落在諮詢項目、資料已帶
    menu(page, "demo_fill_2")
    ok("Demo 帶入資料：到諮詢項目" + W, page.locator('.hn-banner h1:has-text("選擇諮詢項目")').count() > 0)

    # ===== D. 理專後台 =====
    page.goto(BASE + "/advisor"); settle(page, 3000)
    ok("理專後台載入" + W, page.get_by_text("中小企業預約名單").count() > 0)
    shot(page, "advisor_login", width)
    ctx.close()


WIDTHS = [int(x) for x in (sys.argv[2].split(',') if len(sys.argv) > 2 else ['1440','768','390'])]
with sync_playwright() as p:
    for w in WIDTHS:
        try:
            run(p, w)
        except Exception as exc:  # 記錄失敗點，繼續其他寬度
            issues.append(f"@{w}: script stopped: {type(exc).__name__}: {str(exc)[:300]}")
npass = sum(c[1] for c in checks)
for label, good, note in checks:
    if not good:
        print("FAIL", label, note)
print(f"CHECKS: {npass}/{len(checks)} passed")
print("ISSUES:", issues or "none")
