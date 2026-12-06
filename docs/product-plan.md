# 台股研究、回測與監控應用完整規劃

版本：v1.5（事件與排程分離、整體產業、Thinking與有限保存）　｜　規劃與來源核對日期：2026-11-01　｜　使用時區：Asia/Taipei

本文件保留完整規劃，第19節起為2026-11-02實作現況。2026-12-06主專案改移至外接磁碟 `personal_training/AI/stock-research` 並保留Git歷史，最新啟動與來源清單見README。日常交付為05:30與18:30；事件管理定義來源／Agent／模型，排程只管理觸發時間。前述早期時程與額度已由最新現況取代。

本次增補：第 5.5 節列出具名 LLM 與角色配置；第 6.4–6.9 節列出免費 API、實際端點、網站與爬蟲方式，以及免費版的能力邊界。供應商額度及模型可用性可能改變，上線前再核對帳戶實際權限。

## 1. 已確定的方向

| 項目 | 決定 |
| --- | --- |
| 使用對象 | 個人研究工具，先做單一使用者 |
| 投資方式 | 波段交易、中長期投資，以日線策略為核心 |
| 台股範圍 | 優先上市櫃普通股；ETF 可看盤，回測需使用對應商品規則 |
| 前端 | Vite + React.js + Tailwind CSS，使用 JavaScript／JSX |
| 後端 | Python + FastAPI，透過 API 提供所有核心能力 |
| 資料庫 | PostgreSQL，作為唯一主要資料庫 |
| 部署 | Podman 優先，同一套映像與 Compose 設定需驗證 Docker 相容性 |
| 每日研究 | 晚間整理台股，隔日清晨補齊美股及全球事件 |
| 盤前通知 | 台股交易日05:30；盤後18:30。事件與觸發時間可前端管理 |
| 即時盯盤 | 獨立模組，先監控自選股及模擬持倉，以程式規則觸發提醒 |
| Agent 管理 | 8 個工作角色可獨立啟停、設定範圍、模型、配額及預算 |
| LLM 原則 | 預設只有 2 個角色需要 LLM，其餘以資料 API 與確定性程式執行 |
| 第一版費用原則 | 免費資料 API、官方 RSS／開放資料與地端模型優先；付費 API 呼叫預設禁止 |
| 交易功能 | 第一版涵蓋回測與模擬帳戶；實盤自動下單列為未來獨立功能 |

產品核心流程：

> 整理資料 → 選股與研究 → 定義策略 → 回測驗證 → 模擬追蹤 → 盤前報告與盤中提醒 → 復盤。

## 2. 回測的定義，以及它能回答什麼

### 2.1 白話定義

**回測（Backtesting）是把一套事先寫清楚的投資規則，放回歷史市場中，依時間順序模擬交易，檢查它在當時可取得的資訊、交易限制及成本下會有什麼結果。**

例如先定義一個測試用策略：

1. 每天收盤後計算 20 日與 60 日均線。
2. 20 日均線由下往上穿過 60 日均線時產生進場訊號。
3. 最早在下一個可交易時點，依事先約定的成交模型嘗試買進。
4. 出場條件、持倉比例、交易費用也預先固定。
5. 用歷史資料逐日執行，產生交易明細及資金曲線。

這只是說明回測流程的例子，不代表這組參數已驗證有效。觸發訊號不等於一定成交；下一日開盤價也不能直接視為保證成交價。

回測可以回答「這套規則在這段歷史及假設下表現如何」，不能證明未來一定獲利。

### 2.2 四種容易混淆的功能

| 功能 | 資料與時間 | 主要目的 |
| --- | --- | --- |
| 歷史回測 | 用過去資料，自動跑完整套規則 | 驗證策略及交易假設 |
| 歷史重播 | 隱藏未來，逐日或逐根 K 線播放 | 練習判斷、檢查訊號形成過程 |
| 向前模擬交易 | 從今天開始，以新到的行情維護虛擬帳戶 | 檢查策略在未知行情中的執行表現 |
| 壓力測試 | 改變滑價、成交率、跳空等假設 | 檢查策略對不利情境的敏感度 |

本應用四者都納入架構，開發順序先回測與向前模擬，再擴充重播和壓力測試。

### 2.3 回測必須遵守的原則

- **只能使用當時已知的資訊。** 財報按實際公開時間生效，不能用季度結束日代替公告日。
- **訊號時間與成交時間分開。** 使用完整收盤資料形成的訊號，預設從下一交易時點執行。
- **保留當時的股票範圍。** 納入下市、停牌及歷史成分，避免只測今天仍存在的股票。
- **處理公司事件。** 訊號分析可使用定義清楚的還原資料；撮合使用當時可交易價格，持倉及現金另處理配息、分割、減資等事件，避免重複計入股利。
- **納入成本及限制。** 手續費、交易稅、滑價、流動性、交易單位、跳動單位、漲跌停與商品例外須依日期及商品版本化。
- **不假裝知道日內路徑。** 日 K 同時碰到停損與停利時，採明示的保守處理；需要更準確時改用更細資料。限價觸價不代表排隊一定成交。
- **分開開發與驗證資料。** 先固定規則再檢查保留期間，並做滾動驗證、參數敏感度和成本壓力測試。
- **完整揭露嘗試過的策略。** 保留失敗版本與參數搜尋紀錄，避免只留下最好看的結果。

輸出至少包含：年化與累積報酬、最大回撤及期間、波動、風險調整績效、交易次數、勝率、平均盈虧、周轉率、曝險、成本、逐筆交易，以及同期間基準。基準需與策略採相同報酬口徑，配息和現金處理要一致。

### 2.4 LLM 分析與回測的界線

數值指標、下單規則、績效與風控由程式計算。LLM 負責整理事件、解釋證據及提出待驗證假設。

不直接要求今天的 LLM「假裝回到幾年前選股」，再把結果當成無偏的歷史驗證：模型可能已知道後來發生的事情。第一版先回測可明確定義的量化規則，LLM 建議從上線起保存並向前追蹤。

## 3. 前後端與部署架構

### 3.1 技術選擇

| 層級 | 技術 | 責任 |
| --- | --- | --- |
| 前端開發 | Vite + React.js | 單頁研究工作區、Agent 管理及監控介面 |
| 樣式 | Tailwind CSS | 響應式版面、深淺色模式與元件樣式 |
| 金融圖表 | Lightweight Charts | K 線、成交量、指標與交易點顯示；指標與策略由後端計算 |
| API | FastAPI + Pydantic | 請求驗證、查詢、非同步任務建立與結果輸出 |
| 資料存取 | SQLAlchemy + Alembic | PostgreSQL 存取、交易與資料庫版本遷移 |
| 計算 | Python 數值計算及共用策略引擎 | 指標、選股、回測、模擬及風控 |
| 任務 | PostgreSQL 任務表 + Scheduler + Worker | 排程、依賴、租約、重試、截止時間與工作隔離 |
| 前端更新 | REST + SSE；行情需要雙向訂閱時使用 WebSocket | 查詢、任務進度及盤中事件推送 |
| 通知 | Telegram Bot API | 盤前摘要、事件提醒與異常通知 |
| 部署 | OCI 映像 + Compose | Podman 與 Docker 共用部署來源 |

Vite 正式環境使用建置後的靜態檔，由 Web 容器提供並反向代理 `/api`；開發環境才使用 Vite dev server。Tailwind 採官方 Vite 整合方式，版本與相依套件以鎖檔固定。[Vite 文件](https://vite.dev/guide/)、[Tailwind Vite 整合](https://tailwindcss.com/docs/installation/using-vite)、[FastAPI 文件](https://fastapi.tiangolo.com/)

圖表函式庫不等於完整看盤產品，資料、指標、畫線及策略互動需另行整合，並保留要求的署名。[Lightweight Charts 文件](https://tradingview.github.io/lightweight-charts/)、[授權與署名要求](https://github.com/tradingview/lightweight-charts/blob/master/README.md)

### 3.2 系統關係

```mermaid
flowchart TD
    UI["Vite + React.js + Tailwind"] --> API["FastAPI"]
    API --> PG[("PostgreSQL")]
    SCH["Scheduler／工作編排"] --> PG
    DATA["資料 Worker：A1 A2 A4"] <--> PG
    RES["研究 Worker：A3 A6 A7"] <--> PG
    BT["回測 Worker：A5"] <--> PG
    MON["監控 Worker：A8"] <--> PG
    SOURCES["台股／美股／總經／新聞 API"] --> DATA
    SOURCES --> RES
    FEED["授權行情串流"] --> MON
    RES --> GW["LLM Gateway：模型路由與預算"]
    GW --> MODEL["自選 LLM API 或本機模型"]
    GW --> PG
    RES --> TG["Telegram"]
    MON --> API
```

LLM Gateway 是後端共用模組，第一階段無須再部署一個獨立服務。Agent 是可管理的工作角色，不代表每個角色都要有自己的 LLM 或容器。

### 3.3 容器服務

完整部署預計 8 個長駐服務；Agent 與容器分別管理：

| Compose service | 內容 |
| --- | --- |
| `web` | 前端靜態檔、反向代理 |
| `api` | FastAPI、認證、REST／SSE／WebSocket |
| `postgres` | 主資料庫及任務、成本、審計紀錄 |
| `scheduler` | 根據台美交易日曆建立任務與檢查截止時間 |
| `worker-data` | 資料擷取、清洗、品質檢查 |
| `worker-research` | 全球事件、LLM 研判、報告與通知 Outbox |
| `worker-backtest` | 重型回測與策略運算，限制 CPU、記憶體及同時工作數 |
| `worker-monitor` | 行情訂閱、盤中規則與事件產生 |

未啟用即時行情時可以停止 `worker-monitor`。數個 Python 服務共用同一個後端映像，透過不同啟動命令分工。長時間回測與盤前報告使用不同 Worker，避免互相阻塞。

## 4. 需要管理的 8 個 Agent

建議管理 **8 個工作角色**，另有不使用 LLM 的 Scheduler 負責編排。第一階段採固定依賴流程，Agent 不自行無限分派新 Agent。

| ID／角色 | 工作內容 | 預設使用 LLM | 執行方式 |
| --- | --- | --- | --- |
| A1 台股資料收集 | 行情、營收、財報、法人、公司事件、交易日曆 | 否 | 官方或供應商 API 增量擷取 |
| A2 美股與總經數據 | 美股及 ETF 日線、利率、匯率、原物料與發布日曆 | 否 | 結構化資料 API |
| A3 全球事件整理 | 官方公告、新聞去重、實體辨識、台灣產業關聯、證據摘要 | 是，經濟型模型 | 先程式篩選，再批次送入 LLM |
| A4 資料品質 | 缺漏、延遲、異常價量、版本衝突、公告時間及來源檢查 | 否 | 確定性檢核，產出品質狀態 |
| A5 量化研究與風控 | 指標、選股、回測、模擬持倉、組合曝險及績效 | 否 | 共用計算與策略引擎 |
| A6 綜合研判 | 結合 A3、A5 及持倉，產生證據、反證、情境與觀察建議 | 是，平衡型模型 | 只讀取整理過的證據包；昂貴模型預設停用 |
| A7 報告與通知 | 盤前報告、Telegram 排版、發送、重試及交付紀錄 | 否 | 模板化呈現，直接使用已驗證的 A6 結果 |
| A8 盤中監控 | 訂閱行情、檢查自選股及持倉規則、去重與冷卻 | 否 | 規則觸發；需要解釋時才請 A6 處理 |

**預設需要 LLM 的是 A3、A6，共 2 個。** 即時盯盤與報告發送不另外增加固定的 LLM 呼叫。

資料品質不足時，A4 可以阻止相關策略產生新訊號；A7 仍須發出資料不足的狀態報告。關閉某個 Agent 時，介面應顯示會受影響的下游功能，不能默默沿用舊結果。

### 4.1 Agent 管理畫面

每個角色都能查看或設定：

- 開關、監控標的、資料來源、排程、交易日與執行時段。
- 最近成功時間、下次執行、目前狀態、錯誤與依賴狀態。
- 手動執行、取消待執行任務、停用新任務、失敗重跑。
- LLM 啟用狀態、Provider、模型、備援、輸入／輸出上限、逾時、重試及費用。
- 每次執行的輸入快照、結果、來源、策略／Prompt／設定版本及成本。

執行中的任務綁定啟動時的設定快照；修改設定預設影響下一次任務。停用與緊急停止須阻止尚未發出的外部呼叫。

## 5. LLM API 切換與成本控制

### 5.1 三層設定

1. **Provider：** API 類型、Base URL、金鑰參照、連線測試與速率限制。
2. **Model：** 模型識別碼、支援能力、Context 上限、輸出上限與價格表。
3. **Agent binding：** 為 A3、A6 等角色綁定主模型、允許的備援及自己的預算。

價格表由管理者依供應商資料維護並保存生效日期。不同廠商由 Adapter 統一成內部介面，不能假設所有 API、工具呼叫、結構化輸出及計費方式完全相同。第一版優先使用文字及結構化 JSON 輸出，不要求模型擁有任意工具權限。

可切換雲端 API、自訂端點或本機模型。本機模型同樣紀錄執行時間與資源消耗，API 費用為零不代表沒有運算成本。

### 5.2 配額與執行規則

| 層級 | 控制內容 |
| --- | --- |
| 全系統 | 每日及每月預算、總同時呼叫數、LLM 緊急停止 |
| Provider | 請求速率、Token 速率、金鑰狀態、價格表及熔斷 |
| Agent | 日／月預算、呼叫次數、Token、可用模型與備援清單 |
| 單次任務 | 最大預估成本、最大輸入／輸出、截止時間、重試次數 |
| 盤中事件 | 額外呼叫配額、事件合併間隔與模型升級條件 |

成本控制流程：預估輸入與最大輸出 → 在 PostgreSQL 交易中預留費用 → 呼叫 API → 根據實際 usage 結算或保留未知費用待核對。並行任務共用同一個預算帳本，避免分別通過檢查後一起超額。

重試、備援與格式修復都算新的呼叫，必須重新檢查剩餘預算。逾時但可能已計費的請求不能立刻釋放全部預留。超額時停止新增 LLM 呼叫，改用規則與模板；不自動換成更昂貴的模型。供應商若提供金鑰限額或預付額度，也一併設定。

### 5.3 建議的節流方式

- A3 預設每天晚間、盤前各做一批，合併相同事件及重複報導。
- A6 預設每天晚間、盤前各做一次綜合研判，早晨優先處理新增資訊。
- 每個角色每個時段預設最多 1 次主呼叫，必要時最多 1 次重試，重試也計入費用。
- 不對全市場每一檔股票各做一次 LLM 分析；先用程式篩選，再分析候選股及持倉。
- 盤中額外 LLM 解釋預設關閉；開啟後可先限制每天最多 2 次，且不延遲原始規則提醒。
- 快取鍵包含來源版本、資料截止時間、模型與 Prompt 版本，防止把舊摘要當新結果。

正常情況每日約 4 次批次 LLM 呼叫，不含重試、手動研究及自行開啟的盤中額外解釋。

### 5.4 費用估算與範例設定

費用分成資料訂閱、LLM、主機與備份四項，分開記帳。LLM 基本估算方式：

```text
LLM 成本 = 非快取輸入 Token × 對應單價
         + 快取輸入 Token × 對應單價
         + 輸出 Token × 對應單價
         + 供應商另計的費用
```

單價依供應商計費單位換算；推理 Token 等項目按該模型規則處理，避免重複計費。價格表、實際用量、估算誤差及新台幣換算匯率均保存快照。

以下純為未來開放付費模式時的算術示例，**不是第一版預算，也不是任何模型的現行價格**：每日輸入 32,000、輸出 8,000 Token，假設每百萬輸入 USD 1、輸出 USD 5，約為 USD 0.072／日、30 日 USD 2.16；重試、額外研究與資料費另計。

```yaml
# 示意設定；模型是候選配置，須通過可用性檢查才啟用呼叫。
llm_budget:
  currency: USD
  timezone: Asia/Taipei
  mode: free_first
  allow_paid_calls: false
  allow_free_cloud: false  # 有需要時另開啟，先僅傳公開資料。
  daily_limit: 0.00
  monthly_limit: 0.00
  on_limit: template_only
  # 上面限制付費 API；地端與核准的免費路由仍另設次數、Token 及運算配額。

agents:
  A3:
    enabled: true
    llm_enabled: true
    provider: ollama_verified
    model: qwen3:8b
    max_input_tokens: 8000
    max_output_tokens: 2000
    max_retries: 1
    timeout_seconds: 60
  A6:
    enabled: true
    llm_enabled: true
    provider: ollama_verified
    model: qwen3:14b
    allow_model_upgrade: false
    fallback_policy: approved_free_route_or_template
  A8:
    enabled: true
    llm_enabled: false
    intraday_explanation_calls_per_day: 0
```

上面是規劃中的起始設定，並未實際配置端點或預算。免費額度耗盡、模型不存在或地端服務離線時，改用其他已核准的免費路由或模板，不自動升級付費。主機、電力、網路及儲存成本另外追蹤。

### 5.5 目前實際模型與路由

本機Ollama `gemma4:26b` 已由使用者選定；A3與A6的事件路由只用地端，Thinking開啟，原生 `num_predict=-1` 不限制Output Token，上下文16,384、逾時360秒。價格、排名、指標、回測與資金圖表由程式計算，模型產生精簡質性結論。

三種模式為只雲端、只地端、先地端再指定雲端備援，可在事件中對A3／A6分別管理。Gemini `gemini-3.8-flash` Key已由使用者保存，但配置未啟用、一般／雲端推論關閉；沒有真實雲端推論。付費呼叫仍禁止。

截至核對日Gemini 3.8 Flash Standard有免費層，實際專案資格及額度依Google帳戶；應用免費核取方塊不改變供應商計費。[官方價格](https://ai.google.dev/gemini-api/docs/pricing)

同端點可建立多個模型配置，共用加密Key參照，角色與事件分別綁定。地端不限制輸出只適用免費Ollama；雲端維持Token與費用上限。Ollama參數定義見[官方文件](https://docs.ollama.com/modelfile)。

11/2實際完成Thinking報告約110.6秒，輸出4,557 Token（含思考）；格式與引用檢查通過。此為單次連通與結構結果，不代表逐句內容已核實或未來效能保證。模型輸出不替代數值表格。

## 6. 台股、美股與世界動向的資料來源

### 6.1 台灣市場

| 類型 | 優先來源 | 用途 |
| --- | --- | --- |
| 上市市場 | [證交所 OpenAPI](https://openapi.twse.com.tw/) | 行情、估值、交易日與市場資訊 |
| 上櫃市場 | [櫃買中心 OpenAPI](https://www.tpex.org.tw/openapi/) | 上櫃行情、估值、交易狀態等 |
| 公司資訊 | [公開資訊觀測站](https://mops.twse.com.tw/mops/)及公司投資人關係公告 | 財報、營收、重大訊息與公司事件 |
| 整合歷史資料 | [FinMind](https://finmind.github.io/quickstart/) | 降低多來源歷史資料整合成本 |
| 即時行情 | 合法授權的券商或行情服務；Shioaji 為候選 | 自選股與持倉監控 |

每個資料集都要建立來源清單，記錄授權、歷史範圍、更新頻率、時區、延遲、呼叫上限、缺值與備援策略。官方 OpenAPI 有端點不代表已提供完整回測期間；先做歷史覆蓋盤點，再設定可回測範圍。

FinMind 不同方案有資料與用量差異；商業整合、即時及分點用途也有額外限制，後續若改為多人產品需重新檢查，不能因為 API 能取得就視為可以任意展示或轉送。[方案與資料範圍](https://finmind.github.io/Pricing/)、[使用說明](https://finmind.github.io/CommercialUse/)

Shioaji 即時盯盤應採行情訂閱，避免把歷史查詢或快照反覆輪詢當成即時行情來源；帳戶資格、連線、流量及訂閱上限納入 Connector 管理。[官方使用限制](https://sinotrade.github.io/tutor/limit/)

### 6.2 美股與跨市場指標

| 研究主題 | 建議納入的觀測對象 | 使用方式 |
| --- | --- | --- |
| 美國整體與科技市場 | S&P 500、Nasdaq 相關指數；或 SPY、QQQ 等 ETF | 描述隔夜市場環境 |
| 半導體 | SOX 指數；或 SOXX、SMH 等 ETF | 研究台灣半導體相關曝險 |
| 公司與供應鏈 | TSM ADR、NVDA、AMD 等與持倉相關公司 | 財報、財測及公司事件觀察 |
| 風險條件 | 美國公債殖利率、美元相關指標、USD/TWD | 融資環境與匯率情境 |
| 原物料與運輸 | 原油、金屬、運價等可取得資料 | 按持倉產業逐步加入 |

美股第一版採 Alpha Vantage 免費原始日線的小型觀測清單，並以 FRED 補充總經環境；免費歷史、還原資料及可用標的的範圍依第 6.4–6.8 節處理。各標的仍需驗證日線發布時間及帳號實際可用性。[Alpha Vantage 文件](https://www.alphavantage.co/documentation/)

ETF 是代理觀測對象，不等於指數本身；若使用 SPY、QQQ、SOXX 或 SMH，報告就顯示該 ETF 名稱，不冒稱指數資料。TSM ADR 與台股也須分開交易時段、幣別及商品單位，不能直接用價格差當成套利訊號。

### 6.3 全球總經與事件

| 類別 | 建議來源 | 處理內容 |
| --- | --- | --- |
| 美國貨幣政策 | [Federal Reserve](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm) | FOMC 決議、聲明、會議紀錄及事件日曆 |
| 就業與物價 | [BLS](https://www.bls.gov/schedule/) | 就業、CPI 等發布日程及原始數據 |
| GDP 與消費 | [BEA](https://www.bea.gov/news/schedule) | GDP、PCE 及相關發布 |
| 總經時間序列 | [FRED／ALFRED](https://fred.stlouisfed.org/docs/api/fred/) | 利率、景氣、匯率等序列與修訂版本 |
| 公司事件 | 公司 IR、正式申報及交易所公告 | 財測、資本支出、併購、停產等 |
| 政策與地緣事件 | 官方政府公告及具授權的新聞 API／RSS | 關稅、出口限制、制裁、衝突及供應中斷 |

新聞以授權取得的標題、摘要、時間及原文連結為主；未確認授權前不建立全文鏡像。優先追蹤持倉、自選股及相關產業，逐步擴大範圍。

總經回測需處理修訂：FRED／ALFRED 提供歷史版本查詢能力，但仍需核對實際發布時間與當時可取得時點，不能把今天修正後的數值放進過去盤前訊號。[歷史版本與即時期間說明](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html)

### 6.4 第一版實際採用的免費 API／Feed 清單

「免費」在這裡指第一版不支付資料或模型 API 訂閱／呼叫費，不代表沒有主機費、沒有額度限制或可任意再散布。費用、帳號需求及權限分開記錄。

| 服務 | 第一版用途 | 是否免費／需要帳號 | 主要限制與採用決定 |
| --- | --- | --- | --- |
| TWSE OpenAPI | 上市行情、估值、營收、重大訊息、財報摘要、交易日曆 | 公開介面，無 API key；第一版採免費開放資料 | 最新資料與歷史範圍逐項檢查；按開放授權及各資料規則標示來源 |
| TPEx OpenAPI | 上櫃行情、法人、營收、重大訊息、財報摘要 | 公開介面，無 API key；第一版採免費開放資料 | 以目前 Swagger 的 Base URL 為準，不直接照抄舊版網址 |
| FinMind Free | 自選股歷史日線、財務報表及公司事件補齊 | 有免費層；建議註冊並取得 Token | 查核時為 300 次／小時，註冊會員 600 次／小時；只使用 Free 可用資料集 |
| Alpha Vantage Free | 小型美股／ETF 觀測清單的收盤日線 | 有免費層，需 API key | 一般免費額度 25 次／日；使用原始日線 `compact`，不預設取得付費完整歷史或還原日線 |
| FRED／ALFRED | 利率、匯率、景氣、原油等總經序列與歷史版本 | 免費帳號及 API key | 不是即時行情；個別序列可能有第三方權利及更新延遲 |
| SEC EDGAR Data API | TSM、NVDA、AMD 等公司的申報紀錄與 XBRL 資料 | 公開 API，不需 key | 設定可識別的 User-Agent，遵守公平存取；不提供股票報價 |
| GDELT DOC API | 世界新聞發現、關鍵字、標題、來源與連結 | 公開免費服務，第一版不需 key | 可能限流；不把搜尋結果當完整新聞史，也不視為原文轉載授權 |
| 中央社 RSS | 產經證券、科技、國際及兩岸新聞 | 個人非商業用途可依規範使用，無 key | 使用 RSS 提供的內容與連結，保留來源，不抓取或轉載新聞全文 |
| Federal Reserve RSS | 貨幣政策、聲明、官方公告 | 公開 RSS，無 key | 事件公告與數據值分開處理；發布時間按來源時區轉換 |
| BLS／BEA 官方發布日曆 | CPI、就業、GDP、PCE 等事件時間 | 公開網頁可讀，第一版不需 key | 初期解析日曆；數值先由 FRED 取得，避免重複串接同一數據 |
| Telegram Bot API | 個人盤前報告及條件提醒 | 一般 Bot 發送可免費使用，需 Bot token 及 chat ID | 遵守訊息長度與速率，第一版不啟用付費廣播 |
| Ollama 本機 API | A3、A6 地端模型推論 | 地端呼叫沒有雲端每次推論費 | 需要已可用的模型、主機及運算資源，當前兩埠仍待連線驗證 |
| Gemini API 免費層 | 選用的公開資料分析備援 | 免費層有額度，需 API key | 預設關閉，啟用時確認專案仍在免費層；無額度就降級 |
| 券商即時 API，例如 Shioaji | 後續個人盤中監控 | **有條件，不能列為無帳號即可使用的免費來源** | 需符合券商帳戶與 API 資格、訂閱及流量條件；未取得前不啟用即時功能 |

台灣介面與授權入口：[TWSE OpenAPI](https://openapi.twse.com.tw/)、[TWSE 使用條款](https://www.twse.com.tw/zh/terms/use.html)、[政府資料開放授權](https://data.gov.tw/license)、[TPEx OpenAPI](https://www.tpex.org.tw/openapi/)。本次亦讀取兩者的 Swagger 核對下節路徑；未將可存取視為任意再散布的授權。

免費額度依據：[FinMind 方案](https://finmind.github.io/Pricing/)、[Alpha Vantage 額度](https://www.alphavantage.co/support/)、[日線功能與付費邊界](https://www.alphavantage.co/documentation/)。FRED 可用免費帳號申請 API 存取；資料使用仍遵守個別序列標示。[FRED 帳號說明](https://fred.stlouisfed.org/help/account/fred-account-features/register)、[API 條款](https://fred.stlouisfed.org/docs/api/terms_of_use.html)

新聞與官方資料依據：[SEC Data API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)、[GDELT 專案](https://gdeltproject.org/)、[DOC API 文件](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)、[中央社 RSS 規範](https://www.cna.com.tw/about/rss.aspx)、[Fed RSS](https://www.federalreserve.gov/feeds/feeds.htm)。Telegram 的付費廣播是額外選項，與本工具一般個人推送分開。[Telegram API](https://core.telegram.org/bots/api)

### 6.5 明確端點與資料集

#### 台灣官方資料

TWSE 的基底位址為 `https://openapi.twse.com.tw/v1`，下列使用 `GET`：

| 路徑 | 用途 |
| --- | --- |
| `/exchangeReport/STOCK_DAY_ALL` | 上市個股日成交資訊，作為每日全市場行情的主要來源 |
| `/exchangeReport/BWIBBU_ALL` | 上市個股本益比、殖利率與股價淨值比 |
| `/opendata/t187ap04_L` | 上市公司每日重大訊息 |
| `/opendata/t187ap05_L` | 上市公司每月營業收入彙總 |
| `/opendata/t187ap06_L_ci` | 上市一般業綜合損益表 |
| `/opendata/t187ap07_L_ci` | 上市一般業資產負債表 |
| `/exchangeReport/TWT48U_ALL` | 上市除權除息預告，仍需搭配實際事件結果入帳 |
| `/holidaySchedule/holidaySchedule` | 集中市場開休市日期 |

TPEx 查核時 Swagger 的基底位址為 `https://www.tpex.org.tw/openapi/v1`，下列使用 `GET`：

| 路徑 | 用途 |
| --- | --- |
| `/tpex_mainboard_daily_close_quotes` | 上櫃股票行情，核對欄位後用於日 OHLCV |
| `/tpex_mainboard_quotes` | 上櫃收盤行情對帳，不必重複每日抓相同內容 |
| `/tpex_3insti_daily_trading` | 上櫃三大法人買賣明細 |
| `/tpex_mainboard_peratio_analysis` | 上櫃估值資訊 |
| `/mopsfin_t187ap04_O` | 上櫃每日重大訊息 |
| `/mopsfin_t187ap05_O` | 上櫃月營收 |
| `/mopsfin_t187ap06_O_ci` | 上櫃一般業綜合損益表 |
| `/mopsfin_t187ap07_O_ci` | 上櫃一般業資產負債表 |
| `/tpex_exright_daily` | 上櫃除權除息結果 |

端點依據：[TWSE Swagger](https://openapi.twse.com.tw/v1/swagger.json)、[TPEx Swagger](https://www.tpex.org.tw/openapi/swagger.json)。金融、金控、保險等業別使用對應表格，不能把一般業欄位套到所有公司。未確認最新回應的時點與單位之前，先以欄位契約測試驗收。

這批最新資料端點不保證能帶任意歷史日期。每天保存版本，歷史補齊走明確支援歷史的介面；第一版上市法人歷史可先使用 FinMind 免費個股資料，不憑空假定 OpenAPI 一定有相同的全市場端點。

FinMind 使用 `GET https://api.finmindtrade.com/api/v4/data`，帶入 `dataset`、`data_id`、`start_date`、`end_date` 及需要的 Token。初期資料集如下：

- `TaiwanStockPrice`：原始日 OHLCV；週 K／月 K 自行聚合，並標示尚未完成的週／月。
- `TaiwanStockMonthRevenue`：個股月營收。
- `TaiwanStockFinancialStatements`、`TaiwanStockBalanceSheet`、`TaiwanStockCashFlowsStatement`：三大財務報表。
- `TaiwanStockDividendResult`、`TaiwanStockCapitalReductionReferencePrice`、`TaiwanStockSplitPrice`、`TaiwanStockParValueChange`：公司事件交叉核對。
- 法人與融資融券資料依免費資料集文件另建立 Connector，保留資料日期與發布時間的差別。

`TaiwanStockPriceAdj`、供應商預先算好的週／月 K、分 K，以及全市場單日批次下載等功能各有方案限制；免費版不把這些功能列為已可取得。公司事件足夠時自行計算明確定義的調整序列，資料不足時停用受影響的回測功能。[技術面資料集](https://finmind.github.io/tutor/TaiwanMarket/Technical/)、[基本面資料集](https://finmind.github.io/tutor/TaiwanMarket/Fundamental/)

#### 美國與全球

| 來源 | 介面 | 第一版做法 |
| --- | --- | --- |
| Alpha Vantage | `GET https://www.alphavantage.co/query`；`function=TIME_SERIES_DAILY`、`outputsize=compact` | 先追蹤 SPY、QQQ、SMH、TSM、NVDA、AMD 六個候選標的；正式啟用前驗證每個代號的免費回應 |
| FRED | `GET https://api.stlouisfed.org/fred/series/observations`，指定 `series_id`、`api_key`、`file_type=json` | 起始可評估 DGS10、DGS2、DEXTAUS、DCOILWTICO 等序列，逐項核對單位、來源權利及延遲 |
| ALFRED 歷史版本 | 同一 FRED 介面加上 `realtime_start`、`realtime_end` 或 `vintage_dates` | 用於有歷史版本的總經回測，另核對日內公開時間 |
| SEC | `GET https://data.sec.gov/submissions/CIK{十位CIK}.json`；需要數據時再用 `/api/xbrl/companyfacts/CIK{十位CIK}.json` | 固定公司清單、快取 CIK，更新申報索引；取得新申報後才抓必要文件 |
| GDELT | `GET https://api.gdeltproject.org/api/v2/doc/doc`；`mode=artlist`、`format=json` | 依半導體、關稅、出口限制及持倉公司等主題做少量批次搜尋 |
| Fed RSS | 官方列表中的貨幣政策 Feed，例如 `https://www.federalreserve.gov/feeds/press_monetary.xml` | 擷取事件及原文連結；政策內容以官方頁面核對 |
| Telegram | `POST https://api.telegram.org/bot{token}/sendMessage` | 僅後端呼叫，遮罩 Token，關閉付費廣播 |
| Ollama | `GET /api/tags`、`GET /api/ps`、`POST /api/show`、`POST /api/chat` | 前三者用於模型盤點，最後一個由 LLM Gateway 呼叫 |

端點文件：[FinMind 快速開始](https://finmind.github.io/quickstart/)、[Alpha Vantage](https://www.alphavantage.co/documentation/)、[FRED observations](https://fred.stlouisfed.org/docs/api/fred/series_observations.html)、[SEC API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)、[GDELT DOC](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/)、[Fed Feeds](https://www.federalreserve.gov/feeds/feeds.htm)、[Ollama API](https://docs.ollama.com/api/introduction)。上述是實作契約清單，不代表已使用使用者帳號逐項完成呼叫測試。

### 6.6 會用到哪些網頁，需要爬蟲嗎？

**會用到少量網站擷取，但主資料流程優先採官方 API、開放檔案與 RSS。** 有 API 的行情與財務資料不再從畫面抓表格；需要網頁技術的部分主要是事件日曆、公司 IR 的新文件發現，以及 API 缺少的原始說明。

| 網站／入口 | 擷取方式 | 內容與範圍 | 第一版狀態 |
| --- | --- | --- | --- |
| [證交所](https://openapi.twse.com.tw/) | JSON API | 上市資料與日曆 | 必要，不爬看盤畫面 |
| [櫃買中心](https://www.tpex.org.tw/openapi/) | JSON API | 上櫃資料 | 必要，不爬看盤畫面 |
| [公開資訊觀測站](https://mops.twse.com.tw/mops/) | 先走開放資料；必要時才加入特定查詢頁 Adapter | 公告原文、時間核對與文件連結 | 網頁擷取屬備援；動態頁需單獨確認可用性 |
| [中央社 RSS](https://www.cna.com.tw/about/rss.aspx) | RSS 解析 | 產經證券、科技、國際與兩岸的標題／前言／原文連結 | 必要，依個人非商業規範；不用新聞全文爬蟲 |
| [Fed RSS](https://www.federalreserve.gov/feeds/feeds.htm) | RSS；必要時解析官方事件頁 | 貨幣政策公告 | 必要 |
| [BLS 發布日曆](https://www.bls.gov/schedule/) | HTML 日曆解析 | CPI、就業等發布時間 | 必要；以日曆的時區轉換，不硬編碼日期 |
| [BEA 發布日曆](https://www.bea.gov/news/schedule) | HTML 日曆解析 | GDP、PCE 等事件時間 | 必要 |
| [台積電季度結果](https://investor.tsmc.com/english/quarterly-results) | IR 頁面連結與新增文件偵測 | 財報新聞稿、簡報及財測 | 第一版先納入台積電，保留實際季度文件網址 |
| [NVIDIA 財報](https://investor.nvidia.com/financial-info/financial-reports/default.aspx)與 [RSS 入口](https://investor.nvidia.com/investor-resources/rss/default.aspx) | 優先 RSS／SEC；IR 頁面補充 | 財報、財測、簡報 | 按自選公司範圍啟用 |
| [AMD 財務結果](https://ir.amd.com/financial-information/financial-results) | SEC／IR 頁面與新增文件偵測 | 財報及公司公告 | 按自選公司範圍啟用 |
| [USTR 新聞稿](https://ustr.gov/about-us/policy-offices/press-office/press-releases) | 官方列表與新文章解析 | 關稅與貿易政策的原始公告 | 世界動向的選用來源；先限定相關主題 |
| [GDELT](https://gdeltproject.org/) | API | 搜尋更多世界事件及媒體連結 | 用於發現；原文網站不自動加入全文爬取 |

中央社可用的 Feed 由官方 RSS 入口維護，初期包含 `feeds.feedburner.com/rsscna/finance`、`technology`、`intworld`、`mainland`。只保存授權範圍內的內容，來源及原文網址跟著摘要一起呈現。

網頁入口已核對不等於自動擷取 Adapter 已完成。每個來源啟用前記錄條款、robots、可擷取範圍與更新策略；如果禁止、被擋或需要互動驗證，停用該 Adapter 並標示缺漏，改用允許的 API／RSS 或人工查閱。第一版不以 Yahoo Finance、Google Finance、TradingView 或其他第三方看盤網頁作主要行情爬取來源。

### 6.7 爬蟲與文件擷取技術

| 技術 | 用途 | 第一版使用方式 |
| --- | --- | --- |
| HTTPX | HTTP 請求、逾時、重試、連線池 | API、RSS、靜態網頁與允許下載的文件共用 |
| feedparser | RSS／Atom 解析 | 中央社、Fed、公司 IR Feed |
| BeautifulSoup + lxml | HTML／XML 結構解析 | 事件日曆、公告列表及文件連結 |
| pypdf 等本機 PDF 文字擷取工具 | 已允許取得的財報與簡報文字 | 優先處理文字型 PDF，保留頁碼與原始文件連結 |
| Playwright | 必須執行 JavaScript 的網站自動化 | 選配，只有確認需要且允許的來源才啟用，限制並行與資源 |
| PostgreSQL | URL、內容雜湊、版本、游標、擷取狀態與錯誤 | 確保去重、增量更新及來源追蹤 |

上述函式庫可在本機使用，第一版不需要購買付費爬蟲 API。技術依據：[HTTPX](https://www.python-httpx.org/)、[feedparser](https://feedparser.readthedocs.io/en/latest/)、[BeautifulSoup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/)、[Playwright Python](https://playwright.dev/python/)。函式庫的免費使用不等於來源內容沒有授權限制。

執行原則：

1. API／RSS → 可下載開放檔案 → 靜態 HTML → 必要的動態頁，按來源選擇最穩定的方法。
2. 每來源設速率與連線上限；網頁起始可先單一並行、請求間隔 2–5 秒，遇 `429` 依 Retry-After 退避，實際以上游規則為準。
3. 支援 ETag／Last-Modified、增量游標與內容雜湊；沒有變化不重複解析或送 LLM。
4. 保存發布時間、首次看到時間與擷取時間；只有日期的資料不猜測精確公告時刻。
5. 結構改變或欄位驗證失敗時回報 A4，不把錯位表格寫入主資料庫；用代表性頁面與欄位契約驗證 Parser。
6. LLM 不負責登入網站或繞過保護；它只讀取已擷取且允許使用的內容，也不自行改爬蟲程式。
7. 擷取能力放在 A1、A2、A3 的 Connector，A4 做品質檢核；不因此新增第 9 個 LLM Agent。

### 6.8 免費額度如何支撐每天的資料工作

- **每日全市場台股：** 優先使用 TWSE／TPEx 的全市場日資料，避免每天對所有股票逐檔打 FinMind。只在來源發布後更新，保存可用快照。
- **歷史補齊：** FinMind 先處理 20–30 檔自選／候選股，分批補歷史；這是工程起點，不宣稱可代表完整全市場選股回測。要研究歷史選股，仍需補齊當時股票範圍與下市資料。
- **額度調度：** FinMind 內部可先設不超過 300 次／小時的保守上限，將盤前增量與手動查詢置於初次大量回補之前；這是本系統設定，不是新的官方額度。
- **財務與公司事件：** 上市櫃最新表優先整批取得，歷史按需要補；月營收與季報不每天無差別重抓整段歷史。
- **美股六個觀測標的：** 每次每檔原始日線各一個請求；正常更新一次約 6 次，缺漏時再重試，內部先設每天最多 20 次，保留官方 25 次額度的餘裕。資料尚未更新就標示延遲，不把前一日冒充最新。
- **美股回測邊界：** Alpha Vantage 免費 `compact` 為最近 100 筆，完整日線與 Daily Adjusted 不列為免費第一版依賴。美股先做市場環境資訊，長期含股利回測另找符合授權且足夠的免費歷史，否則先停用。
- **週 K／月 K：** 由已取得的原始日線聚合；遇分割、除息或單位改變時依事件規則處理，避免把未調整價格斷點解讀成策略訊號。
- **新聞與世界事件：** RSS 依站方規範定時增量讀取；GDELT 先每天晚間與清晨各搜一批，按主題合併。資料不足時使用已核對的官方事件，不捏造完整性。
- **LLM：** 優先地端，免費雲端啟用後另設 Token／呼叫配額；服務額度不能滿足時直接模板化，付費開關維持關閉。
- **配額窗口：** 依各供應商的重置時間與計算方式執行，不一律在台灣午夜歸零；未明示日界線時採保守的滾動 24 小時計數。單次輸入／輸出上限還要取模型與免費帳戶速率限制的可行範圍，不能把模型 Context 長度當成可免費使用的每分鐘 Token 額度。
- **盤中：** 免費來源不足以承諾無條件全市場即時監控。未具備合格券商 API 時，監控引擎先用離線重播驗證並清楚標示；正式即時提醒需等實際行情來源接通。

### 6.9 需要準備的帳號、金鑰與來源設定

| 類型 | 準備項目 | 第一版是否必要 |
| --- | --- | --- |
| 台股歷史補齊 | FinMind 免費註冊帳號與 Token | 必要 |
| 美股小型觀測清單 | Alpha Vantage 免費 API key | 必要；若選定其他已驗證免費來源才可替換 |
| 總經與歷史版本 | FRED API key | 必要 |
| 個人通知 | Telegram Bot token、指定 chat ID，先由使用者建立與 Bot 的對話 | 必要 |
| 地端推論 | Ollama 兩個端點的連線、模型清單、硬體與使用額度 | 地端 LLM 啟用前必要；當前未驗證 |
| 免費雲端備援 | Gemini API key；Groq 為額外選配 | 選用，先不啟用付費模式 |
| 即時行情 | 合格券商 API 帳戶、金鑰、訂閱與流量設定 | 正式即時功能啟用前必要 |
| 公開介面 | TWSE／TPEx、RSS、GDELT、SEC | 不需 API key，仍需來源、額度及使用規則設定 |

`data_sources` 增加 `access_type`、`cost_tier`、`key_ref`、`quota_policy`、`license_url`、`allowed_content_scope`、`parser_version`、`verified_at` 與 `enabled`。免費 API、條件式免費、付費與待查證來源在 UI 分開標示；尚未確認免費或權限的 Connector 預設不啟用。

## 7. 如何把美股與世界事件連回台股

建立有來源及版本的「事件 → 傳導途徑 → 產業 → 標的／持倉」關聯，例如：

| 觀察事件 | 可能的傳導途徑 | 需要核對的證據 |
| --- | --- | --- |
| 美國大型公司提高資本支出計畫 | 訂單及供應鏈需求 | 公司原文、實際供應關係、營收曝險 |
| 利率或匯率明顯變動 | 估值、資金成本、匯兌與進出口 | 數據時間、公司幣別曝險、既有市場預期 |
| 出口限制或關稅調整 | 銷售市場與供應鏈調整 | 生效日期、適用產品與地區 |
| 原物料或運輸供給中斷 | 成本、售價、交期 | 個別產業的成本結構與合約條件 |

上述是研究假設，不能直接轉成必然漲跌。跨市場關聯需另做歷史檢驗，也要檢查市場是否已提前反映。

每份研判分開列出：

1. 已確認的事實及來源時間。
2. 已發生的價格或數據反應。
3. 對台股影響的推論與關聯依據。
4. 相反證據、資訊缺口及失效條件。
5. 可觀察的下一個事件或價量條件。

不把 LLM 自評的信心分數當成統計勝率。量化策略若加入跨市場條件，須與原本策略分開測試並比較樣本外結果。

## 8. 每日排程與事件

| 事件 | 觸發時間（Asia/Taipei） | 固定資料／研究 | 交付目標 |
| --- | --- | --- | --- |
| 盤前市場與產業研究 | 05:05 | 收集5分鐘後整理 | 05:30 |
| 台股盤後完整整理 | 17:50 | 收集10分鐘後整理 | 18:30 |

只在台股交易日交付；舊一次性與拆細步驟的排程均停用歸檔。美股收盤更新仍是可重用事件，但不再另設重複的日常觸發。

美股一般收盤是美東16:00，對應台灣夏令隔日04:00、冬令05:00。使用者已明確選擇05:30，等冬令美股收盤再整理。免費來源仍可能延遲，報告要標實際交易日及缺漏，不假稱05:05一定全部公布。[NYSE](https://www.nyse.com/markets/hours-calendars)、[NIST](https://www.nist.gov/pml/time-and-frequency-division/popular-links/daylight-saving-time-dst)

管理分層：資料來源管理API／網站／Key；Agent與事件管理來源清單、A1～A8組合、A3／A6模型路由、報告與交付間隔；排程只引用事件並管理時間／星期／時區。事件可自由新增，不限八個角色。

來源收集、事件整理、品質、量化、報告及交付是內部工作依賴，可從紀錄下鑽。地端失敗保留規則報告；指定時間交付由獨立Worker處理，避免模型阻塞。手動整理預設不發送，明確發送動作或deliver=true才交付。

歷史覆蓋檢查18:40及到期消息清理03:20屬資料維護，不增加額外Agent事件。消息期限與清理時間在資料庫頁管理。

## 9. Telegram 盤前報告

### 9.1 建議內容

正常情況每天一則精簡摘要；完整內容保存在應用內。報告包含：

1. 報告日期、ID、資料截止時間及完整度。
2. 台股最近收盤與目前持倉狀態。
3. 美股隔夜市場及與持倉相關的公司事件。
4. 當日總經及全球重要事件。
5. 候選標的與明確的入選條件。
6. 持倉集中度、風險與策略失效條件。
7. 今日觀察事項、反向證據及來源連結。

報告以「觀察、等待條件、檢視風險、排除」等研究狀態呈現。涉及部位大小時，由使用者設定的資金、風險上限及程式計算產生；停損條件不是成交或最大損失的保證。

```text
台股盤前研究｜{交易日期}
報告 {report_id}｜資料截止 {時間}
資料狀態：{完整／部分缺漏／延遲}

隔夜市場
• {美股實際交易日及已驗證變動}
• {重要公司或全球事件與來源}

今日觀察
• {標的}：{符合的策略條件}
  等待：{觸發條件}；失效：{失效條件}
  反向證據：{內容或資訊不足}

持倉風險
• {集中度、策略偏離或需檢視項目}

資料限制：{若有缺漏，列出受影響項目}
來源／完整報告：{可用連結}
```

以上為模板，不包含實際行情或已產生的投資建議。若應用只在本機開啟，手機無法直接存取本機網址；第一版可直接閱讀 Telegram 摘要，遠端報告入口另用經認證的服務或私人網路提供。

### 9.2 發送與降級

- 使用 Telegram Bot API 的 `sendMessage`；第一版只做單向發送，Bot token 及 chat ID 放在後端管理。
- 使用純文字或經安全編碼的格式，不直接把來源文字當排版指令。
- 摘要預留長度餘裕；`sendMessage` 文字有 4096 字元限制，超長時分段或另附完整報告。[Telegram Bot API](https://core.telegram.org/bots/api#sendmessage)
- 同一個 `report_id + channel + part` 在 Outbox 建立唯一鍵；成功時保存 Telegram message ID。
- 網路逾時可能出現「對方已收到，但本機沒收到回應」，因此不能保證外部端到端恰好一次；使用固定報告 ID、受控重試及重複辨識降低干擾。
- LLM 失敗：發送純數據與規則摘要，標明 AI 研判未完成。
- 必要行情缺漏：省略受影響的新訊號，發送可用資訊與缺漏原因。
- Telegram 失敗：保留待處理及失敗狀態，前端顯示；過期報告不無限重送。

## 10. 即時盯盤規劃

即時監控與日線策略分開。盤中觸及條件可提醒「尚未收盤確認」，不直接當成日線策略已正式觸發。

### 10.1 第一版監控範圍

- 自選股與模擬持倉，起始設計上限可先設 30 檔，再依來源額度與效能調整。
- 訂閱成交與必要報價，保存即時快照和 1 分 K；第一階段不保存全市場完整 Tick。
- 規則包含價格跨越、自訂風險價位、相對成交量異常、持倉曝險及資料連線狀態。
- 相對成交量應和歷史同時段或明示的基準比較，避免拿早盤累積量直接對比整日成交量。
- 價量規則由程式處理；LLM 只在已允許的額外預算內解釋重大事件。

### 10.2 提醒管理

每條規則設定標的、資料類型、閾值、確認方式、冷卻時間、有效時段與通知管道。同一事件使用穩定識別碼去重；預設只在條件首次成立、狀態改變或冷卻後再次符合明確條件時提醒。

可先設定一般提醒每小時上限及同標的冷卻 30 分鐘，持倉重大風險提醒另設規則。沒有新事件時保持安靜，不固定發送「持續監控中」。

斷線時標示停更，重連後重新訂閱並標記資料缺口。區分行情事件時間、系統收到時間、來源延遲及連線心跳；沒有成交不一定代表斷線，延遲行情也不能標成即時。

效能驗收分開量測「來源延遲」與「系統處理延遲」。在已收到資料、主機正常的前提下，規則判斷可先以 p95 小於 2 秒為工程目標；Telegram 交付另依外部網路量測，不宣稱等同交易所原始行情的到達速度。

## 11. PostgreSQL 資料設計

### 11.1 核心資料域

| 資料域 | 主要資料表示意 |
| --- | --- |
| 商品與日曆 | `instruments`、`instrument_versions`、`trading_sessions`、`corporate_actions` |
| 行情 | `daily_bars`、`minute_bars`、`quote_snapshots` |
| 基本及籌碼 | `fundamental_versions`、`revenue_versions`、`institutional_flows` |
| 總經與事件 | `macro_observation_versions`、`economic_events`、`news_items`、`event_clusters`、`entity_links` |
| 來源與品質 | `data_sources`、`source_runs`、`data_quality_checks`、`raw_records`、`dataset_snapshots` |
| 策略及回測 | `strategies`、`strategy_versions`、`backtest_runs`、`simulated_orders`、`simulated_fills`、`equity_points` |
| 模擬帳戶 | `paper_accounts`、`paper_orders`、`paper_fills`、`positions`、`cash_ledger` |
| 個人研究 | `watchlists`、`screener_definitions`、`research_notes`、`alert_rules`、`alerts` |
| Agent 與執行 | `agents`、`agent_config_versions`、`agent_runs`、`jobs`、`job_attempts` |
| 模型與成本 | `llm_providers`、`llm_models`、`model_price_versions`、`llm_requests`、`budget_reservations`、`usage_ledger` |
| 報告及交付 | `reports`、`report_evidence`、`notification_outbox`、`notification_deliveries`、`audit_logs` |

這是邏輯模型；實作時可合併結構相近的表，但須保留版本、來源與執行追蹤能力。

### 11.2 時間、版本與數值

- 時間點使用 `timestamptz`，並另存來源時區、交易市場與當地交易日期；`timestamptz` 本身不保存原始時區名稱。
- 分開保存 `event_time`、`published_at`、`first_seen_at`、`ingested_at`、`available_at` 與修訂版本，不把歷史補抓時間誤當原始公告時間。
- 正式向前執行只能使用系統實際可取得的資料。歷史研究若缺少可驗證的公告時間，採保守的生效延遲或排除，並揭露限制。
- 每次決策只連結 `available_at <= decision_time` 且當時可見的資料版本；歷史補抓的可用時間需有依據，不能由 LLM 猜測。
- 資料快照使用不可變的版本 ID／Manifest，固定引用的資料版本；單靠一個截止時間不能重現日後被修正的舊資料。
- 商品主鍵包含市場與商品身分，不只用股票代號；行情另帶週期、交易時段及來源。
- 成交金額、費用、現金與持股帳務使用適合的精確數值型別；統計計算可用浮點，但輸入、算法版本及輸出精度須固定。
- 保留原始價與調整規則；衍生指標可重算，不覆蓋原始資料。
- 分 K、事件及大量執行紀錄依實際資料量做時間分割與保留策略；日線先維持簡單索引。

### 11.3 任務與可靠性

第一階段以 PostgreSQL 任務表減少額外基礎設施。Worker 以短交易及 `FOR UPDATE SKIP LOCKED` 領取工作，保存租約、心跳、重試、截止時間與唯一鍵；領取後釋放交易，再執行外部呼叫。這個鎖定方式用於工作佇列，不用來取代一致性的市場資料快照。[PostgreSQL SELECT 文件](https://www.postgresql.org/docs/current/sql-select.html)

租約到期可能造成任務再次執行，因此資料寫入、成本預留與通知 Outbox 都要能重入。`LISTEN/NOTIFY` 可用作喚醒提示，任務表才是持久狀態來源。先不部署 Redis；若未來有明確吞吐瓶頸再評估。

資料來源錯誤不能默默以另一家資料覆蓋：切換時保留來源、欄位定義差異及品質狀態。供應商到達截止時間仍未更新時，報告標示資料不足。

## 12. API 規劃

統一以 `/api/v1` 提供版本化介面；後端透過 OpenAPI 產出契約。長任務回傳 `202 Accepted`、任務 ID 與查詢位置，前端不持續等待一個長 HTTP 請求。

| 介面群組 | 端點示意 | 功能 |
| --- | --- | --- |
| 商品與圖表 | `GET /instruments`、`GET /instruments/{id}/bars` | 商品搜尋、分頁、期間及週期查詢 |
| 研究資料 | `GET /instruments/{id}/research` | 基本、籌碼、事件與資料截止時間 |
| 選股 | `POST /screeners`、`POST /screeners/{id}/runs` | 儲存條件並建立工作 |
| 策略 | `GET/POST /strategies`、`POST /strategies/{id}/versions` | 策略版本管理 |
| 回測 | `POST /backtests`、`GET /backtests/{id}` | 建立、查詢、比較及匯出結果 |
| 模擬帳戶 | `GET/POST /paper/accounts`、`POST /paper/accounts/{id}/orders` | 模擬帳務與委託 |
| Agent | `GET /agents`、`PATCH /agents/{id}`、`POST /agents/{id}/runs` | 設定、啟停、手動執行 |
| LLM | `GET/POST /llm/providers`、`GET/POST /llm/models` | Provider、模型與定價管理 |
| 模型綁定 | `PUT /agents/{id}/llm-binding` | 主模型、備援與限額 |
| 成本 | `GET /usage`、`GET/PUT /budgets` | 按日期、Agent、模型檢視與控制成本 |
| 資料狀態 | `GET /sources/status`、`POST /sources/{id}/sync` | 覆蓋、缺漏、延遲與補抓 |
| 報告 | `GET /reports`、`POST /reports/preview`、`POST /reports/{id}/send` | 檢視、預覽與受控重送 |
| 監控 | `GET/POST /alert-rules`、`GET /alerts` | 盤中規則與事件 |
| 工作 | `GET /jobs/{id}`、`POST /jobs/{id}/cancel` | 進度、錯誤與取消 |
| 推送與健康 | `GET /events`、`/ws/market`、`GET /health/live`、`GET /health/ready` | SSE、行情訂閱及服務健康 |

時間使用 ISO 8601 並帶時區；回應包含來源、基準時間與品質狀態。建立回測、手動重跑及重送通知支援冪等鍵。REST 與串流都需認證，不能讓未授權客戶端直接訂閱持倉與成本資料。

## 13. 前端畫面與操作

| 畫面 | 主要內容 |
| --- | --- |
| 每日總覽 | 今日報告、資料完整度、候選股、持倉風險、重要事件 |
| 個股研究 | K 線、量價、指標、營收、財報、籌碼、公司事件與研究筆記 |
| 跨市場研究 | 美股、半導體、總經事件與台灣產業／持倉的關聯證據 |
| 選股工作區 | 條件式選股、入選原因、歷史選股快照與自選股 |
| 策略與回測 | 規則設定、費用及撮合假設、績效、交易明細、版本比較 |
| 模擬帳戶 | 虛擬資金、委託、成交、持倉、配息與資金曲線 |
| 盤中監控 | 自選股行情、規則狀態、來源延遲、事件及連線狀態 |
| Agent 管理 | 8 個角色的狀態、範圍、排程、模型、預算及執行紀錄 |
| 模型與成本 | Provider／模型設定、價格表、日月成本、配額與緊急停止 |
| 資料與報告管理 | 來源設定、缺漏與補抓、盤前預覽、Telegram 交付紀錄 |

桌面先做好多欄研究，手機優先支援報告、持倉、提醒及 Agent 狀態。圖表支援台股慣用漲跌配色，也可自訂；顏色搭配數值與文字狀態。

## 14. Podman 與 Docker 相容方式

- 使用標準 OCI 映像及 Compose Specification，維護一份主要 `compose.yaml`，開發差異放在覆寫檔。
- `podman compose` 會呼叫外部 Compose provider，需固定並記錄 provider 及版本，不能只測 Podman 主程式。[Podman Compose 文件](https://docs.podman.io/en/latest/markdown/podman-compose.1.html)
- Compose 規格描述服務、網路與磁碟；相容性仍要在實際使用的 Podman provider 及 Docker Compose 各做一次驗證。[Compose 文件](https://docs.docker.com/reference/compose-file/)
- 資料持久化使用 named volumes，備份掛載另行設定；不依賴容器內暫存資料。
- 優先 rootless、非特權埠與服務名稱連線，不綁定 Docker socket、不要求 host networking 或 privileged 模式。
- 標準檔案掛載提供 Secrets，核心流程不依賴單一引擎專屬 Secret 實作；本機開發 `.env` 不納入版本控制。
- `depends_on` 不視為已可用的保證；服務內仍需資料庫重試、readiness 及失敗恢復。
- 鎖定基底映像、套件及 Compose provider 版本；有 ARM64／AMD64 需求時，特別驗證券商 SDK 與本機模型相依性。
- 資料庫 migration 使用受控的一次性工作，不讓多個 Worker 同時自動遷移。

預期操作介面如下；目前尚未建立這些部署檔：

```bash
podman compose up -d --build
```

```bash
docker compose up -d --build
```

主機需持續運作才能完成夜間整理與盤前報告。本機筆電可用於開發；正式排程放在不休眠的主機較合適。若使用 macOS Podman，另將 Podman machine 的啟動、記憶體、磁碟與自動恢復納入部署驗收。

## 15. 金鑰、權限與維運

- 前端只取得必要資料；行情、LLM 及 Telegram 金鑰均留在後端，絕不放入 `VITE_*` 或前端 Bundle。
- 動態新增的金鑰可加密保存在 PostgreSQL，解密主金鑰由外部 Secret 檔提供，與資料庫備份分開保管；UI 只顯示遮罩。
- 個人本機模式預設只綁定 loopback；開放遠端時加入登入、TLS、請求限制及串流認證。
- LLM 取得必要的研究摘要與最少持倉資訊；資料收集和分析角色不具實盤下單權限。
- 新聞、公告和網頁內容都是資料，不是執行指令；不能讓它們修改模型端點、讀取金鑰、執行任意程式或變更排程。
- 使用者設定的 Provider URL 需驗證與限制，避免後端被用來任意存取內部服務。
- 日誌保存 request／run／report ID、錯誤、延遲及用量，不記錄明文金鑰。新聞等內容按授權與保留政策儲存。
- 每日備份 PostgreSQL，定期做還原演練；Provider 金鑰、主金鑰與外掛檔案也要有可恢復方案。
- 監控資料新鮮度、工作失敗、盤前交付、模型費用、磁碟與備份狀態；同一台主機的通知無法偵測自身完全停機，後續可加入外部心跳檢查。

## 16. 開發階段與驗收

以下以單人全職、採既有 API 與圖表函式庫的情況粗估；資料授權、歷史補齊及部署硬體會影響工期。階段可依驗收結果調整，不以週數取代完成條件。

| 階段 | 粗估 | 交付內容 | 驗收重點 |
| --- | --- | --- | --- |
| P0 技術骨架與資料驗證 | 1–2 週 | Vite／React／Tailwind、FastAPI、PostgreSQL、Podman／Docker 骨架、來源盤點 | 兩種引擎可啟動；資料覆蓋與更新時點有紀錄；金鑰不進前端 |
| P1 資料與研究 | 2–3 週 | 台股日線、公司事件、基本／籌碼資料、美股小型觀測清單、K 線及選股 | 資料有來源、時間及品質；缺漏不冒充最新 |
| P2 Agent 與盤前交付 | 2–3 週 | 8 個角色管理、A3／A6 模型切換、預算、夜間與盤前工作、Telegram | 完整與降級報告均可跑通；失敗、超額、逾時有正確處理 |
| P3 回測與模擬 | 3–4 週 | 共用策略引擎、成本及公司事件、回測、模擬帳戶 | 相同版本可重現；不使用未來資訊；模擬帳務可核對 |
| P4 盤中監控與強化 | 2–3 週 | 授權串流、自選股規則、冷卻去重、斷線恢復、備份與效能 | 無需 LLM 即可觸發；延遲與資料缺口可見；回測不阻塞報告 |

完整範圍約 10–15 週的工程量級。可在 P2 先用每日研究與報告；需要策略驗證時，以 P3 通過作為第一個完整研究版本。

### 16.1 必須完成的驗證情境

1. **回測時間：** 收盤訊號最早下一交易時點執行；財報及美股資料不得早於公開與可用時間。
2. **公司事件與帳務：** 配息、分割、減資等不重複計收益；模擬成交、現金與持倉能逐筆對帳。
3. **資料修訂：** 同一快照可重跑出一致結果，修正後建立新版本。
4. **市場日曆：** 台股休市、美股休市、夏冬令時間及提早收盤都能正確排程。
5. **盤前期限：** 模型失敗、來源延遲及費用用完時仍產生明確的降級報告，不無限等待。
6. **預算競爭：** 多個並行任務、重試與備援不能各自繞過總額限制。
7. **通知重試：** 發送逾時、重啟及重跑不大量重複推送，交付狀態可追查。
8. **盯盤失效：** 斷線、資料過期、行情安靜及規則反覆跨越都有明確狀態。
9. **部署與恢復：** Podman 與 Docker 各驗證啟動、migration、持久化、重啟及備份還原。

## 17. 建議專案結構

```text
stock-research/
  frontend/
    src/
      pages/
      components/
      features/
        research/
        backtests/
        paper/
        agents/
        monitoring/
        costs/
      api/
  backend/
    app/
      api/
      models/
      schemas/
      connectors/
        taiwan/
        us/
        macro/
        news/
        quotes/
      agents/
      llm/
        adapters/
        routing/
        budgets/
      engine/
        indicators/
        strategies/
        execution/
        accounting/
        risk/
      jobs/
      reports/
      notifications/
    migrations/
    tests/
  deploy/
    frontend.Containerfile
    backend.Containerfile
    proxy.conf
  docs/
  compose.yaml
  compose.dev.yaml
  .env.example
```

## 18. 實作前的選型事項

使用方向、前端、API 後端、PostgreSQL、Podman／Docker 相容，以及 Telegram 盤前交付已確定。以下事項不阻擋規格設計，但在對應功能上線前需有明確設定：

| 事項 | 預設規劃／處理方式 |
| --- | --- |
| 實際資料供應商及方案 | 第一版指定 TWSE／TPEx、FinMind Free、Alpha Vantage Free、FRED 及公開 Feed；先驗證覆蓋與回應，不啟用付費功能 |
| 美股與總經觀測清單 | 先用小型觀測清單，按持倉相關性擴充 |
| 即時行情帳戶與授權 | 在 P4 前選定；未取得時可用明示的離線重播驗證監控，不冒充即時 |
| LLM 供應商、模型及費用 | 以第 5.5 節具名候選開始評測，管理介面綁定已驗證端點；付費呼叫與盤中額外推論預設關閉 |
| Telegram Bot 與接收對象 | 使用個人 Bot token 及指定 chat ID，先測試交付再啟用正式排程 |
| 長駐主機 | 先本機開發，正式排程使用可持續運作的主機 |
| 模擬資金與風控 | 由使用者設定初始資金、交易成本、持倉及風險限制 |

第一個可交付里程碑應是：**從真實來源完成一次夜間整理、清晨補抓、版本化資料快照、可追溯的研究報告與 Telegram 發送，同時能在介面看見每個 Agent 的狀態及 LLM 成本。** 隨後以同一套資料接上可信的回測與向前模擬。


## 19. 最新實作現況（2026-11-02）

- Vite／React／Tailwind、FastAPI、PostgreSQL18、Podman八個長駐服務；Docker Compose設定相容，Docker daemon未在此機實跑。
- 黑色高對比介面、真實加權指數與前四檔自選；自選三年、其他十八個月歷史背景補抓，來源限額自動延後。
- 全市場產業研究不依賴自選：漲跌廣度、等權樣本漲跌、成交額／比重、三大法人淨股數與消息；日線／籌碼日期不同時不估算。
- 產業法人方向＝官方淨股數乘同日收盤價，是估算，非實際買賣金額；大盤另呈現官方法人買賣金額。成交額是交易熱度，非資金淨流入。
- 11/2實測1,950檔普通股、36個產業、1,950檔成交額、1,842檔同日法人涵蓋；缺漏不當零。資料量會隨後續同步變動。
- 整體市場與我的自選分頁；資料來源／完整性、免費Key待辦與交付紀錄折疊。圖表由本機產生PNG，可下載並隨Telegram寄出。
- 事件與排程分離，自訂事件可選來源、Agent與各別模型路由。實際僅兩個日常觸發，其他舊排程停用歸檔。
- 四種原生LLM介面、前端Key加密、同端點多模型、Thinking／上下文／輸出控制、費率／配額／預算已完成。Gemma Thinking及地端不限輸出已啟用；雲端未啟用。
- 主專案 `/Users/collin/Desktop/Projects/stock-research`，本機Git main；原outputs位置為符號連結，沒有重設資料庫、變更Key或新增遠端推送。

## 20. 有限的消息保存與容量

新聞及公告摘要180天，事件整理／網站索引30天，報告與通知文字副本365天，可前端調整，每日依設定清理。報告中的新聞快照依報告期限另存，不會無限保留。日線、財報、法人結構化資料、回測及帳務不受消息清理影響。Telegram端已發訊息與既有備份另計。

週／月／年K查詢時計算；五檔只保留最新快照。全市場研究可先規劃100GB資料卷，備份另估；詳見docs/storage-capacity.md。原始價格尚未完整還原公司事件，ETF回測仍停用；即時股價與五檔仍待上游接入。

## 21. 實際交付與驗證

11/2早上A3／A6未通過模型驗證，規則報告06:00已確認寄出。原紀錄只留通用錯誤，不能斷言全部都是截斷。之後Thinking開啟時，4,096總額度確實被思考耗盡而未完成結論；依使用者要求改為不限制地端Output Token。

今天重新執行盤後事件，規則備援版先交付；完成不限輸出的Thinking版後，另補寄圖表與文字，兩次均有Telegram回覆確認。未對舊失敗紀錄改寫成成功，沒有實際雲端推論。

本機與正式Linux容器均通過61項測試；見docs/verification.md。測試使用獨立twstock_test，不清除主庫。程式檔、來源與限制見README、docs/events-and-schedules.md、docs/free-api-keys.md、docs/llm-adapters.md。
