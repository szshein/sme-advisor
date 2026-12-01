# UI/UX Audit — Phase 0（改版前基準）

> 範圍：華南銀行中小企業 AI 財務決策助理（黑客松原型）
> 日期：2026-12-01｜基準 commit：`de27e81`（main，working tree clean）
> 本文件只記錄現況與改版計畫；**Phase 0 未修改任何程式碼**。

---

## 1. 稽核方法

| 項目 | 做法 | 結果 |
|---|---|---|
| 程式盤點 | 逐檔閱讀 `app.py`、`ui/`、`pages/`、`.streamlit/`，以及 `content/`、`models/` 中與畫面有關的部分 | 見 §3、§4 |
| 啟動產品 | Python 3.14 + `requirements-dev.txt`（Streamlit 1.50.0），**未設定 GEMINI_API_KEY**（規則式備援模式） | 正常啟動 |
| 既有測試 | `pytest -q` | **106 passed**（1.9 秒） |
| 改版前截圖 | Playwright（Chromium headless）自動走完整流程 | 35 張，存於 `docs/screenshots/before/` |
| 水平溢出檢查 | 每張截圖時量測 `scrollWidth − innerWidth` | 1440／1280／768／390 全部 **無溢出** |
| 參考研究 | Playwright 唯讀開啟公開頁面，不登入、不輸入、不送出 | 見 §2 |
| 對比度 | 依 WCAG 2.x 相對亮度公式計算 | 見 §5 |

截圖流程未送出預約表單，以免寫入版控中的 `data/leads.json`；因此理專後台截圖為「空名單」狀態。

### 截圖清單（`docs/screenshots/before/`）

`s0_welcome`（1440／1280／768／390）、`s0_login_panel`、`s0_logged_in`、`s0_guest_panel`、`s1_profile`、`s1_profile_expanded`、`s2_intent`、`s2_other`、`s3_questions`、`s5_report`、`s6_actions`、`s6_loan_trial`、`s6_booking_form`（以上皆有 1440 與 390）、`demo_machine/studio/noodle_report`（1440）、`adv_login`、`adv_board`（1440／390）。

---

## 2. 參考研究（實際取得的內容）

| 來源 | 是否取得 | 觀察 |
|---|---|---|
| 華南銀行官網首頁 | ✅ 截圖＋樣式取樣 | 主要互動紅實測為 **#B3000E**（rgb 179,0,14）；淺灰區塊 #F4F4F4；內文 #212529；搜尋框淺粉 #FFEFF0。白底為主、紅色只用於 CTA、選中導覽、膠囊標籤框線。膠囊（pill）按鈕與標籤、白色大圓角卡片、細線插圖。字體為微軟正黑體。 |
| 企業線上貸款申請頁 | ✅ 截圖 | 紅色大標題、麵包屑、2×2 白卡（金額／期間／用途／擔保），每張卡左上有細線紅色圖示＋粗體標題＋一行說明。這種結構很適合直接套用到 Banking Product Card。 |
| 品牌色參考（colorencyc） | ✅ 文字 | 標誌紅 **#E60011**（非官方 CIS，第三方整理）。 |
| 華南銀行+ App、華銀企業行動+（App Store） | ❌ | 無頭瀏覽器開啟回傳「發生錯誤」，**沒有取得任何內容，本文件不引用。** |
| UDN 新版 App 報導 | ❌ | 頁面載入逾時，**未取得內容，本文件不引用。** |
| 企業網銀登入頁、SnY 開戶手冊 PDF | 未存取 | 本次不需要。依規範不仿製正式網銀登入頁。 |

**對設計方向的結論**
- 官網實際使用的紅（#B3000E）比規範中的 `--primary: #C40019` 更深。兩者白字對比都達 AA（7.18／6.25）。建議沿用 #C40019 作為 primary，標誌紅 #E60011 只用在品牌標識，**不用在按鈕上的小字**。
- 官網大量使用「白卡＋細線圖示＋紅色重點」，這和規範的方向一致。可以用細線 SVG 圖示取代目前的 Emoji。

參考截圖屬第三方內容，只存在本機暫存區，不放入 repo。

---

## 3. 現況盤點

### 3.1 頁面與流程

| Step | 函式 | 主要內容 | 互動 |
|---|---|---|---|
| 0 開始 | `step0` / `login_panel` / `guest_panel` | 綠色 hero、3 張價值卡、「您跟華南銀行有往來嗎？」兩個入口、財務熟悉度 radio | 展示帳號一鍵填入、登入並授權（form）、統編查詢 |
| 1 公司背景 | `step1` / `financials_panel` / `_fs_preview` | 財報上傳 expander、兩欄表單、借款區塊 | 上傳→AI 試讀→data_editor 修正→套用 |
| 2 諮詢項目 | `step2` / `company_summary_card` | 已登入摘要卡、6 張類別卡（3×2） | 「其他」→ 一句話 → AI 分類 → 確認 |
| 3 補充細節 | `step3` / `render_question` | AI 選題、每題配「不確定，用建議值」、更多細節 expander、補充文字 | 全部跳過／產生分析報告 |
| 4 分析 | `step4` | `st.status` 四步驟進度（含人工 `sleep`） | 自動跳轉；失敗顯示錯誤＋返回 |
| 5 建議報告 | `step5` | 一句話結論→KPI→（融資比較）→三情境→現金水位→存款走勢→敏感度→風險與可信度→假設→策略→華南服務→免責→下載 | 公式 expander（熟悉者）、假設 expander |
| 6 行動方案 | `step6` / `loan_trial_panel` / `booking_panel` | 4 張行動卡、貸款試算（3 slider＋3 KPI）、預約表單、下載 | 預約送出→AI 客戶摘要→寫入 leads |
| 理專後台 | `pages/1_理專後台.py` | 綠色 hero、篩選、4 KPI、lead 卡片（5 秒 fragment 更新）、管理 | 密碼（hmac）、清除名單二次確認 |

側邊欄：Demo 模式（選案例→帶入資料／直接看報告）、AI 狀態、重新開始、免責聲明。

### 3.2 既有 UI 元件（`ui/components.py`）

`esc`、`load_css`、`stepper`、`light_badge`、`headline_html/headline_card`、`strategies_html`、`type_out`（逐字動畫）、`metric_card`、`section`、`_layout`（Plotly 共用版型）、`scenario_chart`、`cash_chart`、`tornado_chart`、`balance_chart`。

散落在 `app.py`／後台、還沒有元件化的 HTML 區塊：價值卡、統編查詢結果表、融資比較表、情境說明 `.scn`、風險卡 `.warn`、可信度 `.cred`、假設表、產品卡 `.product`、免責 `.footer-note`、lead 卡、後台 KPI。

### 3.3 Session state 與 callback（改版時不可變動）

`step, profile, is_customer, literacy, category, other_text, other_guess, answers, use_default, free_text, result, report, llm_memo, llm_sources, streamed, authorized, account_id, prefilled, fs, fs_fields, fs_pending, fs_read_id, fs_error, entry, registry, registry_error, registry_fields, persona_id, action, bookings, picking_other, demo_mode, advisor_ok, confirm_clear, adv_type, adv_prio`，以及所有 `w_*` widget key（`clear_widgets()` 依賴 `w_` 前綴）。

改版原則：**只換外觀，不改 key、不改 `go()`／`bind()`／`save_*()` 呼叫順序。**

---

## 4. 問題清單

優先度：**P0** 影響品牌／合規／Demo 成敗；**P1** 明顯影響理解或效率；**P2** 打磨。

### 4.1 品牌與合規

| # | 優先 | 問題 | 位置 |
|---|---|---|---|
| B1 | P0 | **主色是墨綠 #0D5C4A**，跟華南紅毫無關聯，完全沒有品牌辨識。 | `config.toml`、`style.css` `--brand`、hero 漸層 |
| B2 | P0 | 沒有常駐的 Brand Header，也沒有「黑客松原型」標示。展示模式提醒只出現在登入面板與報告小字。 | 全站 |
| B3 | P0 | Step 0 的登入面板有「使用者代號／密碼」欄位，視覺上就像正式網銀登入。雖然已經標示展示版，但仍違反「不仿製網銀登入頁」的原則。 | `login_panel` |
| B4 | P1 | Emoji 被當成主要功能圖示（入口、類別、行動、標題），在 Windows 上顯示不一致，也降低專業感。 | 全站 |
| B5 | P1 | 產品卡會顯示「[待確認]」字樣，但沒有視覺上的區分，容易被誤認為正式產品名稱。 | Step 5 華南服務 |

### 4.2 版面與資訊架構

| # | 優先 | 問題 | 位置 |
|---|---|---|---|
| L1 | P0 | **報告頁是單欄長頁**（1440 寬約 3,440px），AI 洞察、風險、策略都埋在中後段。沒有規範要求的 70／30 工作區。 | `step5` |
| L2 | P1 | Stepper 在 Step 0 不顯示。已登入使用者會跳過 Step 1，但 Stepper 仍把「公司背景」畫成已完成。「分析」只是過場頁，卻佔一格步驟。 | `wizard_page`、`ui.stepper` |
| L3 | P1 | 手機版 Stepper 用 `font-size:0` 隱藏所有文字，只剩色條，看不出目前在哪一步。 | `style.css` @media |
| L4 | P1 | 手機版的 Demo 模式與「重新開始」都收在側邊欄，要先點 `»` 才看得到，現場 Demo 很難找。 | `sidebar` |
| L5 | P1 | Step 0 先放三張價值卡，入口選擇被推到第二屏（390 寬）。目前沒有「我想先體驗」入口，只能從側邊欄開 Demo。 | `step0` |
| L6 | P2 | 內容最大寬度固定 1080px，未依頁型區分（表單 800–960／工作區 1360）。 | `.block-container` |
| L7 | P2 | 返回／下一步按鈕在 `st.columns([1,1,4])` 中位置不固定，主要 CTA 有時靠左、有時居中。 | 各 Step 底部 |

### 4.3 元件與互動

| # | 優先 | 問題 | 位置 |
|---|---|---|---|
| C1 | P1 | 選擇卡是「卡片＋卡片內一顆『選擇』按鈕」，只能點按鈕，不能點整張卡。選中狀態只有按鈕變色，卡片本身沒有選中樣式。 | Step 0／2／6 |
| C2 | P1 | 按鈕文案太籠統：「選擇」「下一步 →」「開啟」「送出預約」「查詢」。 | 全站 |
| C3 | P1 | 沒有 AI 專屬的視覺語言：AI 標籤（`.ai-tag`）很小，AI 選題、AI 試讀、AI 檢查跟一般內容看起來一樣。 | Step 2／3／5 |
| C4 | P1 | 資料來源標示是純文字 caption（🔗／📄／🏛️），沒有統一的 Badge。 | Step 1、摘要卡 |
| C5 | P1 | 金額 `number_input` 顯示 `3000000`，沒有千分位；只有下方 caption 顯示「＝ 300 萬元」。這是 Streamlit 限制（`format="%d"` 不支援千分位），目前的 caption 做法可以保留並強化。 | `money_input` |
| C6 | P2 | 按鈕高度、圓角、focus ring 沿用 Streamlit 預設，沒有 loading 狀態設計。primary disabled 時是淡綠色。 | `style.css` |
| C7 | P2 | 同意授權只是一行 checkbox 長句，沒有拆成「讀取哪些資料／用途／期限／撤回」。 | `login_panel`、`booking_panel` |
| C8 | P2 | Step 4 的 `time.sleep` 人工延遲合計約 1–2 秒（Demo 節奏用，可保留，但要確認）。 | `step4` |

### 4.4 財務資訊與圖表

| # | 優先 | 問題 | 位置 |
|---|---|---|---|
| F1 | P0 | **同一張圖單位不一致**：悲觀 NPV 標示「−915,593 元」，樂觀與基準卻是「277.3 萬元／134.7 萬元」。原因是 `fmt_money` 以 100 萬為界切換單位。 | `scenario_chart` 文字標籤 |
| F2 | P1 | 情境配色（綠 #00B894／藍 #257DE0／橘 #F47230）不符合規範（基準 #6355A5／樂觀 #18794E／悲觀 #B42318）。 | `SCENARIO_COLORS` |
| F3 | P1 | 敏感度圖用「悲觀色」代表 −20%、「基準色」代表 +20%。但對成本類變數來說 −20% 其實是好事，配色和語意衝突。 | `tornado_chart` |
| F4 | P1 | 現金水位圖：最低點落在第 0 個月時，仍標示「最低 540 萬」，文案也寫「第 0 個月」，讀起來很怪。 | `cash_chart`、Step 5 caption |
| F5 | P1 | 圖表缺少圖下的資料來源／假設說明；三情境小圖沒有圖例（靠 X 軸標示，可接受）。 | Step 5 |
| F6 | P1 | KPI 數字沒有使用 `tabular-nums`，字級 1.7rem（約 27px），小於規範的 32–36px。 | `.metric .value` |
| F7 | P2 | 敏感度圖保留了影響為 0 的變數列（例如貸款利率）。圖下已有文字說明，可改成不畫這一列。 | `tornado_chart` |
| F8 | P2 | 沒有「資料不足無法繪圖」的 unavailable state（目前 `scenario_metrics` 會退回只畫第一個指標）。 | Step 5 |

### 4.5 可近用性（Accessibility）

| # | 優先 | 問題 |
|---|---|---|
| A1 | P1 | 現有 `--ink-2 #555B59` 達 AA。但規範中的 `--text-muted #858C99` 在白底只有 **3.38**、淺灰底只有 **3.13**，**不符 AA**（見 §5）。 |
| A2 | P1 | 風險卡和燈號只靠左側色條或圓點區分嚴重度，色覺障礙者無法分辨（文字中雖有「風險：高」，但字很小）。 |
| A3 | P2 | 打字機動畫 `type_out` 沒有判斷 `prefers-reduced-motion`；目前只播一次，影響有限。 |

### 4.6 技術債（CSS 與安全）

| # | 優先 | 問題 |
|---|---|---|
| T1 | P1 | `[class*="css"]` 是比對 Streamlit 產生的 hash class，很脆弱，違反技術邊界。 |
| T2 | P2 | `div[data-testid="stButton"] button.cat` 是沒有作用的規則；`.stButton > button[kind="primary"]` 依賴內部屬性。 |
| T3 | P2 | 字體只從 Google Fonts `@import` 載入。系統字體 fallback 已設定（PingFang TC／Microsoft JhengHei），斷網時仍可正常顯示，但首屏會閃一下字體。 |
| T4 | P2 | 後台 `lead_card` 中的 `prio`、`overall_light` 未經 `esc()` 就放進 class 屬性。資料由本程式寫入，風險低，改版時順手補上。其餘使用者輸入皆已用 `ui.esc()` 轉義（共 29 處 `unsafe_allow_html`，已逐一檢查）。 |

---

## 5. 色彩對比驗證（WCAG AA：一般文字 ≥ 4.5、大字／UI 元件 ≥ 3）

| 組合 | 對比 | 結論 |
|---|---|---|
| 白字 on `--primary #C40019` | 6.25 | ✅ |
| 白字 on `--primary-hover #A50015` | 8.04 | ✅ |
| 白字 on `--brand-red #E60011` | 4.80 | ✅（勉強，按鈕不用） |
| `--primary` 文字 on 白／on `--primary-soft` | 6.25／5.48 | ✅ |
| `--ai-accent #6355A5` on `--ai-surface` | 5.43 | ✅ |
| `--text-primary` on `--background` | 13.98 | ✅ |
| `--text-secondary #606775` on 白／on bg／on ai-surface | 5.68／5.26／4.95 | ✅ |
| **`--text-muted #858C99` on 白／on bg** | **3.38／3.13** | ❌ → 建議調深為 **#6A707C**（4.97／4.61） |
| **`--premium-gold #B69A60` on 白** | **2.70** | ❌ → 只用於裝飾或圖表；文字改用 **#7D6536**（5.55） |
| success／warning／danger／info 文字 on 各自 bg | 4.87／4.76／5.75／5.92 | ✅ |
| `--border #E2E5EC` on 白 | 1.26 | 只能當卡片分隔線；**輸入框邊框**需 ≥ 3:1 → 建議 `--border-strong #8A919E`（3.17） |
| `--ai-gradient-start/end` on 白 | 2.73／2.89 | 只能用於裝飾，不得承載文字 |
| **品牌紅 #C40019 vs 風險紅 #B42318** | **1.05** | ⚠️ 兩色幾乎無法區分。**語意區隔不能靠顏色**，見 §6.3 |

---

## 6. Design System 實作方案

### 6.1 三層架構

```
.streamlit/config.toml   ← 第 1 層：Streamlit 原生主題（按鈕、輸入框、st.success/error、圖表預設色）
ui/style.css             ← 第 2 層：CSS Variables（Design Tokens）＋ 自訂元件樣式（只用穩定 selector）
ui/components.py         ← 第 3 層：Python 元件函式（輸出已轉義的 HTML，或包裝原生 widget）
```

**第 1 層：`config.toml`**。Streamlit 1.50 原生支援的主題鍵（已在本機用 `streamlit config show` 確認），可以大幅減少 CSS hack：

```toml
[theme]
base = "light"
primaryColor = "#C40019"
backgroundColor = "#F5F6FA"
secondaryBackgroundColor = "#FFFFFF"
textColor = "#222632"
font = "Noto Sans TC:https://fonts.googleapis.com/css2?family=Noto+Sans+TC:wght@400;500;600;700&display=swap, sans-serif"
baseRadius = "12px"
buttonRadius = "999px"          # 或 "12px"：待確認（§8 Q4）
borderColor = "#E2E5EC"
showWidgetBorder = true
linkColor = "#C40019"
redColor = "#B42318"            # st.error 用風險紅，不用品牌紅
greenColor = "#18794E"
orangeColor = "#A15C00"
blueColor = "#245DA8"
violetColor = "#6355A5"         # AI
chartCategoricalColors = ["#6355A5", "#18794E", "#B42318", "#B69A60", "#858C99"]
```

你提供的 theme 片段（primary／background／secondaryBackground／text）會原樣併入上方，再補上其餘鍵。`font = "sans serif"` 有兩個問題：Streamlit 1.50 文件中的合法值是 `"sans-serif"`（有連字號），而且 `font` 只接受 `sans-serif`／`serif`／`monospace`、`fontFaces` 定義的字體名稱，或 `"名稱:URL"` 格式。因此改用上方的 URL 格式載入 Noto Sans TC；PingFang TC／Microsoft JhengHei 這些系統字體的 fallback 改由 `style.css` 的 `--font-sans` 補上（已實際查過 `streamlit config show` 的說明）。

**第 2 層：`style.css` 的 selector 規則**
- ✅ 允許：`[data-testid="stSidebar"]` 這類公開 testid；Streamlit ≥1.39 `st.container(key="x")` 產生的 **`.st-key-x`**（穩定且有範圍）；自訂元件的 class（`.hn-*` 前綴）。
- ❌ 禁止：`[class*="css"]`、`.st-emotion-cache-*`、`.e1xxxx`。
- 所有自訂 class 統一加 `hn-` 前綴，避免和 Streamlit 衝突。

**AI Action Button／Secondary Button 的做法**：Streamlit 原生按鈕只有 primary／secondary／tertiary 三種樣式，所以用 `with st.container(key="ai_btn_xxx"): st.button(...)`，再用 `.st-key-ai_btn_xxx button` 換成紫色。按鈕仍是真的 `st.button`，callback 與 session state 不受影響。

### 6.2 Tokens（以規範為基礎，依 §5 修正）

規範的色票全數採用，只做以下調整與新增：

| Token | 規範值 | 調整 | 原因 |
|---|---|---|---|
| `--text-muted` | #858C99 | **#6A707C** | AA |
| `--premium-gold-text` | — | **新增 #7D6536** | 金色文字需達 AA；#B69A60 僅限裝飾／圖表 |
| `--border-strong` | — | **新增 #8A919E** | 輸入框、可點擊卡片邊框需 3:1 |
| `--focus-ring` | — | **新增** `0 0 0 3px rgba(196,0,25,.28)` | 統一 focus 狀態 |
| `--shadow-card` | — | **新增** `0 1px 2px rgba(34,38,50,.06)` | 輕陰影，不用 glassmorphism |
| `--font-num` | — | **新增** `font-variant-numeric: tabular-nums` | 財務數字對齊 |
| `#858C99`（圖表第 5 色） | 保留 | — | 只用於圖表線條，不承載文字 |

### 6.3 品牌紅與風險紅的語意區隔（因為兩色對比只有 1.05）

1. **用途分開**：品牌紅只出現在「可以點的東西」與品牌標識上（primary 按鈕、選中狀態、連結、Header 色條）。風險紅只出現在「狀態」上，而且一定搭配 `--danger-bg` 淺底。
2. **風險一定是三件事一起出現**：圖示（⚠ 三角形 SVG）＋文字標籤（「高風險」）＋淺底色。不允許只用紅色表達風險。
3. **燈號不用紅綠圓點**：改成「圖示＋文字」膠囊（✓ 良好／! 注意／⚠ 警示／i 參考）。
4. 報告頁的 primary CTA 跟風險區塊在版面上分開放，避免紅色按鈕緊貼紅色警示。

### 6.4 元件清單與對應

| 規範元件 | 實作 | 取代／包裝現有 |
|---|---|---|
| Brand Header | `ui.brand_header()`：白底、左側文字標識「華南銀行｜中小企業 AI 財務決策助理」、右側「黑客松原型・展示資料」膠囊；頂部 3px 品牌紅條 | 新增；取代 `.hero` |
| Progress Stepper | `ui.stepper(current, labels, skipped=…)`：圓點＋序號＋文字；已完成打勾、目前紅色、跳過的步驟顯示為灰色虛線；手機版顯示「目前步驟 3／6：補充細節」 | 改寫現有 `stepper` |
| Primary／Secondary 按鈕 | 原生 `st.button(type=…)`，顏色由 config 決定；CSS 只補高度 44–48px、主要 CTA 52px、focus ring、disabled | `style.css` |
| AI Action Button | `ui.ai_button(label, key, …)` → `st.container(key=f"ai_{key}")` 包住 `st.button` | 新增；用於「幫我判斷」「AI 試讀」 |
| Selection Card | `ui.selection_card(icon, title, desc, selected, key)`：整張卡用 `.st-key-sel_*` 樣式化，按鈕放在卡內底部並撐滿寬度；選中時卡片加紅框、淡紅底、✓ | Step 0／2／6 |
| Financial KPI Card | 擴充 `metric_card`：數字 32–36px、tabular-nums、狀態膠囊、一行白話說明 | 改寫 |
| AI Insight Card | `ui.ai_insight(title, body, source)`：紫灰底＋紫色左標＋「AI 產生／規則式」來源 | 新增；顯示 `report` 內容 |
| Financial Knowledge Card | `ui.knowledge_card(term, body)`：可收合，預設收合 | 新增（內容見 §8 Q5） |
| Risk Alert | `ui.risk_alert(severity, title, body, by_ai)` | 取代 `.warn` |
| Data Source Badge | `ui.source_badge(kind)`：帳戶／商工登記／財報／手動／系統預設／AI 推斷，6 種固定圖示與色 | 取代 `PREFILL_NOTE` 文字與 `.src` |
| Data Sufficiency Indicator | `ui.sufficiency(cred)`：讀 `engine` 的 credibility 分數與 notes，顯示等級條＋缺少哪些資料 | 取代 `.cred` |
| Scenario Comparison | 三欄情境卡＋小圖，統一顏色 | 改寫 |
| Financial Chart Container | `ui.chart_card(title, unit, fig, note, unavailable_reason=None)`：標題、單位、圖下附來源與假設；資料不足時顯示 unavailable state | 新增，包住所有 `st.plotly_chart` |
| Banking Product Card | 參考官網貸款頁：圖示＋名稱＋「為什麼適合您」＋「適用條件」＋「下一步」；`[待確認]` 改成灰色「示意產品」膠囊 | 取代 `.product` |
| Consent Panel | `ui.consent_panel(items)`：列出讀取項目、用途、期限、撤回方式；checkbox 保持原生、key 不變 | 包裝 Step 0 與預約 |
| Empty／Loading／Error State | `ui.empty_state()`、`ui.error_state()`；loading 沿用 `st.spinner`／`st.status`，只統一文案 | 新增 |
| Disclaimer | `ui.disclaimer(text, tone)` | 取代 `.footer-note` |

圖示：自備約 15 個細線 SVG（1.5px stroke、`currentColor`），以 Python dict 內嵌在 `ui/icons.py`，不依賴外部 CDN。

### 6.5 圖表

- 依規範統一情境色：基準 #6355A5／樂觀 #18794E／悲觀 #B42318。
- **F1 修正**：圖表標籤改用 UI 層的 `fmt_wan()`，同一張圖固定以「萬元」顯示。`content/formatting.fmt_money` 不動，因為報告匯出也在用。
- 敏感度圖：−20%／+20% 改用中性雙色（#858C99／#6355A5），並把圖例改為「假設值下降 20%／上升 20%」。
- 現金圖：保留零值基準線；低於安全水位的區段加淺紅底帶；最低點在第 0 個月時改成「目前即為最低點」。
- 所有圖表加圖下註記：「資料來源：您輸入的假設＋產業參考值；計算：本系統財務引擎」。

### 6.6 報告頁（Step 5）新版資訊架構

```
┌──────────────────────────── 1360px ────────────────────────────┐
│ 一句話結論（全寬）＋ 整體狀態膠囊 ＋ 資料可信度小指示               │
├──────────────── 70% ───────────────────┬────── 30% ──────────────┤
│ 3–4 KPI 卡                              │ AI 洞察（白話報告）       │
│ 主要風險（Risk Alert，高風險優先）       │ 建議的財務策略            │
│ 三情境比較                               │ 金融小知識（收合）        │
│ 現金水位 24 個月                         │ 資料可信度＋缺少的資料    │
│ 敏感度（哪個假設影響最大）               │                          │
│ ▸ 進階：存款走勢／計算公式／假設與來源   │                          │
├──────────────────────────────────────────┴──────────────────────────┤
│ 適合您的華南服務（Product Cards）→ [查看金融方案] [調整財務假設]       │
│ 免責聲明                                                              │
└──────────────────────────────────────────────────────────────────────┘
```

使用 `st.columns([7, 3])`。手機上 Streamlit 會自動改成單欄（右欄排在左欄之後），不需要 CSS hack。若要讓手機版的 AI 洞察排在 KPI 之前，再評估是否在窄螢幕改成依序渲染。

---

## 7. 檔案修改計畫

| 檔案 | Phase | 修改內容 | 是否碰核心邏輯 |
|---|---|---|---|
| `.streamlit/config.toml` | 1 | 依 §6.1 更新主題 | 否 |
| `ui/style.css` | 1–4 | 重寫為 tokens＋`hn-*` 元件；移除 `[class*="css"]` 等脆弱 selector | 否 |
| `ui/components.py` | 1–3 | 新增 §6.4 元件；改寫 stepper／metric／圖表配色與格式；**函式簽名維持相容** | 否 |
| `ui/icons.py`（新增） | 1 | 內嵌 SVG 圖示 | 否 |
| `ui/knowledge.py`（新增） | 3 | 金融小知識文案（靜態） | 否（待 Q5 確認） |
| `app.py` | 2–4 | 只改 render 部分：版面、文案、改用新元件；**不改 session key、callback、`go()`、計算呼叫** | 否 |
| `pages/1_理專後台.py` | 4 | 使用新 header／tokens；lead 卡把客戶摘要與聯絡資訊分區；補 `esc()` | 否（密碼、fragment 不動） |
| `docs/DESIGN_SYSTEM.md`（新增） | 1 | Token、元件、使用規則 | — |
| `docs/UIUX_QA_REPORT.md`（新增） | 5 | QA 結果 | — |
| `docs/screenshots/after/`（新增） | 5 | 改版後截圖 | — |
| `tests/test_ui_smoke.py`（新增，選做） | 5 | `streamlit.testing.AppTest` 走三個 Demo 案例 | — |

**不修改**：`engine/`、`llm/`、`models/`、`data/`、`content/`（`content/disclaimers.py` 的文案如果要改，會先提出）。

---

## 8. 需要確認的事項

| # | 問題 | 建議 |
|---|---|---|
| Q1 | **展示登入的形式**：規範禁止仿製網銀登入頁，但現有 `login_panel` 有帳號／密碼欄位，`tests/test_demo_login.py` 測的是 `content.demo_login.authenticate`。 | 改成「選擇展示企業」卡片＋授權面板，**移除密碼欄位**。內部仍呼叫 `authenticate(username, password)`，所以邏輯與測試都不變，只是畫面上不再出現登入表單。 |
| — | **已決定（2026-12-01）**：Q2 → **維持現有兩個入口**，不改成三個。Q3 → 使用華南官網的 Logo（已放入 `ui/assets/`）。Q1、Q5、Q6 若無異議，依建議進行。 | — |
| Q2 | **「我想先體驗」入口的定義**：目前 Step 0 的兩個入口是「有往來（登入帶入）」和「沒有往來（統編／財報／手動）」。規範要求「我是華南客戶」和「我想先體驗」。 | 三個入口：①我是華南客戶（展示企業帶入）②我想先體驗（直接選三個 Demo 案例看報告，等同側邊欄 Demo）③尚未往來／自行填寫（統編）。業務流程不變，只是把 Demo 從側邊欄提到首頁。 |
| Q3 | **Logo**：repo 沒有華南 Logo 素材，Logo 有商標使用限制。 | 先用文字標識＋紅色色條，**不放官方 Logo**。如果團隊取得授權素材，再替換。 |
| Q4 | **按鈕形狀**：官網用膠囊（pill），規範寫圓角按鈕。 | 主要 CTA 用 pill，表單內按鈕用 12px 圓角。 |
| Q5 | **金融小知識的內容來源**：目前程式沒有這類內容。 | 新增 `ui/knowledge.py`，依 NPV、IRR、DSCR、回收期、安全水位寫 5–8 則靜態短文，依熟悉度切換深淺；內容需由隊友審閱。**不呼叫 LLM、不改 prompt。** |
| Q6 | **報告頁的互動式參數調整**：規範的資訊優先序第 6 項是「互動式參數調整」，但目前只有 Step 6 的貸款試算有 slider。 | 不新增計算功能。在報告頁放「調整財務假設」（回 Step 3）與「貸款試算」（到 Step 6）兩個入口。若要在報告頁即時重算，會牽涉 `engine.analyze` 的呼叫時機，需另外討論。 |
| Q7 | Step 4 的人工 `sleep`（約 1–2 秒）是 Demo 節奏需要，還是可以移除？ | 保留（Demo 影片的節奏需要）。 |
| Q8 | **字體**：要不要把 Noto Sans TC 放進 repo（woff2 子集約 1–2MB／字重，需開啟 `server.enableStaticServing`）？ | 不放。保留 Google Fonts，斷網時用系統字體 fallback；現場 Demo 前先開一次頁面預熱。 |

---

## 9. 功能基準與回歸測試清單（Phase 5 逐項重跑）

**自動化**
- [ ] `pytest -q` 維持 106 passed
- [ ] Playwright 腳本走完 §1 全部截圖路徑，無例外、無水平溢出（1440／1280／768／390）

**流程（無 API Key、規則式備援）**
- [ ] Step 0：展示帳號一鍵填入 → 未勾授權顯示錯誤 → 勾選後登入 → 顯示帶入項目數 → 登出會清空資料
- [ ] Step 0：統編格式錯誤提示；查詢成功顯示商工登記資料；查詢失敗仍可繼續
- [ ] Step 1：財報上傳（CSV）→ 預覽可編輯 → 套用 → 欄位顯示來源 → 移除財報
- [ ] Step 1：精確營收 toggle、借款有／無切換、上一步／下一步保留輸入
- [ ] Step 2：已登入的摘要卡「修改／上傳財報」可回 Step 1；6 類選擇；「其他」→ 判斷 → 確認
- [ ] Step 3：用建議值勾選、更多細節、全部跳過、補充文字
- [ ] Step 4：進度顯示、失敗可返回
- [ ] Step 5：三個 Demo 案例（machine／studio／noodle）報告完整；融資比較表（noodle）；存款走勢（已登入）；熟悉者才顯示公式；假設來源標示；HTML／Markdown 下載
- [ ] Step 6：貸款試算 slider 即時更新；三種預約表單驗證（姓名、電話格式、同意）；送出後顯示預約編號（**測試時改用暫存的 leads 檔案**）
- [ ] 側邊欄：Demo 帶入／直接看報告、AI 狀態、重新開始、免責
- [ ] 理專後台：未設密碼時不開放；密碼錯誤；登入後篩選、5 秒更新、NEW 標示、清除二次確認、登出
- [ ] 聯絡人資訊不出現在任何 LLM 呼叫參數中（檢查 `llm.lead_summary` 輸入）
