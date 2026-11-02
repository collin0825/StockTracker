# 台股研究室

個人使用的台股研究與策略驗證工作台。前端使用 **Vite + React.js + Tailwind CSS**，後端使用 **FastAPI**，主資料庫為 **PostgreSQL**，以 **Podman／Compose** 自架。

![研究總覽](docs/screenshots/overview.jpg)

## 已實作的第一版

- 黑色高對比研究介面、研究總覽、日／週／月／年 K、成交量與 MA20／60／120／240 均線、個股研究筆記、自選清單與條件選股。
- 普通股的均線交叉／區間突破回測：下一交易時點撮合、費用、滑價、成交量限制、資金曲線、逐筆交易與資料快照。
- 向前模擬帳戶、待成交委託、持倉與現金帳務。
- 八個 Agent 的啟停、執行、模型綁定、角色呼叫配額及每日付費上限。
- **資料來源／網站後台**：新增、編輯、複製、停用、替換 API URL、RSS、網站、JSON 欄位對應與 CSS 選擇器。
- **排程後台**：時間、IANA 時區、星期、台股交易日、來源清單、資料截止及交付截止時間；全域啟停與手動執行。
- 背景工作、資料品質、來源摘要報告、Telegram Outbox 與交付狀態；Telegram Token／Chat ID 設定、最近對話選擇、連線檢查與手動測試。
- **Ollama、Gemini、OpenAI Responses、Claude Messages** 四種原生 Adapter；價格、Token、次數、逾時、全域及角色預算控制。
- **股價與即時五檔接入介面**：正規化報價寫入、來源／延遲／重播標記、WebSocket 推送、欄位與時間順序檢核。

全新安裝時，LLM、付費呼叫、Telegram 發送及自動排程初始均關閉。此機目前已啟用兩輪日常排程與使用者保存的 Telegram；一般／雲端推論仍關閉，事件明確指定地端 Gemma。未提供雲端金鑰也可以研究、回測與產生規則報告。

## 啟動

需要可運作的 Podman machine／Podman Engine 及 Compose provider。首次在此專案目錄執行：

```bash
python3 scripts/configure.py
podman compose up -d --build
```

- 應用：[http://127.0.0.1:8088](http://127.0.0.1:8088)
- API 文件：[http://127.0.0.1:8008/docs](http://127.0.0.1:8008/docs)
- PostgreSQL：`127.0.0.1:55432`，資料庫及使用者 `twstock`，密碼於本機 `.env`。

`configure.py` 只在 `.env` 不存在時產生隨機資料庫密碼，不會覆蓋已有設定。所有服務預設僅對本機公開埠；遠端使用前設定 `APP_TOKEN`、登入通道及 TLS。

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

PostgreSQL 使用 named volume，停止服務會保留資料。共有八個長駐服務，另有一次性的 `migrate` 服務。

## 第一次使用

1. 在「資料來源與網站」點「同步免費來源」取得已啟用、免金鑰的真實資料。首頁優先顯示真實台股，DEMO 資料不納入正式觀察清單及報告。
2. 加入自選股後自動排入三年歷史；其餘上市櫃股票及 ETF 以全市場來源補抓十八個月。18:40 排程檢查新增自選與缺漏；首次補抓分批執行，遇額度會延後，總覽顯示進度。
3. 到「個股研究」選擇真實股票／ETF 並加入自選清單；首頁呈現加權指數及前四檔自選股，可在自選頁調整順序。
4. 到「資料來源與網站」設定需要的來源與後端 key reference，再同步 FinMind 歷史資料、財報、新聞或總經。
5. 編輯「排程管理」，確認整理時間、來源與盤前截止時間，再開啟自動排程。
6. 到「Telegram 通知」保存 Bot Token、選擇 Chat ID、檢查連線；啟用發送後再測試。操作步驟見 [Telegram 接入](docs/telegram.md)。

## 免費來源接入狀態

| 來源 | 費用／金鑰 | 目前狀態 |
| --- | --- | --- |
| TWSE／TPEx 日線、營收、一般業財報、公告、交易日曆 | 免費、免金鑰 | 已同步真實資料 |
| TWSE／TPEx 月歷史及全市場每日歷史 | 免費、免金鑰 | 自選三年、其餘十八個月，背景分批補抓中 |
| 加權指數、成交統計、上市櫃產業分類 | 免費、免金鑰 | 已同步真實資料；指數目前來源為近期日線 |
| Fed、中央社 RSS | 免費、免金鑰 | 已取得真實政策／新聞標題、摘要及來源連結 |
| FinMind | 免費層、需個人 Token | Adapter 已完成；請在來源編輯視窗加入 Token |
| Alpha Vantage | 免費層、需個人 API Key | Adapter 已完成，限制 compact 日線及保守額度；尚無美股實價入庫 |
| FRED API | 免費、需個人 API Key | Adapter 已完成；尚無相應總經序列入庫 |
| GDELT、SEC、網站連結索引 | 免費／依來源使用條件 | 可管理，初始停用；SEC 需聯絡用 User-Agent |

完整端點、免費額度及候選 LLM 見 [產品規劃](docs/product-plan.md)。網站的 JavaScript 擷取與 Yahoo 內部介面尚未自動啟用。

個股研究支援上市四碼 ETF 歷史補抓，0050 已實際補入 341 根日線。資料永久保留，補抓範圍不是保存期限；容量可在「資料庫與保存」頁量測。完整估算見 [資料保存與容量規劃](docs/storage-capacity.md)。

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

此機已選地端 `gemma4:26b`，A3 可整理事件，指定排程也可讓 A6 產生草稿。價格、均線、回測、帳務與風控維持由程式計算。Gemini Key 已由使用者保存、模型仍待使用者啟用；沒有自動執行雲端推論或手動研究整理。

Gemini 建立金鑰、免費方案與本機評估見 [模型接入與分工](docs/model-routing.md)。原生契約、限額及降級見 [LLM 介面](docs/llm-adapters.md)。

## 每日事件與排程

管理分三層：「資料來源與網站」管理 API／爬蟲與 Key；「Agent 與事件」定義來源清單、工作角色、模型路由及交付間隔；「排程管理」只選事件與觸發時間。可新增自訂事件，不限於八個 Agent。來源清空表示不抓新資料，改整理已入庫內容。

| 排程 | 觸發時間（台北） | 目標交付 |
| --- | --- | --- |
| 每日盤前整理 | 05:05 | 05:30 |
| 每日盤後整理 | 17:50 | 18:30 |

台股交易日執行，舊日期排程已停用歸檔。美股一般收盤對應台灣夏令隔日04:00／冬令05:00；目前05:05開始整理，免費來源若尚未更新仍顯示實際交易日與缺漏，不能保證所有資料五分鐘內公布。

A3、A6 可各別選：只雲端、只地端、地端失敗後指定雲端備援。雲端仍須模型及全域推論啟用，付費政策與預算有效；不自行切換模型。本機目前只用 Gemma，Gemini 保留使用者的 Key，但尚未啟用雲端推論。

地端已啟用 Thinking，Output Token 設為不限制（Ollama `num_predict=-1`），上下文16,384、逾時360秒，仍保存實際用量與次數配額。模型設定頁可修改。思考內容不寄送，只輸出通過格式與引用檢查的結論；量化數值、排名及圖表由程式產生。

手動整理預設不寄送；報告頁可明確發送。若透過事件 API 使用 `?deliver=true`，會在完成後交付，這需使用者明確要求。排程交付由獨立 Monitor Worker 處理，避免模型阻塞寄送；模型失敗保留規則報告，未知交付不盲目重送。

本機需持續開機，Podman、網路與模型服務需運作。歷史覆蓋檢查18:40、消息清理03:20屬資料維護，不佔用額外Agent事件；清理時間可在資料庫頁調整。

## 產業分析與保存

報告分「整體市場與產業」及「我的自選股」。全市場普通股包含等權漲跌、漲跌廣度、成交額及比重、三大法人籌碼、產業消息；沒有自選也能分析。成交額是交易熱度，法人股數乘同日收盤價才是估算方向，不能宣稱為實際資金淨流入。大盤另列官方法人買賣金額，避免和估算混用。

來源、完整性、免費 Key 待辦與交付紀錄預設折疊。報告有本機產生的 PNG 圖表，可下載，也可於 Telegram 設定開啟附圖；不將資料送往外部圖表服務。

新聞與公告摘要180天、事件整理及網站索引30天、報告與通知文字副本365天，均可管理。日線、財報、法人結構化數據及回測不因消息清理刪除；Telegram端已發訊息與既有備份另行保留。詳見 [資料保存](docs/storage-capacity.md)。

## 主專案與 Git

主程式位於 `/Users/collin/Desktop/Projects/stock-research`，使用本機 Git `main` 分支。原 Codex outputs 路徑保留符號連結，避免既有連結與本機環境失效。沒有新增遠端或自動推送。

`.env`、金鑰、node_modules、.venv、建置與快取不納入版本控制。PostgreSQL 使用同一個 Podman named volume，搬移程式目錄不搬移或重建資料庫。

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

測試使用獨立的 `twstock_test` PostgreSQL 資料庫，重建資料前會檢查名稱，與應用資料分離：

```bash
podman compose exec -T api python -m app.testing
```

本機開發亦可在 `backend` 的虛擬環境執行 `python -m app.testing`。前端執行 `npm run build`。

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

背景工作分別執行 `python -m app.worker --queue data`、`research`、`backtest`、`monitor`；排程程序為 `python -m app.scheduler`。本機開發和容器服務不要同時占用相同 API 埠。

## 備份

```bash
podman compose exec -T postgres pg_dump -U twstock -d twstock > twstock-backup.sql
```

密鑰另外保管，尤其 `.env` 中的 `CREDENTIAL_ENCRYPTION_KEY`；遺失主金鑰將無法解密已保存的來源及 Telegram 憑證。來源與模型設定隨 PostgreSQL 備份保存；來源資料、回測、工作與成本紀錄也都在 PostgreSQL。

## 授權資訊

TradingView Lightweight Charts™，Copyright (с) 2025 TradingView, Inc. [https://www.tradingview.com/](https://www.tradingview.com/)。保留圖表內署名及頁尾連結；套件採 Apache 2.0，見 [第三方署名](docs/third-party-notices.md)。各資料來源的內容授權另外依來源處理。
