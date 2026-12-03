# Design System — 華南銀行中小企業 AI 財務決策助理

> 黑客松原型（2026 臺大 × 華南金融科技黑客松）。視覺語言參考華南銀行官網公開頁面（2026-12-01 實測），
> 色票為專案依官網實測整理的建議值，**不是華南官方 CIS 規範**。
> 最後更新：2026-12-02（併入團隊 5 步驟流程、財務數據頁、What-if、進階分析之後的版本）。

## 1. 三層架構

| 層 | 檔案 | 負責 |
|---|---|---|
| 1 原生主題 | `.streamlit/config.toml` | 主色、背景、字體、圓角、邊框、語意色（`st.error`／`st.warning`…）、圖表預設色 |
| 2 Tokens＋樣式 | `ui/style.css` | CSS Variables、頁首／步驟列／按鈕／卡片／頁尾／浮動工具等樣式 |
| 3 元件 | `ui/components.py`、`ui/icons.py`、`ui/glossary.py`、`ui/guides.py`、`ui/assistant.py`、`ui/product_profiles.py` | Python 函式：輸出已轉義的 HTML，或包裝原生 widget |

**原則：能用 config.toml 做到的就不寫 CSS；能用原生元件做到的就不寫 HTML。所有數字由 `engine/` 計算，UI 層不做財務運算。**

## 2. 版面結構（仿華南官網）

每一頁由上到下：

1. **頂部帶**（`ui.site_top`，灰藍 `--band`）：華南標誌＋產品名稱｜右上角「展示工具」選單 → 白色膠囊步驟列 → 置中紅色頁面標題＋麵包屑（首頁改為問候區＋黑客松原型標示）。
2. **內容區**：白底；表單頁寬 1000px（`ui.page_width("form")`，Step 0–3），報告頁 1180px（`"wide"`，Step 4–5、理專後台）。
3. **頁尾**（`ui.site_footer`）：深灰藍 `--footer`，三欄（產品與原型說明／華南官方聯絡資訊／官方社群），法務連結列，底部版權列與紅色細線。
4. **右下角浮動工具**（`floating_tools`）：「線上助理」（紅底）與「真人客服」（白底）兩顆按鈕，分析中（Step 4）不顯示。

### 流程（5 步驟）

| `ss.step` | 步驟列顯示 | 頁面 | 函式 |
|---|---|---|---|
| 0 | 1 開始 | 是否與華南往來（授權帶入／統編查詢）、財務熟悉程度 | `step0` |
| 1 | 2 諮詢項目 | 6 張決策選擇卡（含「其他」由 AI 判斷） | `step_category` |
| 2 | 3 公司背景 | 產業、型態、員工數、營運年數、年營收區間 | `step_company` |
| 3 | 4 財務數據 | 必要財務數據（公司財務現況＋決策規劃）＋補充財務數據（開關）＋補充說明 | `step_financials` |
| 4 | 5 建議報告 | 分析中（載入畫面） | `step4` |
| 5 | 5 建議報告 | 報告、What-if、方案、進階分析、預約 | `step5` |

步驟列對應：`STEP_INDEX = {0:0, 1:1, 2:2, 3:3, 4:4, 5:4}`。

## 3. 色彩 Tokens

### 品牌與互動
| Token | 值 | 用途 | 對比 |
|---|---|---|---|
| `--brand-red` | `#E60011` | **只用於標誌** | — |
| `--primary` | `#B3000E` | Primary 按鈕、目前步驟、標題、連結、選中卡片框 | 白底 7.18 |
| `--primary-hover` | `#8F000B` | hover／pressed | — |
| `--primary-soft` | `#FFEFF0` | 次要按鈕（粉色膠囊）、標籤底 | 紅字 6.45 |
| `--primary-line` | `#F5C6CB` | 淡紅邊線 | — |

### 版面與中性
| Token | 值 | 用途 |
|---|---|---|
| `--band` | `#E4E9EC` | 頂部帶、貼心提醒帶（深字 12.61） |
| `--footer` / `--footer-deep` | `#42515B` / `#21282E` | 頁尾、底部版權列（白字 8.20／14.92）；也用於圖表基準情境、負擔能力長條 |
| `--background` / `--surface` | `#FFFFFF` | 頁面、卡片 |
| `--surface-muted` | `#F4F6F8` | KPI 底、表格表頭 |
| `--text-primary` / `--text-strong` | `#212529` / `#141A26` | 主要文字、標題 |
| `--text-secondary` | `#565656` | 次要文字（白底 7.34） |
| `--text-muted` | `#6C757D` | 輔助說明（白底 4.69，AA） |
| `--border` / `--border-strong` | `#DEE2E6` / `#8A919E` | 卡片分隔線 / 輸入框（3:1） |
| `--ai-accent` / `--ai-surface` | `#6355A5` / `#F0EEF9` | **只用於「AI 試讀／AI 檢查」小標籤**，避免整體 AI 感 |

### 語意（狀態）
| 狀態 | 文字 | 底色 | 對比 |
|---|---|---|---|
| success | `#18794E` | `#EAF6EF` | 4.87 |
| warning | `#A15C00` | `#FFF4DE` | 4.76 |
| danger | `#B42318` | `#FDECEA` | 5.75 |
| info | `#245DA8` | `#EDF4FF` | 5.92 |

### 品牌紅 ≠ 風險紅
`#B3000E` 與 `#B42318` 對比只有 **1.09**，所以：
1. 品牌紅只用在可點擊的東西、標題與品牌標識；風險紅只用在狀態，且一定搭配淺底色。
2. 狀態一律是**圖示＋文字＋底色**（`ui.light_badge`、`.warn`），不只用顏色表達。

### 圖表
`config.toml` 的 `chartCategoricalColors`：`#42515B`（基準）、`#18794E`（樂觀）、`#B42318`（悲觀）、`#B69A60`、`#9AA5AE`。
三情境顏色固定為 `ui.SCENARIO_COLORS`。每張圖只用一種金額單位（萬元），單位寫在標題或軸標題。

### 舊名稱相容
隊友功能的 CSS 使用的 `--brand`、`--ink`、`--ink-2`、`--line`、`--card` 皆對應到上表的新 token，新程式請直接用新名稱。

## 4. 字體、間距、圓角

- 字體：`"Noto Sans TC", -apple-system, "PingFang TC", "Microsoft JhengHei", sans-serif`（`config.toml` 以 Google Fonts 載入，斷網退回系統字體）。
- 財務數字一律 `font-variant-numeric: tabular-nums`；金額格式沿用 `content/formatting.py`。
- 間距：`--space-1…8` = 4／8／12／16／20／24／32px。
- 圓角：`--radius-sm 8`、`--radius-md 12`、`--radius-lg 16`（卡片）、`--radius-pill 999`（按鈕、標籤）。
- 陰影：`--shadow-card`（官網卡片陰影）。Focus：`--focus-ring`（3px 半透明品牌紅）。
- 響應式斷點 640px：步驟列改為「步驟 x／n」＋進度條、浮動按鈕縮為 64px、表單欄位改單欄。

## 5. 元件

### 頁面骨架
| 元件 | API | 說明 |
|---|---|---|
| 頂部帶 | `ui.site_top(title, crumbs, nav_html, menu, hello, subtitle)` | 標誌列＋步驟列＋置中標題／問候區 |
| 步驟列 | `ui.step_nav_html(current, labels, skipped=())` | 已完成 ✓、目前紅字底線（`aria-current="step"`）、略過標「已帶入」 |
| 頁尾 | `ui.site_footer()` | 官方聯絡資訊、社群、法務連結取自官網公開資訊；不放認證標章、不寫「©華南銀行」 |
| 提醒帶 | `ui.notice_band(title, items)` | 灰藍全寬「貼心提醒」 |
| 版寬 | `ui.page_width("form" \| "wide")` | 1000px／1180px |

### 內容元件
| 元件 | API | 說明 |
|---|---|---|
| 區塊面板 | `with ui.panel(key, title, icon, desc):` | 白底有框卡片＋紅色線條圖示標題 |
| 區塊標題 | `ui.section(title, sub)`／`ui.heading_center(title)` | 左側紅條標題／置中紅色大標 |
| 選擇卡 | `ui.selection_card(card_id, icon, title, desc, selected, button_key, label, selected_label, on_text)` | 入口、諮詢項目、行動方案共用 |
| 主要 CTA | `ui.cta_button(label, key, ...)` | 紅色膠囊大按鈕 |
| 返回 | `ui.back_button(label, key, ...)` | 文字式返回 |
| AI 按鈕 | `ui.ai_button(label, key, ...)` | 只用於「請 AI 判斷需求類別」 |
| 來源標籤 | `ui.source_badge(kind, text)` | `account`／`registry`／`fs`／`ai`／`default`… 顯示在欄位下方 |
| 狀態標籤 | `ui.light_badge(light)` | 良好／注意／警示／參考（白名單） |
| KPI 卡 | `ui.metric_card(metric_id, value, light, plain)` | 灰底大數字＋燈號＋白話說明 |
| 名詞說明 | `ui.term(text)` | 依 `ui/glossary.py` 為專有名詞加底線，hover／focus 顯示說明（每個概念只標第一次） |
| 圖示 | `ui.icons.svg(name, size)` | 29 個細線 SVG，`currentColor` |

### 財務數據頁
| 元件 | 說明 |
|---|---|
| 欄位（隊友） | `field_input`／`_widget`：空白開始、必填標 `*`、必填且可估計的題目旁有「不確定／暫時無法提供」勾選框 |
| 必填阻擋（隊友） | 有必填未填時以 `st.warning` 列出，「產生分析報告 →」停用 |
| 「不會算？」 | `question_guide(q, wkey)`：每題下方 expander，含算法、要準備的資料、小計算機（`ui/guides.py`），「帶入」以 callback 寫回欄位並取消「不確定」 |
| 補充財務數據 | `st.toggle("顯示補充財務數據…", key="w_show_extra")`。因為題目內的「不會算？」是 expander，Streamlit 不允許巢狀 expander，所以補充區用開關；**收合時以 `keep_q`／`keep_x` 立即存回答案**，不會遺失 |

### 報告頁（由上到下）
一句話結論 → 關鍵指標 → 主欄（短期 vs. 長期、三情境、24 個月現金水位、近 12 個月存款〔授權後〕、敏感度）＋側欄（風險、可信度、策略、假設與來源）→
**如果……會怎樣？**（隊友 `whatif_panel`，表格 `.hn-table.hn-wi-table`）→ **設備取得方式比較**（購買設備）→ **企業借款負擔能力**（融資／貸款，`.cap-*`）→
**適合您的華南方案**（`plan_card`：適用對象／用途／期間／擔保＋依本次條件的 ±0.5% 利率試算，數字由 `engine.scenarios.loan_trial` 計算）→
**進階財務分析**（隊友：模糊預覽 `.st-key-locked_content`＋置中解鎖卡 `.st-key-unlock_overlay`）→ **接下來，讓我們幫您**（3 張預約選擇卡）→ 返回／下載／重新開始 → 貼心提醒。

### 浮動工具與對話視窗
| 元件 | 說明 |
|---|---|
| 線上助理 | `@st.dialog` 對話：規則式回答（步驟說明、名詞、算法、要準備的資料），有 AI 金鑰時交給 `llm.client.call_text` 改寫；**只送出步驟名稱與問題**，不送公司資料或聯絡資訊 |
| 真人客服 | 有報告時直接顯示預約表單；並列出官網公開的客服電話 |
| 文字不換行 | 浮動按鈕文字 `white-space: nowrap`；手機 64px 寬仍為單行 |

### 展示工具選單
右上角 `st.popover("展示工具")`：三個示範案例（帶入資料／看報告）、Demo 模式開關、理專後台連結、AI 狀態、重新開始、免責聲明。
Streamlit 沒有關閉 popover 的 API；載入示範案例時 `menu_ver` 加 1，選單在元件樹中的位置改變（前面多／少一個 `st.empty()`），前端就會重新建立一個收合的選單，不會遮住報告。

### 按鈕外觀（皆為原生 `st.button`，靠 `.st-key-*` 前綴套用）
| container key 前綴 | 效果 |
|---|---|
| `cta_` | 主要 CTA |
| `back_` | 文字式返回 |
| `ai_` | AI 按鈕 |
| `sel_` / `sel_on_` | 選擇卡（未選／已選） |
| `panel_` | 面板 |
| `plan_` / `plan_top_` | 方案卡／最適合方案（紅框） |
| `hn_fab`、`hn_top`、`hn_footer`、`hn_notice`、`hn_actions` | 浮動工具、頂部帶、頁尾、提醒帶、頁面動作列 |

## 6. CSS Selector 規則

| ✅ 允許 | ❌ 禁止 |
|---|---|
| 公開 `data-testid`（`stMainBlockContainer`、`stBaseButton-primary`、`stPopover`…） | `[class*="css"]`、`.st-emotion-cache-*` 等 hash class |
| `.st-key-<key>`（`st.container(key=…)`）。注意：非 ASCII 的 key 不會出現在 class 上 | 依 DOM 層級深度的 selector |
| `[data-baseweb="…"]` | 與 Streamlit 同名的通用 class（例如曾撞名的 `.product`） |
| 自訂 `hn-*` class | |

## 7. 安全與內容規則

- 任何文字放進 HTML 前都經過 `ui.esc()`；`ui.term()` 先轉義再加標記；class 名稱若來自資料先比對白名單。
- 不收集真實網銀帳密：展示登入只選虛構企業＋勾選授權；所有畫面都有「黑客松原型」標示。
- 利率一律標示為**示意利率**，並寫明「實際額度、利率與年限以華南銀行審核結果為準」。
- 方案卡介紹文字（`ui/product_profiles.py`）為示意說明，正式名稱與條件待團隊確認。

## 8. Logo 使用

`ui/assets/logo-hncb.png`（彩色）、`logo-hncb-inverse.png`（反白）取自華南銀行官網公開頁面，經團隊同意用於本黑客松原型。商標權屬華南商業銀行；正式上線或對外發布前，應依華南品牌規範重新確認。

## 9. Phase 3 決策深化元件（`ui/advisory_ui.py`）

沿用既有 token 與元件，不新增色彩；新增樣式一律 `p3-` 開頭（`ui/style.css` 最後一段）。

| 元件 | 說明 |
|---|---|
| 決策結論卡 `_decision()` | 沿用 `.warn low／medium／high`：先給結論（建議／條件式／不建議），再列理由 |
| 方案比較表 `.p3-plan-table` | 項目在列、方案在欄；手機版字級 13px、可橫向捲動 |
| 解鎖卡片 `st.container(key="p3_card_<id>")` | 完整度長條沿用 `.hn-bar`；已取得／尚缺少用 `.p3-chip.have／.miss`；模糊占位 `.p3-blur` 只有示意長條，**不放任何數字**；按鈕在模糊區之外 |
| 已提供的分析 `.p3-done` | 灰底列，綠色勾號 |
| 金融服務卡 `st.container(key="p3_svc_<id>")` | 沿用方案卡 `.hn-plan-head／.hn-plan-why／.hn-plan-trial`；左側官網資訊（含查證日期與連結），右側示意試算 |
| 圖表 | 長條、折線沿用既有圖表色：推薦／建議 `#B3000E`、基準 `#42515B`、短期 `#B69A60`、自有資金與同業 `#9AA5AE`、安全水位虛線 `#A15C00` |

## 10. 截圖

`docs/screenshots/phase3/`：Phase 3 新增 Demo 的報告頁（1440px、390px）。

`docs/screenshots/after/`：2026-12-02 合併後重新截圖（1440px 桌面、390px 手機），命名 `after_<頁面>_<寬度>.png`。
`docs/screenshots/before/`：改版前原始畫面。
