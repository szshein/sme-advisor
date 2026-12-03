# 華南金融服務來源與查證紀錄

- 查證日期：**2026-12-03**（以 HTTP 讀取華南銀行官網公開頁面，只摘錄頁面上的文字）
- 資料檔：`data/hnb_services.json`（Phase 3 金融服務匹配使用）；原有 `data/hnb_products.json` 未修改，仍供其他情境使用。
- 原則：不虛構商品、資格、利率、額度、優惠、保證條件或核貸承諾。卡片上的金額、利率、期間、月付額是本系統依分析結果計算的**示意試算**，不是銀行報價。

## 1. 已查證的官方服務

| product_id | 官方名稱 | 提供機構 | 官方頁面 | 官網載明的內容 | verification_status |
|---|---|---|---|---|---|
| `hn_working_capital` | 週轉金貸款 | 華南商業銀行 | [working_capital_loan](https://card.hncb.com.tw/wps/portal/HNCB/cor_finance/loan/corp_loan/working_capital_loan) | 快速取得一年以內短期營運資金；項目：國內應付帳款週轉金貸款、國內信用狀貸款、透支、墊付國內票款；本行保有最終核貸權 | official_name_verified |
| `hn_equipment_loan` | 中長期融資－購置機器設備貸款 | 華南商業銀行 | [long_term_financing](https://card.hncb.com.tw/wps/portal/HNCB/cor_finance/loan/corp_loan/long_term_financing) | 供國內廠商採購具有整體性或獨立性之全新機器設備 | official_name_verified |
| `hn_mid_long_term` | 中長期融資－中長期（擔保）貸款 | 華南商業銀行 | 同上 | 協助企業投資或建立中長期營運資金之計劃 | official_name_verified |
| `hn_business_premises` | 中長期融資－購置自用營業場所貸款 | 華南商業銀行 | 同上 | 供工商企業購買自用營業場所，以拓展業務或改善營業環境需要 | official_name_verified |
| `hn_factory_loan` | 廠房貸款專區 | 華南商業銀行 | [factory](https://card.hncb.com.tw/wps/portal/HNCB/cor_finance/loan/corp_loan/factory) | 適用對象：中小企業（不含獨資、合夥）且無信用不良；用途：新購自用廠房、既有廠房轉貸；最高 8 成；最長 20 年；實際利率及金額以最後核准為準 | official_terms_quoted |
| `hn_phoenix_loan` | 微型創業鳳凰貸款 | 華南商業銀行（勞動部微型創業鳳凰貸款） | [mini_phoenix_loan](https://www.hncb.com.tw/wps/portal/HNCB/per_finance/loan/business/mini_phoenix_loan) | 負責人年齡／性別／離島、創業課程 18 小時、員工（不含負責人）未滿 5 人、設立 5 年內等資格；最高 200 萬元；前 2 年免息；最長 7 年；須移送信保基金 | official_terms_quoted |
| `hn_leasing` | 華南金融集團租賃相關服務諮詢（華南國際租賃） | **華南國際租賃股份有限公司**（華南商業銀行百分之百持股之子公司，為不同法人） | [huanan_leasing](https://card.hncb.com.tw/wps/portal/HNCB/about-hn/hnfhc/huanan_leasing) | 提供融資租賃等相關業務；營業項目：租賃業務、分期付款買賣業務及應收帳款受讓業務等 | provider_verified_terms_unverified |

網站導覽：<https://card.hncb.com.tw/wps/portal/HNCB/sitemap>（以此確認中長期融資、廠房貸款專區、華南國際租賃的實際頁面）。

## 2. 尚未查證／官網未列出的條件

| 項目 | 狀態 | 本系統的處理 |
|---|---|---|
| 週轉金貸款、中長期融資的額度、利率、期限 | 官網未列出 | 只顯示示意試算，標示「需洽華南銀行營業單位確認」 |
| 購置機器設備貸款是否適用二手設備 | 官網僅寫「全新機器設備」 | 卡片列為「需進一步確認」 |
| 中長期（擔保）貸款的擔保品條件 | 官網未列出 | 卡片列為「需進一步確認」 |
| 廠房貸款專區對「一人公司」的適用性 | 官網排除獨資、合夥；本系統的「一人公司」無法判斷組織型態 | 一人公司營業場所改對應「購置自用營業場所貸款」，不推薦廠房貸款專區 |
| 鳳凰貸款資格 | 取決於負責人個人條件 | 只以「員工 ≤ 5、設立 ≤ 5 年」做初步篩選，卡片標示「需確認資格」，不試算金額 |
| 華南國際租賃的設備租賃商品、租金、租期 | 未查證 | 只提供「租賃相關服務諮詢」入口，不宣稱已取得報價；租賃比較使用**使用者輸入**的租金 |
| 信用保證（信保）條件 | 未查證 | 不顯示信保條件；僅於鳳凰貸款引用官網「須移送信保基金」文字 |

## 3. Mock 與正式資訊的區分

| 類型 | 來源 | 畫面標示 |
|---|---|---|
| 官方名稱、官網文字 | 官網（附查證日期與連結） | 「官網資訊（2026-12-03 查證）」 |
| 示意融資金額、利率、期間、月付額 | 本系統依推薦配置計算（`engine/financing_mix.py`、`engine/acquisition.py`） | 「依本次分析的示意試算」＋「不是銀行報價或核貸條件」 |
| 示意利率預設值 3.0%／3.5% | `engine/common.py` DEFAULTS | 「示意利率」 |
| 原有產品清單 `hnb_products.json` | 團隊既有資料（名稱標 `[待確認]`） | 非 Phase 3 情境沿用，未修改 |
| DSCR 門檻 1.0／1.25 | 系統示意值 | 「不代表華南銀行核貸標準」 |

## 4. 中立原則

- 建議現金購買或全額自有資金：不推薦貸款商品，顧問諮詢標示為非必要。
- 建議租賃：優先顯示租賃分析，只提供已查證機構（華南國際租賃）的諮詢入口。
- 建議暫緩或所有融資方案都不安全：明確顯示「目前不建議申請新增融資」與應改善的條件，保留自主預約顧問，**不預設送出任何申請**。
