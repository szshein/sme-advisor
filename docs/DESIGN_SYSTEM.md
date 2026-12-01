# Design System — 華南銀行中小企業 AI 財務決策助理

> Hua Nan Brand Identity × Modern Digital Banking × Enterprise AI Decision Workspace
> 黑客松原型。色票為專案建議值，**不是華南官方 CIS 規範**。

## 1. 三層架構

| 層 | 檔案 | 負責 |
|---|---|---|
| 1 原生主題 | `.streamlit/config.toml` | 主色、背景、字體、圓角、邊框、語意色（`st.error`／`st.success`…）、圖表預設色 |
| 2 Tokens＋樣式 | `ui/style.css` | CSS Variables、Header／Stepper／按鈕／卡片／標籤等元件樣式 |
| 3 元件 | `ui/components.py`、`ui/icons.py` | Python 函式：輸出已轉義的 HTML，或包裝原生 widget |

**原則：能用 config.toml 做到的就不寫 CSS；能用原生元件做到的就不寫 HTML。**

## 2. 色彩 Tokens

### 品牌與互動
| Token | 值 | 用途 |
|---|---|---|
| `--brand-red` | `#E60011` | 標誌、Header 頂部色條。**不用於小字或按鈕**（白字對比 4.80） |
| `--primary` | `#C40019` | Primary 按鈕、選中狀態、連結、Stepper 目前步驟 |
| `--primary-hover` | `#A50015` | hover／pressed |
| `--primary-soft` | `#FDECEE` | 選中卡片底、圖示底 |

### AI 專屬
| Token | 值 | 用途 |
|---|---|---|
| `--ai-accent` | `#6355A5` | AI 按鈕文字、AI 標籤、可信度分數、圖表基準情境 |
| `--ai-surface` | `#F0EEF9` | AI 卡片／按鈕底 |
| `--ai-border` | `#DCD7F2` | AI 元件邊框 |
| `--ai-gradient-start/end` | `#A88EE8` → `#F26D7D` | **只能裝飾**（對比 < 3），不得承載文字 |

### 中性
| Token | 值 | 說明 |
|---|---|---|
| `--background` | `#F5F6FA` | 頁面底 |
| `--surface` / `--surface-muted` | `#FFFFFF` / `#F9FAFC` | 卡片 |
| `--text-primary` | `#222632` | 主要文字（13.98） |
| `--text-secondary` | `#606775` | 次要文字（白底 5.68） |
| `--text-muted` | **`#6A707C`** | 規範值 #858C99 未達 AA（3.38），已調深（4.97） |
| `--border` | `#E2E5EC` | 卡片邊框與分隔線（裝飾用） |
| `--border-strong` | `#8A919E` | **輸入框邊框**（3.17，符合 UI 元件 3:1） |
| `--disabled` | `#ECEEF3` | disabled 底 |
| `--premium-gold` | `#B69A60` | 裝飾／圖表（對比 2.70，**不可當文字**） |
| `--premium-gold-text` | `#7D6536` | 金色文字（5.55），用於「黑客松原型」標示 |

### 語意（狀態）
| 狀態 | 文字 | 底色 | 對比 |
|---|---|---|---|
| success | `#18794E` | `#EAF6EF` | 4.87 |
| warning | `#A15C00` | `#FFF4DE` | 4.76 |
| danger | `#B42318` | `#FDECEA` | 5.75 |
| info | `#245DA8` | `#EDF4FF` | 5.92 |

### 品牌紅 ≠ 風險紅
`#C40019` 與 `#B42318` 對比只有 **1.05**，肉眼幾乎無法分辨，所以：
1. 品牌紅只用在**可點擊的東西**與品牌標識；風險紅只用在**狀態**，且一定搭配淺底色。
2. 風險／狀態一律是**圖示＋文字＋底色**三件事一起出現（`light_badge`、`.warn`），不允許只用顏色表達。
3. 版面上主要 CTA 不緊貼高風險警示。

## 3. 字體

```
--font-sans: "Noto Sans TC", -apple-system, BlinkMacSystemFont, "PingFang TC", "Microsoft JhengHei", sans-serif;
```
Noto Sans TC 由 `config.toml` 的 `font = "Noto Sans TC:<Google Fonts URL>, sans-serif"` 載入；斷網時退回系統字體（PingFang TC／微軟正黑體），畫面不會壞。

| 層級 | 大小／字重 | Token |
|---|---|---|
| H1 | 32px／700 | `--fs-h1` |
| H2 | 24px／600 | `--fs-h2` |
| H3 | 19px／600 | `--fs-h3` |
| Body | 16px／400 | `--fs-body`（`baseFontSize = 16`） |
| Label | 14px／500 | `--fs-label` |
| Caption | 13px／400 | `--fs-caption` |
| Financial KPI | 34px／700（手機 28px） | `--fs-kpi` |

財務數字一律使用 `font-variant-numeric: tabular-nums`（`.hn-num`、`.metric .value`、`.kpi .n` 已套用）。金額格式沿用 `content/formatting.py`。

## 4. 間距、圓角、陰影、版寬

- 間距：`--space-1…8` = 4／8／12／16／20／24／32px。卡片內距 20–24px，卡片間距 16–24px。
- 圓角：`--radius-sm 8`、`--radius-md 12`（按鈕、輸入框）、`--radius-lg 16`（卡片）、`--radius-pill 999`（標籤）。
- 陰影：`--shadow-card`（靜態卡片）、`--shadow-raised`（hover）。不使用 glassmorphism。
- Focus：`--focus-ring` = 3px 半透明品牌紅外框。
- 版寬：`ui.page_width("form")` → 960px（Step 0–3）；`ui.page_width("wide")` → 1360px（Step 4–6、後台）。

## 5. 元件

### 已完成（Phase 1）

| 元件 | API | 說明 |
|---|---|---|
| Brand Header | `ui.brand_header(subtitle="")` | 華南標誌（`ui/assets/logo-hncb.png`，取自華南官網；檔案不存在時改用文字標識）＋產品名稱＋「黑客松原型・展示資料・非華南銀行正式服務」常駐標示 |
| Progress Stepper | `ui.stepper(current, labels, skipped=())` | 已完成 ✓、目前（紅框＋`aria-current`）、略過（虛線＋「已帶入」）、未完成（灰）。手機版改成「步驟 x／n：名稱」＋進度條 |
| Primary Button | `st.button(..., type="primary")` | 紅底白字、hover 深紅、focus ring、disabled 灰底 |
| Secondary Button | `st.button(...)`（預設） | 白底紅框紅字、hover 淡紅底 |
| 主要 CTA | `ui.cta_button(label, key, ...)` | 52px、粗體 |
| AI Action Button | `ui.ai_button(label, key, ...)` | 淺紫底深紫字 |
| Selection Card | `ui.selection_card(card_id, icon, title, desc, selected, button_key)` | 圖示＋標題＋說明＋卡內按鈕；選中時整張卡紅框＋「已選擇」 |
| Data Source Badge | `ui.source_badge(kind, text="")` | `account`／`registry`／`fs`／`manual`／`user`／`default`／`llm`／`ai`／`demo` |
| Status Pill | `ui.light_badge(light, label="")` | 圖示＋文字（良好／注意／警示／參考） |
| 圖示 | `icons.svg(name, size)` | 27 個細線 SVG，`currentColor`，不依賴 CDN |

所有按鈕都是**原生 `st.button`**，callback 與 session state 跟原本完全一樣。外觀靠 `st.container(key=...)` 產生的 `.st-key-*` class 套用：

| container key 前綴 | 效果 |
|---|---|
| `cta_` | 主要 CTA 尺寸 |
| `ai_` | AI 紫色按鈕 |
| `sel_` / `sel_on_` | 選擇卡（未選／已選） |

### 狀態矩陣（按鈕）

| 狀態 | Primary | Secondary | AI |
|---|---|---|---|
| 正常 | `#C40019` 底／白字 | 白底／`#C40019` 框與字 | `#F0EEF9` 底／`#6355A5` 字 |
| hover | `#A50015` | `#FDECEE` 底 | `#E4E0F5` 底 |
| focus | `--focus-ring` | `--focus-ring` | 紫色 ring |
| disabled | `#ECEEF3` 底／`#6A707C` 字 | 同左 | 同左 |
| loading | 搭配 `st.spinner("具體動作中…")`；按鈕文案不變 | | |

尺寸：一般 46px、主要 CTA 52px，圓角 12px。

### 待後續 Phase 實作

Financial KPI Card（改寫 `metric_card`）、AI Insight Card、Financial Knowledge Card、Risk Alert、Data Sufficiency Indicator、Scenario Comparison、Financial Chart Container、Banking Product Card、Consent Panel、Empty／Loading／Error State、Disclaimer。規格見 `docs/UIUX_AUDIT.md` §6.4。

## 6. CSS Selector 規則

| ✅ 允許 | ❌ 禁止 |
|---|---|
| `[data-testid="stMainBlockContainer"]`、`[data-testid="stBaseButton-primary"]` 等公開 testid | `[class*="css"]` |
| `.st-key-<key>`（`st.container(key=…)`） | `.st-emotion-cache-*`、`.e1abc23` 等 hash class |
| `[data-baseweb="input"]` 等 BaseWeb 元件屬性 | 依 DOM 層級深度的 selector |
| 自訂 `hn-*` class | 與 Streamlit 同名的通用 class（例如曾經撞名的 `.product`） |

## 7. 安全

- 任何文字放進 HTML 前都必須經過 `ui.esc()`。
- class 名稱若來自資料，要先比對白名單（例如 `light_badge` 會把不認得的值改成 `neutral`）。
- 圖示只來自 `ui/icons.py` 的固定字串。
- 不收集真實網銀帳密；所有展示畫面都有「黑客松原型」標示。

## 8. Logo 使用

`ui/assets/logo-hncb.png`（彩色）、`logo-hncb-inverse.png`（反白）取自華南銀行官網公開頁面，經團隊同意用於本黑客松原型。商標權屬華南商業銀行；正式上線或對外發布前，應依華南品牌規範重新確認。
