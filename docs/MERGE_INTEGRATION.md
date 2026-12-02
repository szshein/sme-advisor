# 合併紀錄：團隊新功能 × UI/UX 改版（2026-12-02）

- 合併方向：`origin/main`（bece3c1，PR #1 `phase1-phase2-redesign`）→ `uiux-redesign`（e201061）
- 共同祖先：de27e81
- 衝突檔案：`app.py`、`ui/style.css`；其餘 17 個檔案由 Git 自動合併，內容與隊友版本完全相同

## 解法原則

以隊友的 `app.py` 為骨架（流程、session state、資料欄位、財務邏輯全部保留），再把 UI/UX 改版的畫面層逐個函式移植上去。
沒有整份採用任何一方。`engine/`、`llm/`、`models/`、`data/` 未做任何修改。

## 保留的隊友功能

| 功能 | 位置 |
|---|---|
| 5 步驟流程：開始 → 諮詢項目 → 公司背景 → 財務數據 → 建議報告（原 Step 6 併入報告頁） | `wizard_page`、`STEPS`、`STEP_INDEX` |
| 依規格 Excel 動態呈現財務數據欄位；空白開始、必填 `*`、「不確定／暫時無法提供」、必填未填阻擋 | `step_financials`、`field_input`、`content/field_spec.py` |
| 長短期融資：借款金額 = 三種用途加總；使用者的長短期利率用於比較 | `step_financials.save`、`compare_options` |
| 貸款：「最多可以借多少」依償債能力反推 | `derive_loan_capacity` |
| 如果……會怎樣？互動試算（取代原貸款試算） | `whatif_panel`、`engine/whatif.py` |
| 設備取得方式比較（現金／貸款／租賃） | `acquisition_panel`、`engine/acquisition.py` |
| 企業借款負擔能力拉桿 | `capacity_panel`、`engine/capacity.py` |
| 進階財務分析（L3）：模糊預覽＋解鎖卡、財報上傳（需同意交給 AI）、手動輸入、財務健康度 | `advanced_section`、`health_section`、`l3_manual` |
| 預約名單新增欄位（補充資料、進階資料、不確定欄位） | `submit_booking` |

## 移植到新流程的 UI/UX 成果

| 項目 | 說明 |
|---|---|
| 官網式頁首、步驟列、置中標題與麵包屑 | 步驟列改為新的 5 步驟 |
| 官網式頁尾、貼心提醒帶 | 每頁 |
| 右下角線上助理／真人客服 | 助理的步驟說明已改寫為新流程（`ui/assistant.py`） |
| 選擇卡、面板、膠囊按鈕、來源標籤 | 入口、諮詢項目、公司背景、財務數據、預約 |
| 「不會算？」算法與計算機 | 套用到新財務數據頁的每一題（`q_*` 與 `x_*` 欄位都支援） |
| 專有名詞底線＋說明 | 報告各區塊、方案卡 |
| 報告主欄／側欄版面、方案卡（含利率試算） | 隊友的新區塊依序插入 |
| 隊友新功能的 CSS | 改用 Design System token（移除舊綠色重複樣式） |

## 合併時的調整

| 調整 | 原因 |
|---|---|
| 補充財務數據由 expander 改為開關（`w_show_extra`），收合時以 `keep_q`／`keep_x` 立即存回答案 | 題目內的「不會算？」也是 expander，Streamlit 不允許巢狀 |
| 「不會算？」計算機輸入框改為空白開始 | 與隊友「財務數據頁全部空白開始」的規則一致 |
| 保留隊友的文案：「產生分析報告 →」、「接下來，讓我們幫您」、必填提示用 `st.warning` | 隊友測試以這些文字為契約 |
| `tests/test_flow.py::test_stepper_has_five_steps` 改為解析新的步驟列 HTML | 斷言（5 個步驟名稱）不變，只改解析方式 |
| 「如果……會怎樣？」、設備比較表格改用 `.hn-table`；移除表情符號，改用 SVG 圖示與標籤 | Design System 一致 |
| 方案卡的「預約」按鈕改為展開同頁的預約區（原本跳到 Step 6） | Step 6 已併入報告頁 |

## 驗收後修正（2026-12-02）

| 問題 | 修正 |
|---|---|
| 點「看報告」後「展示工具」選單仍遮住頁面 | 載入案例時 `menu_ver` 加 1，選單在元件樹中的位置改變，前端重新建立收合的選單 |
| 手機版浮動按鈕文字換行 | `white-space: nowrap`、手機版內距與圖示縮小 |

## 新增測試

`tests/test_merge_ui.py`：補充財務數據開關關閉再打開答案仍在、計算機帶入並取消「不確定」、載入案例後選單收合。
