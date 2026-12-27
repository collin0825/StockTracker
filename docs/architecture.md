# 專案架構與程式說明

這份文件說明系統由哪些部分組成、每個資料夾放什麼、程式實際怎麼跑。怎麼操作網站請看 [使用手冊](../README.md)。

## 目錄

1. [一張圖看懂](#1-一張圖看懂)
2. [執行中的服務](#2-執行中的服務)
3. [資料夾](#3-資料夾)
4. [程式在做什麼：跟著流程看](#4-程式在做什麼跟著流程看)
5. [後端檔案對照](#5-後端檔案對照)
6. [前端檔案對照](#6-前端檔案對照)
7. [資料庫](#7-資料庫)
8. [AI 角色、模型與 prompt](#8-ai-角色模型與-prompt)
9. [權限與安全](#9-權限與安全)
10. [API 與外部介面](#10-api-與外部介面)
11. [監控、打包與部署](#11-監控打包與部署)
12. [開發與測試](#12-開發與測試)
13. [想改什麼，先看哪裡](#13-想改什麼先看哪裡)

## 1. 一張圖看懂

後端只有**一份程式**，用不同的指令啟動成不同服務。服務之間不直接互相呼叫，全部透過同一個 PostgreSQL 交換資料和工作。

```mermaid
flowchart TB
  B["瀏覽器／手機"] --> W["web :8088<br/>nginx＋React"]
  W -->|/api/| A["api :8008<br/>登入、權限、所有功能的入口"]
  P["iPhone Apple Pay"] --> G["webhook-gateway :8089<br/>只收付款（選用）"] --> A
  C["Claude 等 AI 工具"] --> M["mcp :8090（選用）"]
  A <--> DB[("PostgreSQL 18＋pgvector<br/>帳務、行情、設定、工作單、向量")]
  M <--> DB
  S["scheduler<br/>到點就建立工作、接收 Telegram"] <--> DB
  K["5 個 worker<br/>data／research／backtest／monitor／ledger"] <--> DB
  BK["backup<br/>加密備份"] <--> DB
  S <--> T["Telegram"]
  K --> T
  K --> O["家裡的 Ollama<br/>Gemma 4、bge-m3"]
  K --> D["公開資料來源<br/>證交所、櫃買、中央社、Fed"]
  PR["Prometheus :9090"] -.收集數字.-> A & S & K
  GF["Grafana :3000"] --> PR
```

為什麼這樣設計：

- **api 只做馬上能完成的事。** 耗時的工作寫成一張「工作單」存進資料庫，由 worker 執行。模型很慢或當掉時，網頁和記帳不受影響。
- **沒有另外的佇列軟體。** 工作單就是資料庫的 `jobs` 表，少一個要維護的服務，備份時也一起備份。
- **模型只寫文字。** 價格、均線、分數、帳務和加總都由程式計算，模型的輸出要通過檢查才會採用。

## 2. 執行中的服務

| 服務 | 本機連接埠 | 啟動的程式 | 工作 |
| --- | --- | --- | --- |
| `web` | 8088 | nginx | 回傳網頁；把 `/api/` 轉給 api |
| `api` | 8008 | `app/main.py` | 登入、權限、所有 API |
| `scheduler` | 無 | `app/scheduler.py` | 每 15 秒看時間，到點就建立工作；接收 Telegram 訊息；送出系統告警與排程結果 |
| `worker-data` | 無 | `app/worker.py --queue data` | 下載行情、財報、新聞 |
| `worker-research` | 無 | `app/worker.py --queue research` | 選股、整理新聞、產生報告 |
| `worker-backtest` | 無 | `app/worker.py --queue backtest` | 回測 |
| `worker-monitor` | 無 | `app/worker.py --queue monitor` | 寄送報告與通知 |
| `worker-ledger` | 無 | `app/worker.py --queue ledger` | 交易分類、讀照片、匯率、向量、AI 顧問 |
| `backup` | 無 | `app/worker.py --queue backup` | 加密備份；只有它看得到備份資料夾 |
| `postgres` | 55432 | PostgreSQL 18＋pgvector | 唯一的主要資料庫 |
| `prometheus` | 9090 | Prometheus | 收集數字、判斷告警，保留 30 天 |
| `grafana` | 3000 | Grafana | 畫圖 |

另外有一個只在啟動時跑一次的 `migrate`（`app/bootstrap.py`，更新資料表），以及兩個預設不啟動的服務：`webhook-gateway`（8089）和 `mcp`（8090）。所有連接埠都只對本機開放。

寄送獨立成 `worker-monitor`，是為了讓模型寫報告寫很久時，準時寄送不會被擋住。

## 3. 資料夾

原則是一個服務一個資料夾，打包方法（`Dockerfile`）放在裡面，由最外層的 `compose.yaml` 決定要啟動哪些服務。


```text
stock-research/
├─ compose.yaml        唯一的總開關：要啟動哪些服務
├─ backend/            後端（Python）
│  ├─ Dockerfile
│  ├─ app/             主程式
│  │  ├─ core/         登入、權限、帳本界線、額度、監控：每個功能都會用到
│  │  ├─ modules/      新功能，一個領域一個資料夾
│  │  │  ├─ ledger/       記帳
│  │  │  ├─ wealth/       淨資產、匯率、財務顧問
│  │  │  ├─ market/       公告與新聞的語意搜尋
│  │  │  ├─ reminders/    繳款與其他提醒
│  │  │  ├─ flows/        籌碼流向
│  │  │  ├─ scan/         拍發票與收據
│  │  │  ├─ statements/   帳單 PDF 與照片
│  │  │  ├─ prompts/      Prompt 的版本與試跑
│  │  │  ├─ compose/      研究流程的編排與自己建立的角色
│  │  │  └─ external_mcp/ 連接別人的 MCP 工具
│  │  ├─ assets/       報告圖片用的中文字型
│  │  └─ *.py          股票研究、排程、AI、Telegram
│  ├─ migrations/      資料表的每一次變更
│  └─ tests/           後端測試
├─ frontend/           前端（React）
│  ├─ Dockerfile
│  ├─ nginx/           網頁伺服器設定
│  ├─ src/             每一頁的程式與樣式
│  └─ public/          圖示、安裝成 App 的設定、離線程式
├─ monitoring/         監控
│  ├─ prometheus/      收集數字、告警規則
│  └─ grafana/         監控圖表
├─ gateway/            Apple Pay 記帳的對外入口（選用）
├─ browser-tests/      用真的瀏覽器操作的測試
├─ config/             不含秘密的設定檔範本（`feature.env.example`、`dev.env.example`、`prod.env.example`）與本機捷徑（`feature.env`、`dev.env`，不進 Git）
├─ scripts/            產生設定、測試、部署、搬家
│  ├─ local/           在 Mac 上試用的網站
│  └─ windows/         Windows Server 安裝
├─ docs/               說明文件、截圖、第三方授權
└─ .github/workflows/  GitHub 自動檢查
```

實際設定檔存在專案資料夾外（Mac 在 `~/.wealth-os/feature.env`、`~/.wealth-os/dev.env`，正式主機在 `/root/.wealth-os/.env`），Git 與容器映像都不追蹤。資料庫備份也不放在專案裡：每日的加密備份在 `~/.wealth-os/backups/daily/`，部署前的備份在 `~/.wealth-os/backups/`，兩份舊備份在 `~/.wealth-os/archive/`。

## 4. 程式在做什麼：跟著流程看

### 4.1 啟動

`podman compose up` 先啟動 `postgres`，再執行一次 `migrate`：

1. `bootstrap.py` 用資料表擁有者的身分，執行 `backend/migrations/versions/` 裡還沒跑過的更新。
2. 建立權限受限的資料庫角色 `wos_app`，並安裝列級權限（`core/rls.py`）。它和第 1 步在同一個交易裡：更新失敗或中途被停掉，資料表和權限都維持原樣。
3. `seed.py` 補上預設資料：A1–A11、41 個資料來源、兩個排程、三個事件。已經存在的不會覆蓋。

`migrate` 成功後 api 才啟動；api 健康後，worker 和 scheduler 才啟動。

### 4.2 每個請求都要通過的檢查

```mermaid
flowchart LR
  R["請求"] --> N["nginx 轉送"] --> A["auth.py<br/>你是誰？"] --> P["policy.py<br/>能做這類事嗎？"] --> S["spaces.py<br/>在這本帳是什麼角色？"] --> L["rls.py<br/>資料庫只開放這幾本帳"] --> F["執行功能"]
  A -->|沒登入| E1["401"]
  P -->|沒有權限| E2["403"]
  S -->|不是成員| E3["404"]
```

`core/policy.py` 是一張表，列出每個網址需要什麼權限。**沒列到的一律只有系統管理員能用**，所以新增 API 時忘了登記，結果是打不開，不是人人都能用。

最後一層在資料庫：連線只看得到程式宣告過的帳本。即使某個查詢漏寫條件，也只會得到 0 筆，不會看到別人的帳。

### 4.3 記一筆帳

1. `quick-entry.jsx` 收到金額，先存進手機的資料庫（`offline.js`），再送到後端，所以斷網也不會丟。
2. `modules/ledger/router.py` 收下，呼叫 `service.py` 的 `ingest()`。網站、Apple Pay、Telegram、拍照、帳單匯入都走這同一個入口。
3. `ingest()` 整理金額與商家、換算台幣，並檢查重複：同一個送出編號、同一張發票號碼，或前後 2 分鐘內金額、商家、卡片都相同，就視為同一筆。檢查時會先鎖住，兩次同時送達也只會記一筆。
4. 已選分類就完成。沒選的話建立一張分類工作單：

```python
if enqueue_job and tx.status=='pending':
    enqueue(db,'ledger_classify',{'transaction_id':tx.id,'user_id':user_id},queue='ledger',priority=20)
```

5. `worker-ledger` 執行 `classify.py`，由便宜到貴依序判斷：記過的商家直接套用 → 用向量找相似度 0.85 以上的商家 → 問 AI（A9），信心 0.7 以上才採用 → 都不行就放進「待審核」。使用者改過的分類會記住，AI 不能覆蓋。

### 4.4 背景工作怎麼排隊

工作單有種類、佇列、內容、優先順序、最晚時間和去重鍵。`worker.py` 的 `run_one()` 每次拿一張：

```python
.order_by(Job.priority,Job.created_at).with_for_update(skip_locked=True).limit(1)
```

意思是先做優先順序高的；拿到的那張會鎖住，其他 worker 直接跳過，所以不會重複做。接著：

- **有前置工作時先等。** 前置工作還沒完成，就 2 秒後再看；過了 `allow_partial_after` 就用現有結果繼續，不會無限等下去。
- **過了最晚時間就取消**，標成 `expired`。
- **做到一半當機**，10 分鐘後會被重新領取；重試次數用完標成失敗。
- **來源限流或 Telegram 連不上**，延後再做，不算一次失敗。
- **去重鍵**由「排程、原定日期、時間、步驟」組成，所以重開機或跑兩個 scheduler 都不會重複執行。

`workflows.py` 的 `handle_job()` 依種類決定要呼叫哪一段程式；記帳相關的種類在 `modules/jobs.py` 的 `handle()`。

### 4.5 每日自動研究：從時間到報告

一個**流程**有自己的步驟、時間和模型設定；到了時間就執行一次。資料存在這幾張表：

| 名詞 | 資料表 | 內容 |
| --- | --- | --- |
| 開始時間 | `schedules` | 時間、時區、星期、是否限交易日、要啟動哪個流程 |
| 流程 | `workflow_events` | 名稱、來源、幾分鐘後截止與寄出；沒有編排過時，用勾選的角色決定步驟 |
| 流程的版本 | `flow_versions` | 編排過的內容：下載、每一層有哪些步驟、最後的彙整與寄送、這個流程專用的模型與資料 |
| 角色 | `agents`、`research_roles` | 開關、共用的模型、24 小時次數上限；自己建立的角色另有可讀資料與輸出欄位 |
| Prompt 的版本 | `prompt_versions` | 所有流程共用的，和只給某個流程用的 |
| 步驟的結果 | `run_step_results` | 每次執行、每個步驟交出的內容、依據、用了哪個模型與哪一版 prompt |

執行的順序：

1. `scheduler.py` 的 `tick_scheduler()` 發現時間到了。`core/catchup.py` 另外判斷有沒有錯過的時間要補做。
2. `agent_schedule.py` 的 `dispatch_event()` 讀流程，用開始時間算出資料截止、寄出和最後期限。
3. 沒有編排過的流程走 `dispatch_agents()`，依固定順序建立工作單；編排過的走 `dispatch_layers()`，依層建立。兩種都會寫好誰要等誰。
4. `build_report()` 先由程式寫出整份報告（大盤、產業、籌碼、美股、自選股、新聞、策略候選），再請模型寫研判。模型失敗時，報告照樣完成，狀態是 `rules_only`；成功則是 `ai_reviewed`。
5. 寄出時間到了，研判還沒完成，`send_report` 會自己產生一份規則版報告寄出。

**內建的步驟**（`flow_steps.py` 的 `STEPS`）：

| 步驟 | 角色 | 建立的工作單 | 佇列 | 開始條件 | 執行的程式 |
| --- | --- | --- | --- | --- | --- |
| 台股資料 | A1 | 每個來源一張 `source_sync`，加一張補歷史的 `history_plan`、一張 `agent_run` 統計 | data／research | 立刻 | `connectors.py`、`extended_sources.py`、`history.py` |
| 美股與總經 | A2 | 每個來源一張 `source_sync`，加一張 `agent_run` 統計 | data／research | 立刻 | `connectors.py` |
| 新聞 | A3 | 每個來源一張 `source_sync` | data | 立刻 | `connectors.py` |
| 事件整理 | A3 | `event_digest` | research | 截止時間，等下載完成 | `workflows.py`，**呼叫模型** |
| 資料檢查 | A4 | `agent_run` | research | 截止時間，等前面完成 | `workflows.py` 的 `quality()` |
| 選股與成績單 | A5 | `agent_run` | research | 同上 | `strategy_service.py`、`strategy_performance.py` |
| 自己建立的角色 | `R…` | `role_run` | research | 等上面每一層 | `modules/compose/run.py`，**呼叫模型** |
| 綜合研判 | A6 | `report` | research | 等前面全部 | `workflows.py` 的 `build_report()`，**呼叫模型** |
| 寄出報告 | A7 | 系統管理員一張 `send_report`；其他有 bot 的人各一張規則版 `report` | monitor／research | 寄出時間 | `create_outbox()`、`send_outbox()` |
| 盤中監控 | A8 | `agent_run`，目前只回報「等待行情」 | research | | 預設沒有放進任何流程 |

**編排的規則**（`modules/compose/layout.py`）：

- 順序固定是：下載 → 第 1 層 → 第 2 層 … → 綜合研判 → 寄出。同一層互不等待，每一層都拿得到上面所有層的結果，所以不可能接成一圈。
- 一個流程最多 10 個 AI 步驟、8 層；同一個方塊只能放一次。只要有任何一個 AI 步驟，最後一定有綜合研判。
- 啟用前，`checks.py` 用最近的實際耗時估算來不來得及在寄出前做完，並檢查模型與角色的次數夠不夠。來不及或不夠時會先說明，要管理員確認才啟用。
- 流程的版本和 prompt 的版本一樣：草稿 → 使用中 → 舊版。執行中的流程用開始時的版本，中途修改不影響。
- 流程沒有專用設定的部分，跟著角色共用的設定走；專用的 prompt、可讀資料和模型只影響那個流程。

**步驟怎麼把結果交給下一步**：

- 每一步交出相同格式的 JSON（`step_output.py`）：角色、狀態、看法、摘要、最多三個重點（各附證據編號）、反方理由、缺少的資料，以及角色自訂的欄位。
- 後面的步驟會同時拿到前面的結果，和那些結果所引用的原始證據。前面角色的話只是參考，不能當成證據引用。
- 某一步失敗、逾時或被檢查擋下，流程照樣往下走；最後的報告會寫出少了誰的結果與原因。
- 讀過自選股或策略候選的結果，不會放進別人的報告。

**角色可以讀什麼**：只有 `modules/compose/data.py` 列出的八種資料，程式先查好再交給模型。沒有記帳、淨資產和持股，角色也沒有任何工具，不能執行程式、連網或下單。

舊資料不會被當成現在的事：

- **大盤指數和法人總額**如果不是最新交易日的，不會交給模型，並在報告的「待補資料」說明；報告的表格仍會顯示，並標明日期。
- **新聞與公告**只用 7 天內的，以新聞本身的發布時間為準，來源沒有寫時間才用收到的時間。上一個交易日收盤（13:30）之後的排在最前面，各來源輪流，最多 20 則，每則都帶時間。
- 模型會知道這份報告的日期。7 天內沒有新聞時不呼叫模型，步驟的結果直接寫「沒有新的新聞」。停機後補跑也用同一條規則。

「待補資料」由程式去掉重複的項目，包括前面步驟已經寫過的。

寄送先寫進 `notification_outbox` 再送。送出後沒有收到 Telegram 確認時標成 `unknown`，**不會自動重送**，避免同一份報告寄兩次。

手動執行走同一段程式，差別是立刻開始、不寄出（除非明確要求）。

**試跑**（`modules/prompts/trial.py`、`modules/compose/trial.py`）用目前的資料真的問一次模型，但不下載、不寄出、不存成報告。試跑有自己的每日 30 次上限，不占用正式報告的次數；正式流程快開始時會讓路。進度與取消在 `modules/prompts/progress.py`。

### 4.6 呼叫一次模型

所有模型呼叫都經過 `llm.py` 的 `analyze()`，順序固定：

1. 檢查全域開關、角色開關、模型是否啟用。指定只用地端時，雲端模型一律拒絕。
2. 組合 prompt、證據和輸出格式。證據換成 `e1`、`e2` 這種短編號，回來後再換回原本的編號。超過輸入上限時，每一類證據先保留最低數量，再依重要性補滿（`evidence.py`），並記下哪一類省略幾筆。
3. `reserve()` 檢查次數與預算，先預留費用再呼叫。
4. 依供應商的格式送出（Ollama、Gemini、OpenAI、Claude）。
5. 檢查結果：有沒有寫完、格式對不對、引用的證據是否真的存在；研究流程另外檢查文字裡有沒有自己寫數字或「最高、最低」之類的排名。
6. 任何一關不過就不採用，記下原因，由呼叫的程式改用規則版。研究流程會把被擋下的原文和用到的字詞留在步驟的紀錄裡，只有管理員看得到。

`llm_routing.py` 在外面多包一層，決定用地端、雲端，或地端失敗再換雲端；開啟思考而沒寫完時，也由它關掉思考再問一次。思考與輸出上限見 [模型接入與分工](model-routing.md)。

### 4.7 照片與帳單

- **電子發票**：`scan/einvoice.py` 直接解 QR code，不用模型。
- **一般收據**：`scan/receipt.py` 請家裡的模型把字抄下來，日期和加總由程式核對。
- **帳單 PDF**：`statements/pdf.py` 另開一個隔離的程序打開檔案，那個程序不能讀檔、不能連網、有時間和記憶體上限。`layout.py` 先用文字位置讀出明細並核對加總，讀不懂或加總不符才交給模型。
- 使用者確認之後，才走 4.3 的 `ingest()` 入帳。照片和 PDF 只送給家裡的模型，讀完就丟，不存檔。

### 4.8 Telegram

`telegram_listener.py` 在 scheduler 裡，替每個 bot 開一條執行緒，主動向 Telegram 問有沒有新訊息，所以**不需要對外開放任何連接埠**。收到後由 `telegram_chat.py` 判斷：指令直接回答；像「午餐 120」交給 `quick_entry.py` 拆成交易；提醒的句子交給 `reminders/words.py`；照片建立工作單，讀完再更新那則訊息。

### 4.9 其他定時工作

`modules/jobs.py` 的 `maintenance()` 每 15 秒檢查一次，和研究排程分開，研究排程暫停時也會繼續：

| 時間 | 工作 |
| --- | --- |
| 每 10 分鐘 | 建立新聞與公告的搜尋索引、補上缺少的向量 |
| 17:30 | 更新匯率 |
| 21:00 | 預算提醒 |
| 23:50 | 每日淨值 |
| 03:20、18:40 | 清理到期資料、補抓歷史行情 |
| 依設定，預設 04:00 | 加密備份 |
| 每 15 秒 | 檢查有沒有到期的提醒 |

### 4.10 前端

`site.js` 是網站地圖，`main.jsx` 依網址 `#` 後面的名稱決定顯示哪一頁，沒有用路由套件。每頁用 `useLoad('/路徑')` 讀資料，用 `act()` 執行動作並顯示結果。所有請求都經過 `api.js`，它會自動帶上目前所在的帳本。畫面會先隱藏沒有權限的按鈕，但真正的檢查在後端。

## 5. 後端檔案對照

大部分資料夾的分工相同：`models.py` 是資料表，`router.py` 是 API 入口，其餘檔案是規則。

### `core/`：每個功能共用的底層

| 檔案 | 做什麼 |
| --- | --- |
| `auth.py`、`auth_router.py` | 密碼、登入狀態、存取權杖、使用者管理 |
| `signup.py`、`signup_router.py` | 自己註冊、註冊連結、Tailscale 登入與綁定、刪除自己的帳號 |
| `net.py` | 判斷請求真正從哪個位址來；只相信這台電腦上的代理 |
| `policy.py` | 一張表列出每個 API 需要什麼權限；沒列到的一律只限管理員 |
| `spaces.py`、`spaces_router.py` | 個人帳本與家庭帳本的界線、邀請、角色 |
| `rls.py` | 資料庫自己的防線：程式漏寫條件，也查不到別人的帳 |
| `quota.py` | 每個人的 AI 使用額度 |
| `metrics.py` | 給 Prometheus 讀的數字 |
| `alerts.py` | 把系統告警送到 Telegram |
| `backup.py` | 資料庫的加密備份、檢查、演練與還原 |
| `catchup.py` | 主機關機時錯過的排程，恢復後只補最近一次 |
| `embeddings.py` | 呼叫遠端 bge-m3，把文字轉成向量 |
| `process.py` | 啟動後不讓同一個容器裡的其他程式讀到自己的環境變數與記憶體（裡面有金鑰） |
| `api_keys.py` | Apple Pay 捷徑用的金鑰，只存雜湊值 |
| `users.py` | 忘記密碼時，從主機指令重設帳號 |
| `models.py` | 帳號、帳本成員等資料表 |

### `modules/`：各項功能
#### `ledger/` 記帳

| 檔案 | 做什麼 |
| --- | --- |
| `service.py` | 所有交易的共同入口 `ingest()`，手動、Apple Pay、Telegram 都走這裡 |
| `normalize.py` | 整理金額與商家名稱 |
| `dedupe.py` | 判斷是不是重複的一筆 |
| `classify.py` | 自動分類：先查記憶，再比相似商家，最後才問 AI |
| `quick_entry.py` | 把「午餐 120」這種一行文字變成交易，不用 AI |
| `reconcile.py` | 把帳單的每一行和帳上的交易配對，PDF、照片、CSV 共用 |
| `split.py` | 分帳、誰欠誰、還款 |
| `access.py` | 家人之間看得到哪些帳戶 |
| `settings.py` | 記帳與顧問的設定 |

#### `reminders/` 提醒

| 檔案 | 做什麼 |
| --- | --- |
| `service.py` | 算下一期、決定何時通知、標記已繳；每一期的每次通知只會送一次 |
| `words.py` | 把一句話變成日期、金額與重複方式，不用 AI |
| `reader.py` | 用家裡的模型讀帳單照片，圖片讀完就丟 |
| `bot.py` | Telegram 裡的對話、確認與按鈕 |
| `router.py`、`models.py` | 網站用的 API、資料表 |

#### `flows/` 籌碼流向

| 檔案 | 做什麼 |
| --- | --- |
| `calc.py` | 近 5 日、近 20 日、力道、連買連賣的算法，只有計算 |
| `service.py` | 從資料庫取數字、依產業分組、決定要補哪幾天 |
| `sources.py` | 讀證交所與櫃買中心的公告，日期或合計不對就整天不寫入 |
| `router.py`、`models.py` | 網站用的 API、每檔股票每天一列的資料表 |

#### `scan/` 拍發票與收據

| 檔案 | 做什麼 |
| --- | --- |
| `pictures.py` | 開照片、縮小、找出 QR code |
| `einvoice.py` | 解讀電子發票的兩個 QR code，不用 AI |
| `receipt.py` | 讀一般收據、檢查日期與加總、找出記過的發票 |
| `desk.py` | 等模型讀取時，照片只放在記憶體 |
| `bot.py` | Telegram 裡的確認與修改 |
| `router.py` | 網站上傳照片用的 API |

#### `statements/` 帳單 PDF 與照片

| 檔案 | 做什麼 |
| --- | --- |
| `pdf.py`、`pdf_child.py` | 在另一個程序打開 PDF，限制大小、頁數、時間與記憶體 |
| `layout.py` | 依文字的位置讀出明細，並核對加總，不用 AI |
| `sheet.py` | 把掃描頁或照片轉正、切段 |
| `reading.py` | 決定用規則還是用家裡的模型讀 |
| `passwords.py` | 帳單密碼的加密保存 |
| `filing.py` | 判斷是哪張卡、匯入、更新繳款提醒 |
| `bot.py`、`router.py` | Telegram 的對話、網站用的 API |

#### `prompts/` Prompt 的版本與試跑

| 檔案 | 做什麼 |
| --- | --- |
| `catalogue.py` | 列出每一個 prompt：用在哪裡、預設文字、固定規則、能不能改 |
| `service.py` | 目前用哪一版；草稿、啟用、回到舊版、恢復預設 |
| `trial.py` | 使用中的版本和草稿回答同一個問題，並排比較 |
| `progress.py` | 試跑做到哪一步、取消 |
| `router.py`、`models.py` | 網站用的 API、每一版文字的資料表 |

#### `compose/` 研究流程的編排

| 檔案 | 做什麼 |
| --- | --- |
| `layout.py` | 流程有哪些層與步驟、專用設定，以及哪些排法不允許 |
| `service.py` | 流程的草稿、啟用與舊版；新增、刪除流程 |
| `checks.py` | 啟用前估算來不來得及、次數夠不夠 |
| `roles.py`、`templates.py` | 自己建立的角色、可以套用的範本 |
| `sheet.py` | 把一個角色的所有設定整理成一份，並說明修改會影響哪些流程 |
| `data.py` | 角色可以讀的八種資料 |
| `questions.py` | 每個 AI 步驟要問模型什麼，正式執行和試跑共用 |
| `run.py`、`trial.py` | 正式執行一個角色、試跑一個步驟或整個流程 |
| `router.py`、`models.py` | 網站用的 API、角色與流程版本的資料表 |

#### `wealth/`、`market/`、`external_mcp/`

| 檔案 | 做什麼 |
| --- | --- |
| `wealth/queries.py` | 淨資產、花費、預算的查詢，畫面、AI 顧問和 MCP 共用同一份 |
| `wealth/fx.py` | 台銀匯率與換算 |
| `wealth/advisor.py` | AI 財務顧問：AI 只能選用固定的查詢工具，不能自己寫 SQL |
| `market/rag.py` | 把公告和新聞切段、建索引、回答問題 |
| `external_mcp/client.py` | 連接外部 MCP 服務，檢查網址並控管可用的工具 |
| `jobs.py` | 以上模組的背景工作與定時維護 |

### `app/` 根目錄：股票研究與共用流程

這些是最早寫的程式，所以直接放在 `app/` 底下，沒有另外分資料夾。

| 用途 | 檔案 |
| --- | --- |
| 抓資料 | `connectors.py`（下載與限速）、`extended_sources.py`（整個市場股價、三大法人、公司資料的格式）、`history.py`（補歷史股價）、`manual_refresh.py`（手動整理） |
| 存取股價 | `data.py`（日線、週月線、技術指標）、`market.py`（即時報價入口）、`market_clock.py`（美股收盤換算台灣時間） |
| 產業與法人 | `sector_analysis.py`（各產業漲跌與三大法人估算） |
| 策略 | `strategy_schema.py`（規則格式）、`strategy_engine.py`（計算因子）、`strategy_service.py`（選股）、`strategy_performance.py`（事後成績）、`strategy_api.py`（API） |
| 回測 | `engine.py`（收盤出訊號、隔天開盤成交，含手續費與滑價） |
| 報告 | `workflows.py`（產生報告、發送、處理各種工作）、`report_charts.py`（圖片）、`strategy_reports.py`、`research_context.py`（自選股與產業對照） |
| 排程與工作 | `scheduler.py`、`agent_schedule.py`（把一次執行拆成工作單）、`flow_steps.py`（內建的步驟、把結果交給下一步）、`step_output.py`（共同的 JSON 格式）、`research_runs.py` 與 `research_api.py`（流程總覽與執行紀錄，以及它的 API）、`run_notices.py`（把每次排程的結果送到告警 bot）、`worker.py`、`batch.py` |
| AI | `llm.py`（四種供應商的呼叫）、`evidence.py`（證據放不下時留哪些）、`llm_routing.py`（雲端或本機、失敗換誰）、`model_catalog.py`（讀模型清單）、`runtime.py`（總開關） |
| MCP | `mcp_server.py`（把唯讀查詢開放給 Claude 等工具，見第 10 節） |
| Telegram | `telegram.py`（發送）、`telegram_listener.py`（接收）、`telegram_chat.py`（記帳與查詢指令）、`telegram_setup.py`（一人一個 bot 的開通）、`telegram_api.py`（設定頁） |
| 基礎 | `main.py`、`config.py`（讀 `.env`）、`db.py`（資料庫連線）、`models.py`（股票資料表）、`schemas.py`（檢查輸入格式）、`credentials.py`（金鑰加密） |
| 維護 | `retention.py`（清舊新聞）、`storage.py`（容量）、`seed.py`（預設資料）、`source_guide.py`（免費金鑰提示）、`testing.py`（測試用資料庫） |

## 6. 前端檔案對照

前端沒有使用路由套件。`site.js` 列出所有頁面、需要的權限與舊網址，`main.jsx` 依網址 `#` 後面的名稱決定顯示哪一頁。外觀與版面的規則見[介面設計規格](design.md)。

| 檔案 | 做什麼 |
| --- | --- |
| `main.jsx` | 進入點：登入狀態、目前在哪一頁與哪本帳 |
| `site.js` | 網站地圖：六個入口、每頁的網址與權限、舊網址轉到哪裡 |
| `shell.jsx` | 外框：側邊欄、手機頂列與底列、「更多」、分頁列、帳本切換 |
| `api.js` | 呼叫後端的唯一出口，會自動帶上目前的帳本 |
| `components.jsx` | 共用按鈕、面板、表格、視窗與確認、K 線圖 |
| `styles.css`、`theme.js` | 全站的顏色與版面、跟隨系統或固定淺色深色 |
| `home-page.jsx` | 總資產總覽：淨值與走勢、待辦、本月收支、台股與持股、最近交易、帳戶 |
| `ledger-pages.jsx` | 記帳總覽、待審核、對帳、AI 顧問 |
| `ledger-settings-page.jsx` | 記帳設定：帳戶、分類與預算、持股、記帳用的 AI、商家記憶、Apple Pay 金鑰 |
| `money.jsx` | 金額、帳戶與預算在各頁共用的寫法與長條 |
| `quick-entry.jsx`、`offline.js` | 數字鍵盤記帳、沒有網路時的暫存與補送 |
| `receipt.jsx` | 記帳視窗裡的拍照按鈕，以及讀到的內容 |
| `statement.jsx` | 帳單對帳頁：選檔、輸入密碼、逐行確認 |
| `spending-charts.jsx` | 消費月曆與分類圓餅圖 |
| `family-page.jsx`、`split-panel.jsx` | 家庭共享、分帳 |
| `reminders-page.jsx` | 提醒頁；總覽的待辦也用它的「7 天內到期」 |
| `research-pages.jsx` | 研究總覽、個股研究、選股票的選單、即時五檔 |
| `strategy-pages.jsx` | 策略管理、條件選股、策略成績單 |
| `practice-pages.jsx` | 不用真錢的三頁：策略回測、模擬帳戶、條件監控 |
| `reports-page.jsx` | 研究報告 |
| `flows-page.jsx` | 籌碼流向頁，以及個股頁的「籌碼」區 |
| `ai-flows-page.jsx`、`ai-times.jsx` | 流程清單、名稱與時間、新增流程 |
| `ai-editor.jsx`、`ai-block.jsx`、`ai-layout.js` | 編排頁（打開時才下載）、方塊的設定、方塊可以放在哪裡的規則 |
| `ai-roles-page.jsx`、`ai-role-form.jsx`、`ai-prompt.jsx` | 角色頁、新增角色、prompt 的草稿、試跑與啟用 |
| `ai-logs-page.jsx`、`ai-settings-page.jsx`、`ai-parts.jsx` | 執行紀錄、暫停與補跑、四頁共用的小元件 |
| `settings-pages.jsx`、`routing-fields.jsx` | 資料來源、模型、背景工作、選模型的欄位 |
| `mcp-page.jsx`、`storage-page.jsx`、`backup-panel.jsx`、`retention-form.jsx` | 外部 MCP、資料庫大小、備份、保存期限 |
| `account-pages.jsx`、`install-app.jsx` | 登入與使用者管理、安裝到手機 |
| `telegram-page.jsx`、`telegram-bots-page.jsx`、`telegram-connect.jsx` | 個人的 Telegram 設定、管理員的開通與告警 bot、連接步驟 |
| `signup-pages.jsx` | 註冊、Tailscale 登入與綁定、刪除帳號、管理員的註冊設定 |

`check-names.mjs` 在建置前檢查每個檔案，用到沒有定義的名稱就停止建置；這種錯誤打包時不會出現，要打開那一頁才會壞。

`public/manifest.webmanifest` 決定裝到手機後的名稱、圖示與顏色。`public/sw.js` 只把程式本身存在手機，不存任何帳務回應。

## 7. 資料庫

所有資料都在同一個 PostgreSQL，共 71 張表，分成四區。每一次變更都是 `backend/migrations/versions/` 裡的一個檔案，目前 20 個，啟動時自動補上還沒執行的。

| 區域 | 表數 | 存什麼 | 定義在哪裡 |
| --- | :-: | --- | --- |
| `public` | 39 | 行情、財報、新聞、策略、回測、報告、排程、流程、角色、prompt、工作單、模型設定 | `app/models.py`、`modules/market/models.py`、`modules/flows/models.py`、`modules/prompts/models.py`、`modules/compose/models.py` |
| `core` | 12 | 帳號、登入、註冊連結、Tailscale 綁定、權杖、帳本成員、外部 MCP | `core/models.py` |
| `ledger` | 16 | 帳戶、分類、交易、對帳、分帳、還款、商家記憶、提醒 | `modules/ledger/models.py`、`modules/reminders/models.py` |
| `wealth` | 4 | 持股、匯率、每日淨值、顧問問答 | `modules/wealth/models.py` |

研究流程最常查的幾張表：

| 資料表 | 內容 |
| --- | --- |
| `schedules`、`workflow_events`、`agents` | 時間、流程、角色的設定 |
| `flow_versions`、`research_roles`、`prompt_versions` | 流程的編排、自己建立的角色、prompt 的每一版 |
| `run_step_results` | 每次執行、每個步驟交出的結果 |
| `jobs` | 每張工作單的狀態、時間、錯誤、結果與相依關係 |
| `trading_days` | 哪一天開市 |
| `data_sources` | 41 個來源的設定與最近一次同步結果 |
| `fact_versions` | 新聞、公告、財報等資料的每個版本，附來源和取得時間 |
| `daily_bars` | 每檔股票每天一根日線 |
| `reports`、`notification_outbox` | 報告內容、寄送狀態 |
| `llm_providers`、`llm_usage` | 模型設定、每次呼叫的結果與費用 |

保存期限：日線、財報、法人、記帳、淨值和回測永久保存；新聞摘要 180 天；事件整理 30 天；報告 365 天；選股快照 90 天；策略訊號 730 天。可在「資料庫與保存」調整。

資料來源的完整清單見 [資料來源](data-sources.md)，容量估算見 [儲存容量](storage-capacity.md)。

## 8. AI 角色、模型與 prompt

A1–A11 是系統裡的**工作角色**，大部分是一般程式，不是 AI。真正呼叫模型的是 A3、A6、A9、A10、A11，以及管理員自己建立的研究角色（代碼 `R` 開頭）。

所有 prompt 集中在 `modules/prompts/catalogue.py`。每一個分成兩段：

- **可以修改的部分**：任務與語氣，最多 1,500 字，管理員可以存成新版本。
- **固定規則**：輸出格式、引用證據、不得自己寫數字，由系統加在後面，不能修改。

| Prompt | 角色 | 什麼時候執行 | 可以修改 |
| --- | --- | --- | :-: |
| 事件整理 | A3 | 研究流程 | ✓，也可以只改某個流程 |
| 綜合研判 | A6 | 研究流程 | ✓，也可以只改某個流程 |
| 自己建立的角色 | `R…` | 研究流程 | ✓，也可以只改某個流程 |
| 策略草稿 | A6 | 用一句話描述策略時 | ✓ |
| 記帳分類 | A9 | 有一筆交易不知道分類時 | ✓ |
| 顧問回答 | A10 | 使用者提問時 | ✓ |
| 公告與新聞問答 | A10 | 使用者搜尋並提問時 | ✓ |
| 顧問選工具 | A10 | 使用者提問的第一步 | 只能查看 |
| 帳單照片、提醒句子 | A11 | 使用者傳照片或句子時 | 只能查看 |
| 收據照片、信用卡帳單 | A11 | 拍收據、匯入帳單時 | 只能查看 |

只能查看的那幾個，文字和程式讀取的欄位一一對應，改了會讀錯；原文分別在 `wealth/advisor.py`、`reminders/reader.py`、`scan/receipt.py`、`statements/reading.py`。

**版本**：草稿 → 使用中 → 舊版。某個流程專用的優先，其次是共用的，最後才是預設文字。草稿通過試跑才能直接啟用；沒有試跑或沒有通過時，要管理員另外確認。舊版可以重新啟用。內建的 prompt 可以恢復預設；自己建立的角色沒有預設，只有歷史版本。

改 prompt 不會放寬檢查：格式、引用和用字規則由 `llm.py` 的程式把關。

模型的限制有三層：每個模型的 24 小時次數、每個角色的 24 小時次數、每個人的額度。付費模型另外受每日和每月預算限制，預算預設是 0，等於不能付費呼叫。

### 地端模型的位置

`.env` 的 `OLLAMA_BASE_URL` 是家裡 Ollama 的完整網址，設定後所有 Ollama 模型都用這個位址，網站上會顯示「由環境管理」。留空時使用各模型在網站上填的位址。Gemini、OpenAI、Claude 不受影響。

- Ollama 在另一台機器時，那台要對區網開放連接埠。容器裡的 `127.0.0.1` 是容器自己，不是主機。
- 改了 `.env` 要重新建立容器才會生效，只 `restart` 沒有用：

```bash
podman compose up -d --force-recreate api worker-data worker-research worker-backtest worker-monitor worker-ledger scheduler
```

模型路由見 [模型路由](model-routing.md)，新增供應商見 [模型轉接](llm-adapters.md)，向量服務見 [Embedding 服務](embedding-server.md)。

## 9. 權限與安全

| 帳號角色 | 可以做的事 |
| --- | --- |
| 系統管理員 | 全部功能，加上帳號、模型、來源與研究流程 |
| 一般使用者 | 自己的記帳、淨值、研究、AI 與 Telegram |
| 只能查看 | 只能看，不能記帳、改自選股或使用 AI |

系統管理員也看不到別人的帳本、自選股與顧問問答。存取別人的資料一律回覆「不存在」。

| 項目 | 做法 |
| --- | --- |
| 密碼 | 10–128 字元，以 scrypt 雜湊保存 |
| 登入時效 | 12 小時；保持登入為 30 天，閒置 7 天失效 |
| 防止猜密碼 | 同一帳號錯 5 次鎖 15 分鐘；同一位址 15 分鐘內錯 20 次暫停登入 |
| 跨站請求 | 會修改資料的請求必須帶 `X-Requested-With: wos` |
| API Key、bot Token、帳單 PDF 密碼 | 以 Fernet 加密存進資料庫，主金鑰在 `.env` |
| 存取權杖、Apple Pay 金鑰 | 只存雜湊值，只顯示一次，可隨時撤銷 |
| 資料庫連線 | 角色 `wos_app` 不能改資料表，也不能關閉列級權限 |
| 照片與 PDF | 只送家裡的模型，讀完就丟 |

這個設計防不了兩件事：系統管理員可以重設別人的密碼再登入（會留下紀錄）；能登入主機的人看得到所有資料。

詳細規則見 [登入與權杖](auth.md)、[權限與共用帳本](permissions-and-sharing.md)。

## 10. API 與外部介面

後端有 213 個路徑、264 個操作，統一放在 `/api/v1`。系統執行時，完整且可試用的清單在 http://127.0.0.1:8008/docs。

| 路徑開頭 | 功能 |
| --- | --- |
| `/auth`、`/me` | 登入、帳號、權杖、個人 Telegram |
| `/spaces` | 共用帳本、成員、邀請 |
| `/ledger`、`/reminders` | 帳戶、交易、對帳、分帳、提醒 |
| `/wealth` | 淨值、持股、顧問 |
| `/instruments`、`/market` | 股票、K 線、報價、公告搜尋 |
| `/strategies`、`/screening-runs`、`/backtests` | 策略、選股、回測 |
| `/reports`、`/jobs` | 報告與背景工作 |
| `/research-flows`、`/research-roles`、`/research-trials` | 研究流程的編排、角色、試跑 |
| `/research-runs` | 流程總覽與每次執行的紀錄 |
| `/prompts` | Prompt 的版本與試跑 |
| `/schedules`、`/workflow-events`、`/agents`、`/sources`、`/llm`、`/system` | 系統管理 |
| `/webhooks` | Apple Pay 付款 |

| 介面 | 方式 | 驗證 |
| --- | --- | --- |
| 網頁 | 瀏覽器 cookie | 帳號密碼或 Tailscale |
| 腳本 | `Authorization: Bearer wpat_…` | 在「帳號與登入 → 存取權杖」建立 |
| Apple Pay | `POST /api/v1/webhooks/apple-pay` | `X-API-Key: wos_…` |
| 即時報價寫入 | `POST /api/v1/market/quotes` | `X-Feed-Token` |
| 即時報價推送 | WebSocket `/api/v1/ws/market` | cookie 或權杖 |
| Telegram | 系統主動向 Telegram 取訊息 | bot Token |
| 外部 AI 工具（選用） | MCP，連接埠 8090，17 個工具 | 存取權杖 |

記帳與淨值的 API 加上 `?space=<帳本 id>` 就會使用共用帳本，沒加就是個人帳本。

**即時股價與五檔**：接收與顯示的介面已經完成，但**沒有接任何即時來源**，所以真實股票會顯示等待，DEMO 商品顯示示範重播。接上來源前要先確認授權、延遲和數量單位，格式見 [行情接入](market-feed.md)。

## 11. 監控、打包與部署

| 位置 | 做什麼 |
| --- | --- |
| 各資料夾的 `Dockerfile` | 那個服務的映像檔做法 |
| `frontend/nginx/proxy.conf` | Nginx：`/api/` 轉給後端，其他回傳網頁；Tailscale 身分只在登入時放行 |
| `gateway/nginx.conf` | 對外只開放 Apple Pay 記帳的兩個網址 |
| `monitoring/prometheus/` | 收集哪些數字、什麼情況要告警 |
| `monitoring/grafana/build_dashboards.py` | 打包時在容器裡產生監控圖表 |
| `browser-tests/` | 家庭共用帳本、離線記帳、每頁外觀、研究頁的操作、註冊與登入、拍照記帳、帳單匯入的瀏覽器測試 |
| `scripts/configure.sh` | 從 `config/*.env.example` 建立設定檔並補齊隨機密碼與金鑰 |
| `scripts/test.sh`、`scripts/test-ui.sh` | 執行後端測試、瀏覽器測試 |
| `scripts/test-proxy.sh` | 確認沒有人能假冒 Tailscale 身分或來源位址 |
| `scripts/test-local.sh` | 確認試用的網站拿不到正式版的密碼與金鑰，也不會寄送訊息 |
| `scripts/deploy.py` | 自動更新：先備份，失敗就退回上一版；也能用備份還原 |
| `scripts/release.py` | 按「部署到主機」時執行：確認版本可以用，再把 `latest` 指過去 |
| `scripts/local.sh`、`scripts/local/` | 在 Mac 上啟動試用的網站，見 [在 Mac 上試用](local-dev.md) |
| `scripts/export.sh` | 搬到另一台主機時打包資料 |
| `scripts/windows/` | Windows Server 的安裝腳本 |
| `.github/workflows/ci.yml` | 開 PR 時自動測試，合併後打包 |
| `.github/workflows/deploy.yml` | 「部署到主機」按鈕 |

**監控**：api、scheduler 和 worker 各自提供一頁數字，Prometheus 每 15 秒來讀一次，並依 `rules.yml` 判斷要不要告警；scheduler 再把告警送到系統管理員的 Telegram。Grafana 只負責把 Prometheus 的數字畫成圖。見 [監控](observability.md)。

**部署**：

1. 功能分支開 PR 到 `dev`，GitHub 執行後端測試、前端建置與瀏覽器測試。合併後，Mac 上的 dev 會自動更新，可以先試用。
2. 開 PR 把 `dev` 合併到 `main`，由使用者同意。GitHub 產生新的容器映像，這時主機還不會更新。
3. 使用者在 GitHub 按「部署到主機」，選定要上線的版本。
4. 正式主機每 5 分鐘檢查一次。有選定的新版時先備份資料庫，再更新並檢查是否正常；失敗就換回上一版，新增的資料會保留。

正式版在 Windows 主機上，開發用的 Mac 不執行它。步驟見 [部署](deploy.md)、[Windows Server](windows-server.md)、[GitHub 檢查](github-actions.md)、[備份與還原](backup.md)。

## 12. 開發與測試

測試都在容器裡執行，測的是目前的原始碼，電腦不用安裝 Python 或 Node。它們使用自己的臨時資料庫，不影響執行中的系統。

```bash
sh scripts/test.sh                      # 全部：部署腳本＋後端
sh scripts/test.sh tests/test_auth.py   # 只跑指定的後端測試，可加 --cov=app 看覆蓋率

podman compose build api web            # 瀏覽器測試前先打包
sh scripts/test-ui.sh                   # 用真的瀏覽器操作整個網站

podman compose --profile funnel build web webhook-gateway
sh scripts/test-proxy.sh                # 確認 nginx 沒有讓人假冒身分
```

後端測試不能連外，向量用假資料代替。Podman 虛擬機不大，一次只跑一種測試。

改完程式後，在 `http://localhost:8288` 試用。它有自己的資料庫，不影響正式版：

```bash
sh scripts/local.sh feature up
```

合併到 `dev` 之後，Mac 上的 `http://localhost:8188` 會自動更新，用的是正式資料的副本。兩者的差別見 [在 Mac 上試用](local-dev.md)。

幾個約定：

- 資料表只新增、不刪改，舊版程式才能繼續讀，部署失敗才退得回去。
- 新的 API 一定要在 `core/policy.py` 登記權限，測試會檢查。
- `.env`、金鑰、備份檔不進 Git；不要把金鑰放進 `VITE_*`，那會打包到瀏覽器。

## 13. 想改什麼，先看哪裡

| 想改的東西 | 先看 |
| --- | --- |
| 顏色、圓角、字級 | `frontend/src/styles.css`，淺色與深色各一組，網頁、手機和圖表都讀這裡 |
| 研究流程的步驟或報告 | `flow_steps.py`（內建的步驟）、`agent_schedule.py`（怎麼展開）、`workflows.py`（每一步做什麼）、`seed.py`（預設值） |
| 角色可以多讀一種資料 | `modules/compose/data.py` |
| AI 的 prompt | 可以修改的不用改程式，見 [第 8 節](#8-ai-角色模型與-prompt)；預設文字與固定規則在 `modules/prompts/catalogue.py` |
| 選單多一頁 | `site.js` 加網址與權限，`main.jsx` 的 `VIEW` 對到頁面檔 |
| 多一個 API | 對應模組的 `router.py`，並在 `core/policy.py` 登記權限 |
| 多一個資料來源 | `seed.py` 加來源，`connectors.py` 或 `extended_sources.py` 加格式 |
| 籌碼計算 | `modules/flows/calc.py`；選股因子則是 `strategy_engine.py` |
| Telegram 指令 | `telegram_chat.py` |
| 提醒的句子怎麼解讀 | `modules/reminders/words.py` |
| 某家銀行的帳單 PDF 讀錯 | `modules/statements/layout.py` |
| 誰可以註冊、怎麼登入 | `core/signup.py` |
| 多一張資料表 | 模組的 `models.py`，再加一個 `migrations` 檔 |
| 告警條件 | `monitoring/prometheus/rules.yml` |

### 容易搞混的名稱

- **`ledger` 與 `cash_ledger`**：前者是真的記帳，後者是模擬交易的現金紀錄。
- **`app/market.py` 與 `modules/market/`**：前者收即時報價，後者搜尋公告與新聞。
- **`strategy_engine.py` 與 `engine.py`**：前者算選股因子，後者跑回測。
- **`__init__.py`**：空檔案，只是告訴 Python 這個資料夾可以被引用。
- **`_` 開頭的函式**：只給同一個檔案內部使用。
