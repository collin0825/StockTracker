# Personal Wealth OS（台股研究室 × AI 記帳）

個人使用的財務作業系統：台股研究與策略驗證工作台，加上 Apple Pay 自動記帳、AI 分類、信用卡對帳、淨資產儀表板與跨模組 AI 顧問。專案在 `~/Desktop/Projects/stock-research`，服務在本機 Podman 執行。前端使用 **Vite + React.js + Tailwind CSS**，後端使用 **FastAPI**，主資料庫為 **PostgreSQL**，以 **Podman／Compose** 自架。

![總資產總覽](docs/screenshots/wealth.jpg)

![手機](docs/screenshots/phone.jpg)

## Wealth OS（記帳 × 淨資產 × AI）

模組化單體：既有台股研究視為 `market`，新增 `app/modules/ledger`（記帳，`ledger` schema）與 `app/modules/wealth`（淨資產、顧問，`wealth` schema），共用 `app/core`（指標、embedding、API key）。

- **Apple Pay 自動記帳**：iOS 捷徑「交易」自動化 POST 到 webhook，3–9 ms 回 202；`client_id` 加上 ±2 分鐘滑動窗口去重；可離線累積後批次補傳。設定見 [Apple Pay 捷徑](docs/apple-pay-shortcut.md)。
- **分類**：商家正規化 → 精確記憶 → bge-m3 向量記憶（≥0.85）→ A9 LLM → 待確認。人工修正會成為記憶，同商家下次不再問。細節見 [記帳說明](docs/ledger.md)。
- **對帳**：信用卡 CSV 匯入（中文欄名、民國年），金額＋日期窗口＋商家相似度配對，繳款列轉成轉帳。
- **淨資產**：現金＋持股市值－卡片負債，每日 23:50 快照；預算 80%／100% 時由你自己的 Telegram bot 提醒（21:00）。
- **提醒**：繳款日或任何要記得的事，在網站、傳文字「提醒我每月 5 號繳房租 15000」或傳帳單照片都能設定；到期前由你的 Telegram bot 通知，按「已繳」可以順便記帳。照片只由家裡的模型讀，讀完就丟。見 [Telegram](docs/telegram.md#設定提醒)。
- **拍照記帳**：拍電子發票就讀 QR code（不用模型），其他收據由家裡的模型讀；核對後才入帳，同一張發票只會記一次。網站的 ＋ 和 Telegram 都可以。見 [拍發票或收據](docs/ledger.md#拍發票或收據)。
- **匯入信用卡帳單**：PDF（含有密碼的）、照片或 CSV。每一行先給你確認，程式核對加總，和已經記的帳自動配對，並更新繳款提醒。網站和 Telegram 都可以。見 [匯入信用卡帳單](docs/ledger.md#匯入信用卡帳單)。
- **AI 顧問（A10）**：規劃 → 呼叫 11 個查詢工具 → 依證據回答，不用自由 SQL。另有 MOPS 重大訊息／新聞 RAG，引用必須出自檢索結果。
- **籌碼流向**：外資、投信、自營商最近買賣了哪些產業，用一張泡泡圖看力道，另有同買／同賣與連買／連賣排行；個股研究頁有近 20 日的買賣超。見 [籌碼流向](docs/institutional-flows.md)。
- **外部 MCP**：系統管理員可接入其他服務的 MCP 工具，讓 AI 財務顧問查詢內建來源沒有的資料。見 [MCP](docs/mcp.md)。
- **帳號**：可以讓家人用註冊連結或家庭邀請連結自己建立帳號，也可以讓從 Tailscale 連進來的人按一下就登入；兩者預設都關閉，由系統管理員開啟。見 [登入與多使用者](docs/auth.md)。
- **手機**：窄螢幕有底部導覽列，可以加到主畫面當 App 用（「帳號與登入 → 安裝到手機」有步驟）。記帳總覽有每日支出月曆和分類圓餅圖，點一下就列出那些交易。按 ＋ 用數字鍵盤記一筆；**沒有網路也能記**，連上後自動送出，不會重複。完整的 App 安裝與離線開啟需要 HTTPS，例如 `tailscale serve`。
- **深色與淺色**：網頁與手機同一套主題，預設跟隨裝置，也可以在「帳號與登入 → 外觀」自己選。見 [介面與主題](docs/ui.md)。
- **家庭共享**：建立共用帳本並用連結邀請家人，角色分成擁有者、編輯者、記帳者與檢視者；可以把某個個人帳戶分享給家人看，也可以對某位成員隱藏一個共用帳戶。可以記誰先付、誰分攤，算出誰該還誰，也能把一筆個人消費分享過去而不重複計算。個人帳本永遠只有自己看得到。見 [權限與家庭共享](docs/permissions-and-sharing.md)。
- **Telegram**：每個人按一個按鈕就有自己的 bot：傳「午餐 120」就能記帳，也能查支出、預算與收盤價，並收自己的報告與預算提醒；系統告警由另一個專用 bot 送給系統管理員。見 [Telegram](docs/telegram.md)。
- **監控**：Prometheus（9090）＋ Grafana（3000）三張儀表板，異常會送到系統管理員的手機。見 [監控](docs/observability.md)。
- Embedding 使用遠端 Ollama 上的 `bge-m3`（1024 維），本機不跑模型，見 [Embedding server](docs/embedding-server.md)。規劃與取捨見 [Wealth OS 規劃](docs/wealth-os-plan.md)。

**多使用者**：帳號密碼登入，**每個人的自選股、策略、回測、模擬帳戶、監控、記帳與淨值彼此分開**。模型、Agent、排程、資料來源與外部 MCP 只有系統管理員能操作。支援強制改密碼、登入裝置管理、錯誤鎖定、登入紀錄，以及給腳本用、可限定權限範圍的個人存取權杖；每個人有自己的 AI 額度。見 [登入與多使用者](docs/auth.md)。

**外幣**：帳戶與交易支援 19 種外幣，依台灣銀行牌告中價換算進支出與淨值，見 [記帳說明](docs/ledger.md)。

**自動部署**：合併進 `main` 後，主機自動備份資料庫、更新，失敗時自動回復上一版。見 [自動部署](docs/deploy.md) 與 [部署到 Windows Server](docs/windows-server.md)。

**備份與補跑**：每天或每週自動備份並加密（也可以關閉），異常時送告警；主機關機時錯過的排程，恢復後會補做一次。見 [備份與還原](docs/backup.md) 與 [排程](docs/events-and-schedules.md)。

**接下來**：手機優先與家庭共享，見 [下一個里程碑](docs/next-milestone.md) 與 [權限與共享架構](docs/permissions-and-sharing.md)。

A9／A10 初始關閉。沒有 LLM 時，分類只走記憶，其餘進待確認；到「記帳設定 → AI」選擇路由後才會呼叫模型。

## 三階段策略研究升級

已加入策略管理、15個明列因子、四套可編輯策略、AND／OR與權重、資料新鮮度檢查、版本選股快照與CSV、研究卡、同規則回測比較與固定參數樣本內外切分、T+5／10／20成績單、報告候選及變動圖表、自然語言／AI策略草稿，以及美股／總經／全球事件／夜盤脈絡。

- 操作與計算口徑：[策略研究說明](docs/strategy-research.md)
- CI及可選雲端批次：[GitHub Actions](docs/github-actions.md)
- 沿用八個工作角色、PostgreSQL、來源與事件管理、地端／雲端路由及成本政策。
- 選股快照／草稿預設保存90天，訊號／成績單730天，可在前端調整。
- 夜盤來源初始停用，需FINMIND_TOKEN及資料集權限；05:30報告不保證免費來源已公布完整夜盤。

## 已實作的第一版

- 黑色高對比研究介面、研究總覽、日／週／月／年 K、成交量與 MA20／60／120／240 均線、個股研究筆記、自選清單與條件選股。
- 普通股的均線交叉／區間突破回測：下一交易時點撮合、費用、滑價、成交量限制、資金曲線、逐筆交易與資料快照。
- 向前模擬帳戶、待成交委託、持倉與現金帳務。
- 十一個 Agent（含 A9 記帳分類、A10 財務顧問、A11 看圖與提醒）的啟停、執行、模型綁定、角色呼叫配額及每日付費上限。
- **資料來源／網站後台**：新增、編輯、複製、停用、替換 API URL、RSS、網站、JSON 欄位對應與 CSS 選擇器。
- **排程後台**：時間、IANA 時區、星期、台股交易日、來源清單、資料截止及交付截止時間；全域啟停與手動執行。
- 背景工作、資料品質、來源摘要報告、Telegram Outbox 與交付狀態；Telegram Token／Chat ID 設定、最近對話選擇、連線檢查與手動測試。
- **Ollama、Gemini、OpenAI Responses、Claude Messages** 四種原生 Adapter；價格、Token、次數、逾時、全域及角色預算控制。
- **股價與即時五檔接入介面**：正規化報價寫入、來源／延遲／重播標記、WebSocket 推送、欄位與時間順序檢核。

全新安裝時，LLM、付費呼叫、Telegram 發送及自動排程初始均關閉。此機目前已啟用兩輪日常排程與使用者保存的 Telegram；一般／雲端推論仍關閉，事件明確指定地端 Gemma。未提供雲端金鑰也可以研究、回測與產生規則報告。

## 啟動

需要可運作的 Podman machine／Podman Engine 及 Compose provider，電腦上不用安裝 Python 或 Node。在專案目錄執行：

```bash
cd ~/Desktop/Projects/stock-research
sh scripts/configure.sh
# 在 .env 填入 OLLAMA_BASE_URL 等本機設定後啟動
podman compose up -d --build
```

- 應用：[http://127.0.0.1:8088](http://127.0.0.1:8088)。第一次登入的帳號是 `admin`，密碼是 `.env` 的 `INITIAL_ADMIN_PASSWORD`，登入後會要求變更（見 [登入與多使用者](docs/auth.md)）。
- API 文件：[http://127.0.0.1:8008/docs](http://127.0.0.1:8008/docs)
- PostgreSQL（pgvector）：`127.0.0.1:55432`，資料庫及使用者 `twstock`，密碼於本機 `.env`。
- Grafana：[http://127.0.0.1:3000](http://127.0.0.1:3000)（`admin`／`.env` 的 `GRAFANA_ADMIN_PASSWORD`）；Prometheus：[http://127.0.0.1:9090](http://127.0.0.1:9090)
- Apple Pay webhook 閘道（選用）：`podman compose --profile funnel up -d webhook-gateway` → `127.0.0.1:8089`

`configure.sh` 在 `.env` 不存在時建立它並產生隨機資料庫密碼；已存在時只補上空白的 `CREDENTIAL_ENCRYPTION_KEY`、`GRAFANA_ADMIN_PASSWORD`、`MCP_TOKEN`、`INITIAL_ADMIN_PASSWORD`，不覆蓋已有值。所有服務預設僅對本機公開埠；遠端使用前設定 `APP_TOKEN`、登入通道及 TLS。

Docker 使用相同映像定義與 Compose：

```bash
docker compose up -d --build
```

映像不依賴 Docker socket、host networking 或 privileged 模式。Podman 實際啟動與驗收結果見 [驗證紀錄](docs/verification.md)；Docker daemon 尚未在此環境實跑。

查看與停止服務：

```bash
podman compose ps
podman compose logs --tail=80 api worker-data worker-research
podman compose stop
```

PostgreSQL 使用 named volume `database-vector`，停止服務會保留資料。共有十一個長駐服務（postgres、api、5 個 worker、scheduler、web、prometheus、grafana）、一次性的 `migrate` 服務，以及兩個選用服務：`funnel` profile 的 `webhook-gateway` 與 `mcp-server` profile 的 `mcp`。

## 第一次使用

1. 在「資料來源與網站」點「同步免費來源」取得已啟用、免金鑰的真實資料。首頁優先顯示真實台股，DEMO 資料不納入正式觀察清單及報告。
2. 加入自選股後自動排入三年歷史；其餘上市櫃股票及 ETF 以全市場來源補抓十八個月。18:40 排程檢查新增自選與缺漏；首次補抓分批執行，遇額度會延後，總覽顯示進度。三大法人買賣超另外補最近 60 個交易日。
3. 到「個股研究」選擇真實股票／ETF 並加入自選清單；首頁呈現加權指數及前四檔自選股，可在自選頁調整順序。
4. 到「資料來源與網站」設定需要的來源與後端 key reference，再同步 FinMind 歷史資料、財報、新聞或總經。
5. 編輯「排程管理」，確認整理時間、來源與盤前截止時間，再開啟自動排程。
6. 系統管理員到「Telegram 機器人」設定開通用 bot 並建立告警 bot；之後每個人到「我的 Telegram」按「連接 Telegram」。操作步驟見 [Telegram](docs/telegram.md)。

## 已串接的資訊來源

目前內建 **41 個來源設定**，可在「資料來源與網站」管理 URL、Adapter、金鑰、啟停與更新結果。下表描述程式已支援的內容；「已串接」不表示該來源此刻已更新或帳戶已有權限。最近成功時間、失敗原因與資料日期以管理頁為準。

| 來源 | 取得的資訊 | 金鑰／接入狀態 |
| --- | --- | --- |
| TWSE 證交所官方 API／歷史資料介面 | 上市股票與 ETF 日線、OHLC、成交量、成交額 | 免金鑰；已串接最新收盤、OpenAPI 及歷史補抓 |
| TPEx 櫃買中心官方 API／歷史資料介面 | 上櫃股票與 ETF 日線、成交量、成交額 | 免金鑰；已串接最新收盤及歷史補抓 |
| TWSE 指數與成交統計 | 加權指數日線、大盤成交統計 | 免金鑰；OpenAPI 與最新月份來源並存 |
| TWSE／TPEx 公司基本資料 | 公司名稱與產業分類 | 免金鑰；用於整體產業及自選股分析 |
| TWSE／TPEx 三大法人 | 個股法人買賣超股數、全市場法人買賣金額 | 免金鑰；個股與大盤分開，失敗時保留缺漏狀態 |
| TWSE／TPEx 公開資訊資料集 | 月營收、一般業損益表、一般業資產負債表、重大訊息 | 免金鑰；目前不宣稱涵蓋所有金融業財報格式 |
| TWSE 開休市日曆 | 台股交易日與休市日 | 免金鑰；供排程及行情日期判斷 |
| Fed RSS | 貨幣政策新聞標題、摘要與原始連結 | 免金鑰；已完成 RSS 接入 |
| 中央社 RSS | 產經證券、科技、國際新聞標題、摘要與原始連結 | 免金鑰；已完成三個 RSS 接入 |
| FinMind | 自選股歷史日線、可配置其他資料集；另有可選台指期夜盤來源 | `FINMIND_TOKEN`；Adapter 已完成，需自行提供 Token／核對資料集權限 |
| Alpha Vantage | SPY／QQQ／SMH 等可配置美股日線 | `ALPHA_VANTAGE_API_KEY`；Adapter 已完成，受免費帳戶額度限制，非即時行情 |
| FRED | 美債利率、匯率等可配置總經時間序列 | `FRED_API_KEY`；Adapter 已完成，需自行提供 Key |
| GDELT | 全球新聞事件搜尋 | Adapter 已完成，初始停用；實際可用性取決於來源 |
| SEC EDGAR | 美股公司申報資料及文件索引 | 初始停用；需填具有效聯絡方式的 `SEC_USER_AGENT` |
| BLS／BEA／台積電 IR 網站 | 經濟發布日曆、財報頁面的連結發現與索引 | 可管理的 HTML 擷取；不是完整事件解析或新聞全文，需核對網站結構及使用條件 |

完整 **41 個來源 ID、URL、預設啟停及金鑰參照**見 [資料來源清單](docs/data-sources.md)；免費 Key 申請入口見 [免費 API 金鑰](docs/free-api-keys.md)。本次搬移沿用既有 PostgreSQL 資料，不會重建行情或憑證。

自選股歷史回補範圍為三年，其餘股票／ETF 為十八個月，分批執行並遵守來源額度。這是抓取範圍，已入庫日線永久保留；不代表所有個股的回補都已完成。容量估算見 [資料保存與容量規劃](docs/storage-capacity.md)。

目前未接外部券商即時報價／五檔，也未啟用 Yahoo 內部介面或需執行 JavaScript 的網站爬蟲。美股與總經的付費／免費帳戶額度由各供應商決定。

## 管理 API 與爬蟲網站

每個來源可選擇內建 Adapter，或通用 `json_bars`、`json_facts`、`json_events`、`rss`、`html`。同格式來源可換 URL；格式不同時要同步修改欄位對應。

JSON 日線範例：

```json
{
  "adapter": "json_bars",
  "market": "TWSE",
  "root_path": "data.items",
  "mapping": {
    "code": "symbol",
    "name": "name",
    "date": "date",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "volume": "volume"
  }
}
```

需要 key 的來源，可在來源編輯視窗輸入金鑰，使用 Fernet 加密存入 PostgreSQL，或放於後端 `.env` 的 `CUSTOM_API_KEY`，來源的 key reference 設為 `CUSTOM_API_KEY`；可透過進階設定指定 `api_key_param`，或 `auth_header` 搭配 `auth_scheme`。金鑰不進入前端或來源 URL。

FinMind 預設取得自選股原始日線。複製該來源後，可在設定指定免費資料集，例如：

```json
{"adapter":"finmind","dataset":"TaiwanStockFinancialStatements","start_date":"2024-01-01"}
```

網站擷取使用 HTTPX、feedparser、BeautifulSoup。`html` Adapter 目前做同網域連結與文件發現，可配置 `link_selector` 及 `keywords`；不會自動抓取所有新聞全文。需要執行 JavaScript 的網頁，需另外開發並驗證對應的瀏覽器 Adapter。

新增內網資料來源須在後端設定 `DATA_EXTRA_HOSTS` 明確允許該主機，避免任意內網存取。來源修改會保存設定版本，不覆蓋歷史行情版本。網站條款、RSS 使用範圍及發布時間依來源各別管理。

## 從前端接入 LLM

1. 到「模型與成本」新增或設定模型，直接在密碼欄貼上 API Key；後端加密保存，回應不回傳原文，不需要修改 `.env`。
2. 按「讀取此端點的模型清單」，選模型、Token 上限、每日次數與費率。讀取清單只列模型，不執行推論。
3. 同一端點可按「此端點加模型」建立多個配置，共用金鑰參照；A3／A6 可以綁不同配置。新配置初始停用。
4. 在「Agent 管理」設定角色開關、模型及呼叫額度；最後從「模型與成本」開啟全域推論，無需重啟。
5. 付費模型另需明確允許付費、正確價格表及足夠預算。勾選免費不會改變供應商帳戶的計費方案。
6. 完成後可在總覽／報告按「手動整理一次」，追蹤收集、事件整理及報告進度；此按鈕不自動寄 Telegram。

既有地端配置已改用 `gemma4:26b-a4b`，A3 整理事件、A6 產生質性研究結論；新主機必須先安裝相同模型或在前端改選實際可用模型。價格、均線、回測、帳務與風控由程式計算。雲端配置與既有金鑰沿用資料庫，這次搬移不開啟雲端推論。

Gemini 建立金鑰、免費方案與本機評估見 [模型接入與分工](docs/model-routing.md)。原生契約、限額及降級見 [LLM 介面](docs/llm-adapters.md)。

## 每日事件與排程

管理分三層：「資料來源與網站」管理 API／爬蟲與 Key；「Agent 與事件」定義來源清單、工作角色、模型路由及交付間隔；「排程管理」只選事件與觸發時間。可新增自訂事件，不限於八個 Agent。來源清空表示不抓新資料，改整理已入庫內容。

| 排程 | 觸發時間（台北） | 目標交付 |
| --- | --- | --- |
| 每日盤前整理 | 05:05 | 05:30 |
| 每日盤後整理 | 17:50 | 18:30 |

台股交易日執行，舊日期排程已停用歸檔。美股一般收盤對應台灣夏令隔日04:00／冬令05:00；目前05:05開始整理，免費來源若尚未更新仍顯示實際交易日與缺漏，不能保證所有資料五分鐘內公布。

A3、A6 可各別選：只雲端、只地端、地端失敗後指定雲端備援。雲端仍須模型及全域推論啟用，付費政策與預算有效；不自行切換模型。本機配置使用 Gemma，Gemini 保留使用者的 Key，但尚未啟用雲端推論。

地端已啟用 Thinking，Output Token 設為不限制（Ollama `num_predict=-1`），上下文16,384、逾時360秒，仍保存實際用量與次數配額。模型設定頁可修改。思考內容不寄送，只輸出通過格式與引用檢查的結論；量化數值、排名及圖表由程式產生。

手動整理預設不寄送；報告頁可明確發送。若透過事件 API 使用 `?deliver=true`，會在完成後交付，這需使用者明確要求。排程交付由獨立 Monitor Worker 處理，避免模型阻塞寄送；模型失敗保留規則報告，未知交付不盲目重送。

本機需持續開機，Podman、網路與模型服務需運作。歷史覆蓋檢查18:40、消息清理03:20屬資料維護，不佔用額外Agent事件；清理時間可在資料庫頁調整。

## 產業分析與保存

報告分「整體市場與產業」及「我的自選股」。全市場普通股包含等權漲跌、漲跌廣度、成交額及比重、三大法人籌碼、產業消息；沒有自選也能分析。成交額是交易熱度，法人股數乘同日收盤價才是估算方向，不能宣稱為實際資金淨流入。大盤另列官方法人買賣金額，避免和估算混用。

來源、完整性、免費 Key 待辦與交付紀錄預設折疊。報告有本機產生的 PNG 圖表，可下載，也可於 Telegram 設定開啟附圖；不將資料送往外部圖表服務。

新聞與公告摘要180天、事件整理及網站索引30天、報告與通知文字副本365天，均可管理。日線、財報、法人結構化數據及回測不因消息清理刪除；Telegram端已發訊息與既有備份另行保留。詳見 [資料保存](docs/storage-capacity.md)。

## 地端模型與環境設定

在專案根目錄的 **`.env`** 設定 `OLLAMA_BASE_URL`，值是你的 Ollama 服務完整 URL（協定、主機與連接埠）。實際區網 IP 僅存於本機 `.env`，不寫進程式或 Git；`.env.example` 只保留空白欄位。

- 設定此變數後，**所有 Ollama 配置**的模型清單查詢與推論都使用該端點；模型名稱、Thinking、Token 與配額仍逐一配置。
- 前端顯示實際生效端點及「由環境管理」提示，已有資料庫中的舊 IP 不會使推論連到舊主機。
- 留空時使用各模型原本的資料庫端點，因此也可改回逐一管理不同模型主機。
- 此覆寫僅影響 Ollama；Gemini、OpenAI、Claude 保持自己的端點與金鑰。
- Ollama 在其他機器時，要對區網提供服務並開放實際使用的埠。容器裡的 `127.0.0.1` 代表容器自己。

修改 `.env` 後，重新建立後端容器以載入環境；單純 `restart` 不會套用新環境：

```bash
podman compose up -d --force-recreate api worker-data worker-research worker-backtest worker-monitor scheduler
```

先在「模型與成本」讀取模型清單確認連通，再選擇可用模型。若端點無法連線，維持既有規則摘要／事件設定的備援政策，不會自行啟用雲端。

## 專案位置與 Git

主專案：`~/Desktop/Projects/stock-research`（Mac 內建硬碟），Git 分支 `main`，保留原始提交歷史；遠端為 [collin0825/StockTracker](https://github.com/collin0825/StockTracker)，使用既有 SSH 憑證推送。PostgreSQL 保存在同名 Podman named volume，和專案目錄無關，搬移程式不搬移或刪除資料庫。

一個服務一個資料夾，做法（`Dockerfile`）和設定放在一起；全部由最外層的 `compose.yaml` 啟動：

| 資料夾 | 內容 |
| --- | --- |
| `backend/` | API、背景工作與排程，以及它們的測試 |
| `frontend/` | 網頁；`nginx/` 是網頁伺服器設定 |
| `monitoring/` | `prometheus/` 收集數據與告警規則，`grafana/` 圖表 |
| `gateway/` | Apple Pay 記帳的對外入口（選用） |
| `browser-tests/` | 在真的瀏覽器裡操作整個網站的自動測試 |
| `scripts/` | 設定、測試、部署與搬家；`windows/` 是 Windows Server 安裝 |
| `docs/` | 文件；`licenses/` 是第三方授權全文 |

`.env`、所有 `.env.*`（僅 `.env.example` 例外）、金鑰、依賴目錄、建置產物、備份 SQL 與 macOS `._*` 檔案均不納入版本控制；Docker／Podman build context 同樣排除環境檔。Git 遠端狀態以以下指令核對：

```bash
git status
git remote -v
git log -1 --oneline
```

環境檔與 PostgreSQL 備份分開保管；不要把金鑰放在 `VITE_*`，這會打包到瀏覽器。不要把它們放在 ExFAT 外接磁碟，那裡無法限制誰能讀取。

## 即時股價與五檔

目前完成可接入的行情介面與五檔 UI，**尚未連接外部即時行情服務**。DEMO 商品的五檔標示為示範重播；真實商品未接通來源時顯示等待狀態。

證交所及 Yahoo 奇摩台股網頁確實可查即時資料，但公開網頁、資料授權與可供本應用使用的 API 是不同條件；此版提供官方查閱連結，不將網站內部介面宣稱為穩定的開放 API。正式來源需確認使用條件、時間戳、延遲及量的單位。[證交所資訊揭露](https://www.twse.com.tw/en/products/system/trading.html)、[Yahoo 報價說明](https://tw.help.yahoo.com/kb/stock-tw-web/%E5%A0%B1%E5%83%B9%E6%88%96%E8%B5%B0%E5%8B%A2%E5%9C%96%E5%A6%82%E4%BD%95%E6%9B%B4%E6%96%B0-sln9191.html)

之後可從券商、授權行情服務或已驗證可用的來源轉成統一格式。見 [行情接入契約](docs/market-feed.md)。

## 回測與模擬的範圍

- 此版僅回測台股普通股與合成示範普通股；日 K 模型不模擬逐筆排隊與盤中先後。
- 使用收盤資訊產生訊號，最早下一根日 K 的開盤近似模型成交；納入跳動單位、滑價、費用、稅及成交量參與上限。
- 期末未平倉部位以最後收盤價評價，不假造已成交出場。
- 真實資料尚未驗證公司事件完整性時，需明確勾選「未驗證研究預覽」。這不是已驗證的含息回測；完整公司事件及更精細撮合列為後續強化。
- 財報與新聞目前是研究證據，不用於此版的價格策略歷史訊號，避免錯用未知的公告時間。
- 模擬帳戶只處理真實普通股主檔，待下一完成交易日行情入庫後撮合；不把示範價格或歷史入庫當成今天的成交。
- 歷史重播、全市場股票範圍回溯、多股再平衡、公司事件自動完整對帳及實盤下單尚未實作。

## 測試

測試會啟動自己的臨時 PostgreSQL，跑完就移除，不使用也不影響執行中的系統：

```bash
sh scripts/test.sh                      # 全部：部署腳本＋後端
sh scripts/test.sh tests/test_auth.py   # 只跑指定的後端測試，可加 --cov=app 看覆蓋率
podman compose build web                # 前端建置檢查
sh scripts/test-proxy.sh                # nginx 轉給 API 的標頭（來源位址、Tailscale 身分）；先 podman compose --profile funnel build web webhook-gateway
sh scripts/test-ui.sh                   # 用瀏覽器走一次兩人共用帳本、離線記帳、每一頁的外觀、註冊與 Tailscale 登入；先 podman compose build api web
```

全部在容器裡執行，測的是目前的原始碼，不必先重建映像，電腦上也不用安裝 Python 或 Node。後端測試沒有對外網路，embedding 用假向量取代。瀏覽器測試另外啟動一份空的系統，不碰執行中的服務。

## 本機開發

先啟動 PostgreSQL，於 `backend` 建立虛擬環境並安裝鎖定相依：

```bash
podman compose up -d postgres
```

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/python -m app.bootstrap
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8008
```

前端於另一個終端機：

```bash
cd frontend
npm ci
npm run dev
```

背景工作分別執行 `python -m app.worker --queue data`、`research`、`backtest`、`monitor`、`ledger`、`backup`（需要容器裡的 `pg_dump` 與 `age`）；MCP 為 `python -m app.mcp_server`；排程程序為 `python -m app.scheduler`。本機開發和容器服務不要同時占用相同 API 埠。

## 備份

預設每天 04:00 自動備份整個資料庫，加密後存放在 `~/.wealth-os/backups/daily/`，保留 7 天與 4 週。「資料庫與保存」可以看狀態、立即備份，或改成每週、關閉。**`.env` 的 `BACKUP_ENCRYPTION_KEY` 與 `CREDENTIAL_ENCRYPTION_KEY` 要另外保管一份，少了它們備份打不開。** 還原步驟與演練方式見 [備份與還原](docs/backup.md)。

## 授權資訊

TradingView Lightweight Charts™，Copyright (с) 2025 TradingView, Inc. [https://www.tradingview.com/](https://www.tradingview.com/)。保留圖表內署名及頁尾連結；套件採 Apache 2.0，見 [第三方署名](docs/third-party-notices.md)。各資料來源的內容授權另外依來源處理。
