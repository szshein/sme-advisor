# Phase 3 交接（給接手的 coding agent）

最後更新：2026-12-03。原始需求：使用者貼上的「SME Advisor — Phase 3 財務決策深化與金融服務導流」規格（Module A–G）。
詳細設計見 `docs/PHASE3_IMPLEMENTATION.md`；資料與商品來源見 `docs/BENCHMARK_DATA.md`、`docs/PRODUCT_SOURCES.md`。

## 1. 工作環境

| 項目 | 值 |
|---|---|
| Worktree | `/Users/panpantung/gitrepo/sme-advisor-phase3` |
| 分支 | `feature/decision-advisory-phase3`，自 `origin/main` 2706475 建立；**已移除 upstream**（避免誤推到 main） |
| Commit 狀態 | **全部未 commit**（見 §5 檔案清單） |
| 另一個 worktree | `/Users/panpantung/gitrepo/sme-advisor`（分支 `uiux-redesign`，有 70 個已 staged 的截圖變更，屬於上一階段，**不要動**） |
| Python | 系統 python3 3.14 沒有套件；可用的 venv 在暫存目錄（可能被清掉）。重建：`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest playwright pyflakes && .venv/bin/playwright install chromium` |
| 本機預覽 | `streamlit run app.py --server.port 8503`（8501 是使用者的其他專案，**不得關閉**；8502 是 uiux-redesign 的預覽） |

**注意**：沒有安裝 watchdog 時，Streamlit 只會重新載入 `app.py`，**不會重新載入被 import 的模組**（`ui/advisory_ui.py`、`engine/*`）。修改模組後一定要重啟 Streamlit，否則畫面是舊程式。

## 2. 使用者的限制（必須遵守）

- 不得 push、不得 merge 或修改 main、不得 force push、不得自動部署 Streamlit Cloud；commit 前先問使用者。
- 不得 `git reset --hard`、`git clean`；不得覆蓋隊友未提交的修改。
- 不得把 `data/leads.json`（測試預約資料）、`secrets.toml`、API Key 加入提交。瀏覽器測試會送出預約：跑之前備份 `data/leads.json`，跑完還原。
- 不得刪除、跳過或弱化隊友的測試；若因 UI 改變必須調整，要說明原因並保留原驗收標準。
- 不得修改既有財務公式（`engine/` 既有函式）、`llm/`、`models/`。
- 不得虛構華南商品條件；LLM 不得產生財務數字、利率、額度、同業排名。

## 3. 已完成

| 模組 | 狀態 | 主要檔案 |
|---|---|---|
| A 融資結構（方案比較、搜尋、反推、悲觀、期限匹配、自償性短期） | 完成 | `engine/financing_mix.py` |
| A 漸進式揭露（7 張卡、補充／暫不提供／上傳財報、補充後重算、指紋觸發重新分析） | 完成 | `engine/disclosure.py`、`content/advisory.py`、`app.py: p3_save_supplement` |
| A 同業 Benchmark（seed 42、100 家、百分位、風險方向、情境預測） | 完成 | `engine/benchmark.py`、`scripts/generate_benchmark_mock.py`、`data/benchmark/` |
| B 四方案（現金／貸款／租賃／暫緩）、三種 NPV 口徑、交叉點、最高月租、廠房模型 | 完成 | `engine/acquisition.py`（只新增函式） |
| C 官方服務資料（2026-12-03 以 curl 查證）＋中立匹配 | 完成 | `data/hnb_services.json`、`engine/services.py` |
| D 報告頁整合與 UI | 完成 | `ui/advisory_ui.py`、`app.py: phase3_manufacturing／phase3_one_person`、`ui/style.css`（p3-*） |
| E 三個新 Demo（索引 3、4、5） | 完成 | `data/demo_personas.json`（只新增） |
| 下載報告含新段落 | 完成 | `content/report_export.py`（新增選用參數 `extra_sections`） |
| 文件 | 完成：IMPLEMENTATION、BENCHMARK_DATA、PRODUCT_SOURCES、DESIGN_SYSTEM §9、README | `docs/` |

## 4. 驗證狀態

- **pytest**：`246 passed, 0 failed, 0 skipped`（baseline 181 ＋ 隊友既有測試因新增 3 個 Demo 自動多 6 筆參數化 ＋ `test_phase3_engines.py` 40 ＋ `test_phase3_flow.py` 19）。pyflakes 無警告。
- **隊友測試的調整**（`tests/test_flow.py`，需寫進 QA 報告）：`test_report_keeps_downloads_and_actions_and_advanced_entry`、`test_advanced_manual_input_shows_health`、`test_whatif_sliders_recalculate` 原本沒有指定產業，會用預設產業「金屬製品／機械零件製造」，現在會進入製造業融資模組。改為以 `generic_profile()`（隊友 `filled()` 的零售業資料）驗證一般流程，**斷言內容完全不變**；製造業路徑的對應驗收寫在 `tests/test_phase3_flow.py`（逐項暫不提供、補充後解鎖健康度、敏感度重算）。上一階段已有的 `test_stepper_has_five_steps` 調整不在本次範圍。
- **瀏覽器**（Playwright）：
  - `scripts/qa/p3_new_demos.py`：三個新 Demo × 1440／768／390 → 修正後最後一次為 63/63 通過、無水平溢出、無錯誤、無巢狀 expander、模糊占位無數字。
  - `scripts/qa/p3_regression.py`：既有客戶與非客戶完整流程、原三個 Demo、預約、對話視窗、理專後台 × 三種寬度。重啟伺服器後最後一輪：**311/315 通過**，無錯誤、無溢出，`leads.json` 已還原。4 個失敗都是「融資敏感度重算」：
    - 既有客戶流程 × 3：該流程的填寫腳本把「最低現金」填成 80 萬，引擎推薦「全額自有資金（不新增融資）」，沒有借款，所以調整利率拉桿本來就不會改變數字 → **腳本的檢查條件要修**（沒有借款時改測「自有資金」拉桿，或改檢查最低現金）。
    - Demo 精準機械 @768 × 1：1440 與 390 都通過，疑似拉桿聚焦／時序問題，需重跑確認。
  - 執行方式：先啟動 `streamlit run app.py --server.port 8503`，再 `python scripts/qa/p3_new_demos.py OUT_DIR 1440,768,390`、`python scripts/qa/p3_regression.py OUT_DIR 1440,768,390`（可用 `QA_BASE` 環境變數改網址）。regression 會送出一筆預約，跑前後要備份還原 `data/leads.json`。

## 5. 待完成（依優先順序）

1. **修正 `scripts/qa/p3_regression.py` 的「融資敏感度重算」檢查**（見 §4），重跑確認 315 項全過。
2. `docs/screenshots/phase3/` 已在重啟伺服器後重拍（1440、390），反映最新程式；之後若再改畫面需重拍。
3. **撰寫 `docs/PHASE3_QA_REPORT.md`**（規格 G4 要求，尚未建立）：baseline 181、新增測試清單、完整 pytest 結果、UI 測試結果、隊友測試調整說明（§4）、未處理風險（`PHASE3_IMPLEMENTATION.md` §8）。
4. **C4 AI 個人化解釋**：尚未針對新模組呼叫 LLM。若要做：只把引擎結果（推薦配置、方案比較、取得方式）交給 `llm.client.call_text` 改寫成白話，依熟悉程度調整，用 `llm/verify.py` 的 `text_ok(build_allowed(...))` 檢查數字，不通過或無金鑰時用規則式文字；由使用者按鈕觸發，避免自動呼叫。
5. 選做：新 Demo 的 LLM 快取（`data/demo_cache/`，目前無快取時用規則式報告）；本金寬限期／循環額度還款模型；營業場所專用 Demo。
6. 完成後向使用者回報：實作摘要、財務計算驗證、操作方式、測試結果、git status、預覽網址、未完成問題；**等使用者確認才 commit／push**。

## 6. 三個新 Demo 的預期結果（引擎實際計算，供驗收比對）

| Demo（展示工具） | 預期 |
|---|---|
| 精準機械：設備＋週轉融資配置（資料完整） | 推薦自有 380,000＋短期 3,000,000（6 個月到期還本）＋長期 6,620,000（5 年）；DSCR 2.01；最低現金 562 萬；悲觀情境仍可行；「自有資金＋混合」（使用者想投入 200 萬）因第 0 個月低於安全水位而不適用；七項分析全部解鎖；同業比較可用 |
| 精準機械：設備＋週轉融資配置（資料不完整） | 「條件式建議」；推薦自有 380,000＋長期 9,620,000（5 年），DSCR 1.24；六張待解鎖卡片 |
| 小日子設計工作室：專業設備買／貸／租／暫緩 | 建議貸款購買（取得成本現值 237,715 最低、最低現金 740,000）；租賃最低現金最高（成本多 21,931）；交叉點第 25 個月；最高可接受月租約 7,773；暫緩的機會成本約 239,070 |

## 7. 已知設計決策（接手時不要誤改）

- 製造業融資情境不顯示既有 What-if、借款負擔能力與進階分析鎖定卡（避免重複指標，由新模組取代）；其他情境完全照舊。
- 到期一次還本、只支應暫時周轉金的短期借款視為自償性，本金不計入 DSCR（利息照計），到期還本由月度現金水位檢查。償債能力卡片與推薦配置使用同一口徑（有測試）。
- 使用者有長期年限偏好時只在該年限搜尋，無可行方案才放寬並說明（有測試）。
- 排序分層：穩健 → 現金緩衝足夠 → DSCR 足夠 → 其他，同層再比利息（有測試）。
- 一人公司取得方式比較是稅前、以資產使用期間計算；上方「關鍵指標」NPV 是原引擎（稅後、固定年數），畫面已註明口徑不同，不要硬改成相同。
- 廠房貸款專區不含獨資、合夥；系統的「一人公司」無法區分組織型態，所以一人公司營業場所只對應「購置自用營業場所貸款」。
