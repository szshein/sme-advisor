# 華南 中小企業財務決策顧問（黑客松 MVP）

中小企業老闆輸入公司狀況與想做的決策（擴廠、買設備、增聘、融資、貸款），系統用程式算出財務指標，再由 AI 用白話解釋、提示風險，最後導流到華南銀行的對應服務與真人顧問。

- **所有數字都由程式計算**（`engine/`），AI 只負責選題、解讀補充說明、合理性檢查與白話報告。
- **AI 失敗也不會壞掉**：沒有金鑰、斷網、AI 忙碌時，會自動改用規則式文字。
- 2026 臺大×華南 金融科技黑客松｜團隊「安啦沒問題」

---

## 目錄

1. [畫面一覽](#1-畫面一覽)
2. [在自己的電腦上執行](#2-在自己的電腦上執行)
3. [設定 AI 金鑰](#3-設定-ai-金鑰)
4. [部署到網路上（Streamlit Community Cloud）](#4-部署到網路上streamlit-community-cloud)
5. [Demo 當天檢查清單](#5-demo-當天檢查清單)
6. [修改產業數值與華南產品](#6-修改產業數值與華南產品)
7. [產生 demo 快取](#7-產生-demo-快取)
8. [AI 的安全機制](#8-ai-的安全機制)
9. [已知限制](#9-已知限制)
10. [常見問題](#10-常見問題)
11. [給工程師：專案結構與測試](#11-給工程師專案結構與測試)

---

## 1. 畫面一覽

| 畫面 | 網址 | 說明 |
|---|---|---|
| 客戶端 | `/`（首頁） | 五個步驟：開始 → 諮詢項目 → 公司背景 → 財務數據 → 建議報告（分析只是載入畫面；試算與預約在報告頁下方） |
| 理專後台 | `/advisor` | 預約名單，每 5 秒自動更新。**需要密碼**（名單含聯絡人姓名、電話） |

- **Demo 模式**：左側欄打開「Demo 模式」→ 選案例 →「直接看報告」，可以一鍵看到三個示範案例的完整報告。側邊欄也有「開啟理專後台」的連結。
- **開始方式**（Step 0：「您跟華南銀行有往來嗎？」）：
  - 🏦 **有，我有華南企業網銀** → 用展示帳號登入並勾選授權 → 公司與帳戶資料直接帶入（含薪轉人數、入帳推估營收、貸款），公司背景與財務數據頁都會顯示已帶入的資料，確認或修改即可。報告會多一張近 12 個月存款走勢圖。
  - 🏢 **沒有往來（或先不登入）** → 輸入統編（選填，即時查經濟部商工登記）→ 自行填寫。
  - 每個帶入的欄位都會標示來源（🔗 帳戶資料、🏛️ 商工登記、📄 財報）。

  **展示帳號**（只能登入這三個虛構帳戶；畫面上點一下即可自動填入）：

  | 案例 | 使用者代號 | 密碼 |
  |---|---|---|
  | 精準機械（購買設備） | `demo-machine` | `demo1234` |
  | 小日子設計工作室（增聘） | `demo-studio` | `demo1234` |
  | 阿明古早味小吃（週轉） | `demo-noodle` | `demo1234` |

  > 這是展示版登入：不連結任何真實網銀、不儲存輸入的帳密，畫面上也提醒不要輸入真實帳密。正式上線時由華南換成真正的企業網銀登入。
- **要問哪些資料**：依 `data/spec/SME_Advisor_Agent_Coding_Spec.xlsx` 工作表 4（資料需求矩陣）決定，每個諮詢項目各自有 Required／Optional／No Need：
  - 公司背景只問 L1 基本資料；財務數據頁問 L1／L2，必填在上、選填收在「補充財務數據」；No Need 不出現；L3 在報告後的進階分析才問。
  - 所有欄位空白開始，不預填建議值。必填題若有揭露的假設可用（例如示意利率、產業毛利率），旁邊有「不確定／暫時無法提供」可勾；計算引擎一定要用到的數字（例如投資金額）一定要填。新增、引擎尚未使用的欄位勾「不確定」時保留缺值，不代入任何數字。
  - 條件式欄位只在適用時出現（例如有新增借款才問還款方式、選擇比較租賃才問租金、餐飲業才問客數與客單價）。
  - 完整欄位對照（Excel 欄位 × 現有程式欄位、頁面、資料來源、Existing／Missing／Extra／Conflict）：`docs/欄位對照表.xlsx`，由 `python scripts/export_field_mapping.py` 產生。
- **建議報告新增區塊**：
  - 購買設備：設備取得方式比較（現金購買／貸款購買／租賃的初期支出、每月付款、稅前折現總成本、最低現金水位與流動性提示）。
  - 貸款、長短期融資：企業借款負擔能力評估（拉桿調整現金流、既有本息、目標 DSCR、利率，反推可負擔月付額與 3／5／7／10 年期參考本金，含壓力情境）。貸款也可以選「想知道最多可以借多少」，由系統反推借款金額。
  - 進階財務分析：報告最後詢問「想取得更深入的財務建議嗎？」，選「是」可上傳財報或手動輸入 L3 資料，顯示企業財務健康度（利息保障倍數、流動／速動比率、負債比、負債權益比、DSCR）；其餘進階報告標示開發中。
- **報告頁下方**：貸款試算（滑桿）、三種預約表單、下載報告（HTML 可直接列印成 PDF／Markdown）。
- **上傳財報**（報告頁「進階財務分析」，需先同意交由 AI 讀取）：格式不限（PDF、Excel、CSV、照片），放上去就由 AI 自動試讀數字；Excel／CSV 讀出的數字會比對原表格，對不上的剔除。讀取後可逐項修改，按「套用」才帶入。毛利率、淨利率會改用財報的實際數字（由程式計算），取代產業參考值。AI 無法使用時，Excel／CSV 會改由程式依科目名稱解析。

---

## 2. 在自己的電腦上執行

### 第一次（約 10 分鐘）

1. **安裝 Python 3.11**：到 <https://www.python.org/downloads/> 下載 3.11 版安裝。
   Windows 安裝時記得勾選 **「Add Python to PATH」**。
2. **打開終端機**：Mac 是「終端機」App；Windows 是「命令提示字元」。
3. **進到專案資料夾**（把路徑換成你放專案的位置）：
   ```bash
   cd 專案資料夾的路徑
   ```
   > 小技巧：Mac 可以輸入 `cd `（後面有空格），再把資料夾拖進終端機視窗，路徑就會自動貼上。
4. **安裝套件**：

   | Mac | Windows |
   |---|---|
   | `python3 -m venv .venv` | `py -3.11 -m venv .venv` |
   | `.venv/bin/pip install -r requirements.txt` | `.venv\Scripts\pip install -r requirements.txt` |

5. **啟動**：

   | Mac | Windows |
   |---|---|
   | `.venv/bin/streamlit run app.py` | `.venv\Scripts\streamlit run app.py` |

   瀏覽器會自動打開 <http://localhost:8501>。要關掉時，在終端機按 `Ctrl + C`。

### 之後每次

只要做第 2、3、5 步（進資料夾 → 啟動）。

---

## 3. 設定 AI 金鑰

沒有金鑰也能完整使用（報告改用規則式文字，三個 demo 案例仍會顯示預先產生的 AI 報告）。要啟用 AI：

1. 到 <https://aistudio.google.com/apikey> 用 Google 帳號登入 →「Create API key」。
   - 如果要你選專案，選「Create project」建立新的即可，不需要信用卡。
2. 把 `secrets.toml.example` 複製一份，放到 `.streamlit/` 資料夾，改名為 `secrets.toml`，內容填上金鑰：
   ```toml
   GEMINI_API_KEY = "你的金鑰"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   ADVISOR_PASSWORD = "自訂一組理專後台密碼"
   ```
3. 重新整理網頁，左側欄「AI 狀態」顯示 🟢 就成功了。

> 💡 **為什麼網站上要再設定一次？** `secrets.toml` 只存在你的電腦，刻意不上傳 GitHub。部署到 Streamlit Cloud 後，要在它的 Secrets 設定裡再貼一次，網站才讀得到。

> ⚠️ **金鑰就像密碼**：不要貼到群組、簡報或 GitHub。`.streamlit/secrets.toml` 已設定成不會被上傳。
> 如果不小心外流，到 AI Studio 刪掉那組金鑰、重新建立一組即可。

- 模型名稱可以換：`gemini-3.8-flash` 能力較強，但測試期間常因「需求過高」逾時；`gemini-2.5-flash` 已被 Google 棄用，請勿使用。

---

## 4. 部署到網路上（Streamlit Community Cloud）

完成後會得到一個 `https://xxxx.streamlit.app` 網址，評審用手機或電腦都能直接打開。**全程免費，約 20–30 分鐘。**

需要準備：一個 GitHub 帳號（<https://github.com/signup>）、上面的 AI 金鑰。

### A. 把專案上傳到 GitHub（用 GitHub Desktop，不用打指令）

1. 下載並安裝 **GitHub Desktop**：<https://desktop.github.com/>，打開後用 GitHub 帳號登入。
   - 第一次會問「Configure Git」的名稱與 email，直接用預設（你的 GitHub 帳號）即可。
2. 選單 **File → Add Local Repository…** → 選擇這個專案資料夾 → **Add Repository**。
   - 這個資料夾已經建立好 Git 了，所以會直接打開。
   - （如果是全新下載、沒有 Git 的資料夾，會出現「This directory does not appear to be a Git repository」→ 點 **create a repository**，Git ignore 選 **None**，再按 Create Repository。）
3. 左側「Changes」會列出約 49 個檔案。**快速確認清單裡沒有 `secrets.toml`**（已設定成不會上傳）。
   左下角 Summary 填 `第一版`，按 **Commit to main**。
4. 按上方的 **Publish repository**。
   - Name：例如 `sme-advisor`
   - 「Keep this code private」可勾可不勾（勾了比較安全；Streamlit 之後會請你授權讀取私人專案）。
   - 按 **Publish Repository**。
5. **檢查金鑰沒有被上傳**：到 GitHub 網站打開這個專案 → 進入 `.streamlit` 資料夾，裡面應該**只有 `config.toml`**，沒有 `secrets.toml`。

### B. 在 Streamlit Community Cloud 建立 App

1. 打開 <https://share.streamlit.io/>，選 **Continue with GitHub** 登入，並同意授權。
2. 按右上角 **Create app** → 問你是否已經有 App 時，點 **Yup, I have an app.**
3. 填寫：
   - **Repository**：選剛剛上傳的 `你的帳號/sme-advisor`
   - **Branch**：`main`
   - **Main file path**：`app.py`
   - **App URL**：可以自訂，例如 `hnb-sme-advisor`（網址會是 `https://hnb-sme-advisor.streamlit.app`）
4. 點 **Advanced settings**：
   - **Python version**：選 **3.11**（預設的 3.12 也測試過可以用）
   - **Secrets**：貼上下面三行（換成你的金鑰與自訂密碼），格式跟 `secrets.toml` 一樣：
     ```toml
     GEMINI_API_KEY = "你的金鑰"
     GEMINI_MODEL = "gemini-3.5-flash-lite"
     ADVISOR_PASSWORD = "自訂一組理專後台密碼"
     ```
   - 按 **Save**。
5. 按 **Deploy**。第一次大約需要 2–5 分鐘安裝套件，畫面右側可以看到安裝紀錄。
6. 看到首頁就完成了！
   - 客戶端：`https://你的網址.streamlit.app`
   - 理專後台：`https://你的網址.streamlit.app/advisor`

### C. 之後要更新內容

改完檔案後，打開 GitHub Desktop → 左下角填一句說明（例如「更新產品名稱」）→ **Commit to main** → **Push origin**。
Streamlit Cloud 會在 1–2 分鐘內自動更新網站。

### D. 部署後要改金鑰或模型

Streamlit Cloud 首頁 → 你的 App 旁邊的「⋮」→ **Settings → Secrets** → 修改 → Save（App 會自動重新啟動）。

---

## 5. Demo 當天檢查清單

**前一天**

- [ ] 用部署網址把三個 demo 案例都跑一次，確認報告正常
- [ ] 理專後台「管理」→ 清除測試時留下的預約

**上台前 10 分鐘**

- [ ] **打開網址喚醒 App**（閒置太久會休眠，第一次打開要等約 30 秒）
- [ ] 理專後台用**另一台裝置**打開（手機或另一台筆電），**先輸入密碼登入**，停在 `/advisor` 頁面（登入狀態只保留在那個分頁，不要關掉）
- [ ] 客戶端打開側邊欄 →「Demo 模式」開啟 → 選「精準機械」
- [ ] 確認左側欄「AI 狀態」顯示 🟢（就算不是 🟢，demo 案例也會用快取，不影響展示）

**建議的展示順序（主案例：精準機械）**

1. 開始頁選「有，我有華南企業網銀」→ 點「精準機械｜demo-machine」自動填入 → 勾選授權 → 登入（資料直接帶入，下一步選諮詢項目）
   - 想展示沒有往來的流程：選「沒有往來」，輸入一家真實公司的統編（例如 22099131），約 1–2 秒帶入登記資料
2. 選「購買設備」→ 公司背景確認 → 財務數據填完必填題 → 報告：一句話結論 → 指標 → 三情境 → 現金走勢 → 設備取得方式比較
3. 報告頁下方：貸款試算把年限拉到 6 年（DSCR 改善）→ 預約中小企業顧問 → 送出
4. 切到另一台裝置：理專後台幾秒內出現這筆預約與 AI 客戶摘要

> 時間不夠時：側邊欄「直接看報告」可以一鍵跳到報告頁。

---

## 6. 修改產業數值與華南產品

只需要編輯 `data/` 資料夾裡的 JSON 檔（可以用記事本、VS Code，或直接在 GitHub 網站上點檔案 → ✏️ 編輯）。

| 想改什麼 | 檔案 | 注意事項 |
|---|---|---|
| 產業毛利率、淨利率、成長率 | `data/industry_defaults.json` | 數字用小數（25% 寫 `0.25`）。更新成正式資料後，把 `"source"` 改成資料來源（例如 `"財政部113年同業利潤標準"`），報告就不會再顯示「示意數據」 |
| 華南產品 | `data/hnb_products.json` | 確認後把名稱的「[待確認]」拿掉，`"verified"` 改成 `true` |
| 折現率、稅率、利率示意值、DSCR 門檻 | `engine/common.py` 最上面的 `DEFAULTS` | 改完建議請工程同學跑一次測試 |
| Demo 案例 | `data/demo_personas.json` | 改完要重新產生 demo 快取（第 7 節） |

**JSON 格式小提醒**：文字要用英文雙引號 `"`、每一項之間用逗號、最後一項後面不能有逗號。改完可以貼到 <https://jsonlint.com/> 檢查格式。

---

## 7. 產生 demo 快取

demo 快取是三個示範案例「預先請 AI 寫好」的內容，存在 `data/demo_cache/`。開啟 Demo 模式時直接使用，不呼叫 AI，又快又穩；AI 臨時失敗時也會自動改用。

**什麼時候要重做**：修改了 demo 案例、產業數值、產品，或 prompt（`llm/prompts.py`）之後。

在自己的電腦上（已設定金鑰）執行：

| Mac | Windows |
|---|---|
| `.venv/bin/python scripts/build_demo_cache.py` | `.venv\Scripts\python scripts\build_demo_cache.py` |

- 約需 2 分鐘（免費方案每分鐘有 15 次上限，腳本會自動等待重試）。
- 某個案例失敗時，可以只重跑那一個：`.venv/bin/python scripts/build_demo_cache.py precision_machinery`
- 做完後用 GitHub Desktop 上傳（第 4 節 C），網站才會用到新的快取。

---

## 8. AI 的安全機制

- **AI 不計算任何數字**：所有數字由程式計算，AI 只能引用計算結果。
- **數字檢查**：AI 報告中的每個數字都會比對計算結果（依單位：元、萬、億、%），找不到依據的段落自動換成規則式文字。
- **燈號以計算為準**：整體與各指標的燈號一律由程式判定。
- **AI 從補充說明抽取的數字**必須真的出現在使用者原文中，並標示「AI 推斷」與原文依據；使用者自己輸入的值永遠優先。
- **未確認的產品**不會顯示任何利率或額度。
- **個資不外流**：聯絡人姓名、電話只存在預約名單，不會傳給 AI；理專後台需要密碼才能檢視，沒有設定密碼時一律不開放。

---

## 9. 已知限制

- **統編查詢依賴經濟部商工登記 API**：查不到、或 API 暫時連不上時會顯示訊息，並可一鍵改為手動填寫。營收、現金等財務數字是不公開資料，查不到。

- **免費方案有呼叫上限**：每分鐘約 15 次，跑一次完整分析約用 3–4 次。很多人同時使用時可能暫時改用規則式文字（畫面不會壞）。
- **Streamlit Cloud 閒置後會休眠**：demo 前 10 分鐘先打開網址喚醒。
- **理專後台名單會清空**：預約存在伺服器的檔案裡，App 重新部署或休眠後就會清空（demo 可接受）。
- **產業數值、產品、利率都是示意資料**，需由團隊依正式資料更新。
- **帳戶資料是虛構的**，授權流程只是模擬，沒有連結任何真實帳戶。

---

## 10. 常見問題

**Q：部署時出現紅色錯誤、App 起不來？**
打開 App 頁面，右側會顯示紀錄（只有 GitHub 專案的擁有者看得到），通常最後幾行會寫出錯誤原因。常見原因：
- **Main file path 填錯**：要填 `app.py`。
- **Python 版本**：到 App 的 Settings 確認是 3.11 或 3.12，改完後重新啟動（Reboot）。
- 還是不行的話，把紀錄最後 20 行截圖給工程同學。

**Q：「AI 狀態」不是 🟢？**
- ⚪ 未設定金鑰：Secrets 沒貼或格式錯誤（等號兩邊、引號要正確）。
- 🟠 暫時無法連線：AI 忙碌或超過每分鐘上限，等 1 分鐘會自動恢復。展開「AI 狀態」可以看到錯誤原因。

**Q：網址打開一直轉圈圈？**
App 在休眠中，等 30 秒左右會自動喚醒。

**Q：理專後台顯示「尚未設定密碼，暫不開放」？**
Secrets 裡還沒有 `ADVISOR_PASSWORD`，照第 4 節 D 加上一行即可。

**Q：理專後台看不到剛剛的預約？**
後台每 5 秒更新一次，稍等一下；若 App 剛重新部署過，舊的名單會被清空。

**Q：金鑰不小心上傳到 GitHub 了？**
立刻到 AI Studio 刪除那組金鑰並重新建立，再到 Streamlit Cloud 的 Secrets 換成新的。

---

## 11. 給工程師：專案結構與測試

```
app.py                  主程式（客戶端五步驟流程 + 頁面導覽）
pages/1_理專後台.py      理專後台（/advisor）
engine/                 確定性財務計算（不呼叫 LLM）：NPV、IRR、DSCR、三情境、敏感度、可信度、產品對應、貸款試算、
                        借款負擔能力與財務健康度（capacity.py）、設備取得方式比較（acquisition.py）
llm/                    Gemini 呼叫、prompt、輸出 schema、數字檢查、demo 快取
content/                題庫、欄位規格（field_spec.py，讀取規格 Excel）、規則式報告文字、免責聲明、報告下載、預約名單
models/                 pydantic 資料模型
ui/                     樣式與圖表元件
data/                   產業參考值、產品、虛構帳戶、demo 案例與快取、預約名單
scripts/                產生 demo 快取、產生欄位對照表
docs/                   欄位對照表.xlsx
data/spec/              規格 Excel（資料需求矩陣、產出反推欄位）
tests/                  單元測試（計算引擎、AI 防護機制、預約與試算、欄位規格、畫面流程）
```

執行測試：
```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

- 程式相容 Python 3.9–3.12（3.11、3.12 皆以乾淨環境實測過）；部署建議 3.11。
- `requirements.txt` 的版本已固定為實際測試過的版本。
- 計算公式與假設集中在 `engine/`，每個函式都有 docstring 與手算可驗證的測試案例，方便財務同學驗證。
