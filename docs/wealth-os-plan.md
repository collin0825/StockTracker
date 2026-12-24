# Personal Wealth OS 執行規劃

依據《Personal Wealth OS 規格計劃書》，對照 2026-12-24 的程式現況（commit `e1040eb`）整理。規格書是目標，本文件寫的是**怎麼從現在的程式碼走到那裡**，以及哪些規格要先修正。

> **進度（2026-12-24）：Phase 0～3 已實作並在本機 Podman 全套驗收**，Phase 4 未開始。對應文件：[記帳](ledger.md)、[Apple Pay 捷徑](apple-pay-shortcut.md)、[MCP](mcp.md)、[監控](observability.md)、[Embedding server](embedding-server.md)。
>
> 與原規劃不同之處：
> - PostgreSQL 映像改用 `pgvector/pgvector:1.0.0-pg18-trixie`（PG 18.7）。`0.8.x-pg18` 的標籤是 18.2／18.4，比原本的 18.6 舊。新 volume 叫 `database-vector`，dump／restore 後 32 張表的筆數完全一致。舊 volume `twstock-research_database` 仍保留。
> - 向量門檻改為 **0.85**（實測校正，見 [ledger.md](ledger.md)）。
> - Embedding 中斷時**不重試卡住交易**，直接跳過向量階段改走 LLM 或待確認；缺少的向量由排程每 10 分鐘補上。
> - 「WebSocket 略過驗證」是誤判：`/ws` 在第一則訊息就驗 `APP_TOKEN`。
> - 「`APP_TOKEN` 未設時拒絕非 loopback 綁定」沒有實作。目前所有埠都只綁 `127.0.0.1`，Funnel 只經過 `webhook-gateway`（只放行兩個 webhook 路徑，並清掉 Authorization 標頭）。**要用 `tailscale serve` 開放 8088／8008 之前，必須先設定 `APP_TOKEN`。**
> - 帳單對帳用標準庫 `SequenceMatcher` 加包含加分，沒有新增 `rapidfuzz` 相依。
> - 實盤持倉：手動輸入（`wealth.holdings`），券商 CSV 匯入尚未做。
> - **多使用者已實作**（原列在 Phase 4 之後）：`core` schema 存放帳號、session、存取權杖與登入紀錄；自選股、策略、回測、模擬帳戶、監控、筆記、記帳與淨值都依 `user_id` 隔離。詳見 [auth.md](auth.md)。
> - **權限範圍、個人 AI 額度、多幣別與自動部署已實作**（2026-12-24）。設計見 [細粒度權限與家庭共享架構](permissions-and-sharing.md) 與 [自動部署](deploy.md)；接下來做什麼見 [下一個里程碑](next-milestone.md)。

---

## 0. 規格書與現況的差異（開工前先定案）

| 項目 | 規格書寫法 | 現況 | 建議 |
| --- | --- | --- | --- |
| PostgreSQL 版本 | `pgvector/pgvector:pg16` | `postgres:18-alpine`，named volume `database` | **不能降回 16**：PG18 的資料目錄無法用 16 開啟。改用 `pgvector/pgvector:pg18`（建議鎖 `0.8.x-pg18`）。 |
| 映像基底 | — | alpine（musl） | pgvector 官方映像是 Debian（glibc）。**musl→glibc 定序（collation）不同，直接沿用 volume 會讓文字索引失效**。採 `pg_dump` → 新 volume → `pg_restore`；或自建 `FROM postgres:18-alpine` 並編譯 pgvector 以沿用 volume。建議前者，順便演練備份還原。 |
| Python | 3.12 | 3.13（Containerfile 與 CI） | 維持 3.13，規格書改寫。 |
| Node | 22 | 24 | 維持 24。 |
| 測試 | 「遷移至標準 pytest」 | 已用 pytest，`app.testing` 自動建立 `twstock_test` | Phase 1 這項已大致完成，只補 `pytest-cov` 與模組化 fixtures。 |
| 遷移目錄 | `backend/alembic/` | `backend/migrations/` | 沿用現有目錄，不搬移。 |
| 目錄結構 | `app/core|modules/*` | 扁平 `app/*.py`（約 4,500 行） | 不做大搬家。新模組直接建在 `app/modules/ledger`、`app/modules/wealth`；既有檔案視為 `market`，之後再逐檔移入（見 §2）。 |
| Schema 切分 | `core` / `market` / `ledger` | 所有表在 `public` | 既有表**先留在 `public`**（等同 market）；新表放 `ledger`、`wealth` schema。`ALTER TABLE ... SET SCHEMA` 列為選做，不放在關鍵路徑上。 |
| 名稱衝突 | `ledger` 模組 | 已有 `cash_ledger` 表（模擬帳戶現金） | 新記帳表一律放在 `ledger.` schema 下，避免與 `public.cash_ledger` 混淆；文件註明兩者語意不同。 |
| Embedding | `vector(768)` | LLM adapter 沒有 embedding 介面 | **已定案（2026-12-24）：`bge-m3`，`vector(1024)`，架在遠端 server，不放進本機 compose。** 規格書內所有 `vector(768)` 改為 `vector(1024)`。實作方式見 §2.1。 |
| 認證 | 多使用者、`X-API-Key` | 已實作帳號登入（scrypt、HttpOnly session cookie、CSRF 標頭、鎖定、稽核、個人存取權杖）；`APP_TOKEN` 只保留給機器使用 | Webhook 金鑰綁定個人帳號；資料依 `user_id` 隔離，見 [auth.md](auth.md)。 |

---

## 1. 範圍取捨

以單人開發來看，8～10 週要做完四個 Phase 很緊。建議把範圍切成三層：

- **MVP（必做）**：pgvector 升級、Prometheus/Grafana、ledger schema、Apple Pay Webhook + 去重、兩段式分類、待審核清單、總淨值儀表板。
- **第二波**：信用卡帳單對帳、台股財報／新聞 RAG、跨模組 AI 問答。
- **延後**：多租戶、Helm／K8s、開源發布。資料表從第一天就加 `user_id`，但 RLS、註冊、計費之類的功能先不做。

跨模組 AI 問答建議**不用自由 Text-to-SQL**，改用一組固定的唯讀查詢函式（例如 `spending_by_category(period)`、`portfolio_value(date)`、`quote(symbol)`）讓 LLM 以 tool calling 呼叫。財務資料不適合讓模型自己生 SQL；而且這組函式可以直接包成 MCP Server（見 §4.1），一份程式兩種用法。

---

## 2. 架構落地方式

```text
backend/app/
├── (既有扁平檔案)              # 現階段即 market 模組，不搬
├── core/                       # 新增：metrics.py、embeddings.py、api_keys.py
├── modules/
│   ├── ledger/
│   │   ├── router.py           # /api/v1/ledger/*、/api/v1/webhooks/apple-pay
│   │   ├── models.py           # ledger schema ORM
│   │   ├── normalize.py        # 金額清洗、商家名稱正規化（純函式，好測）
│   │   ├── dedupe.py
│   │   ├── classify.py         # 規則 → 向量 → LLM
│   │   └── reconcile.py
│   └── wealth/
│       ├── router.py           # 淨值、AI 問答
│       └── queries.py          # 固定查詢函式（同時給 LLM tool 與 MCP 使用）
└── mcp_server.py               # Phase 3：對外的 MCP 介面
```

- **Worker**：`worker.py` 的 `--queue` choices 加入 `ledger`，compose 新增 `worker-ledger`。沿用既有 `jobs` 表與 `SKIP LOCKED`，不另外引入 Redis/Celery。
- **Router 掛載**：比照 `strategy_api.router`，於 `main.py` `include_router`。
- **Webhook 不走全域 `auth`**：`FastAPI(dependencies=[Depends(auth)])` 是全域的，Webhook router 要另外建 app 掛載，或在 `auth` 裡依路徑白名單放行並改驗 `X-API-Key`。

### 2.1 Embedding 服務（bge-m3 @ 遠端 server）

- **部署位置**：bge-m3 跑在獨立 server（Ollama、TEI 或 vLLM 皆可），本機 compose **不新增**任何 embedding 容器。後端只當 client。
- **介面**：`core/embeddings.py` 呼叫 **OpenAI 相容的 `POST /v1/embeddings`**。Ollama、Hugging Face TEI、vLLM 都支援這個介面，server 端換軟體時後端不用改。
- **設定**（只放在不進版控的 `.env`，比照 `OLLAMA_BASE_URL` 的做法）：

  ```dotenv
  EMBEDDING_BASE_URL=http://<server 的 Tailscale/LAN 位址>:11434   # 未設時退回 OLLAMA_BASE_URL
  EMBEDDING_MODEL=bge-m3
  EMBEDDING_DIM=1024
  EMBEDDING_API_KEY=            # server 前面有加驗證時才填
  EMBEDDING_TIMEOUT_SECONDS=10
  ```

  主機要經過既有的 `validate_endpoint` 檢查：不允許帳密與查詢參數；非 Tailscale/LAN 位址必須是 HTTPS 並列入白名單。
- **啟動檢查**：worker 啟動時先送一筆測試字串，確認回傳長度等於 `EMBEDDING_DIM`，不符就拒絕處理 ledger 工作。這可以避免 server 端換了模型、寫進錯誤維度的向量。
- **資料欄位**：`merchant_memory` 與 `document_chunks` 加 `embedding_model text` 欄位，記錄是哪個模型產生的。日後換模型可以逐筆重算，不用整表重建。
- **HNSW**：`vector(1024)` 在 pgvector 的 HNSW 上限（2,000 維）以內，用 `vector_cosine_ops`。資料量小（商家數千筆），`m=16, ef_construction=64` 預設值即可。
- **Server 掛掉時**：
  - Webhook 不受影響，因為它本來就不呼叫 embedding。
  - 第 0 段精確比對照常運作。
  - 分類直接跳過向量階段，改走 LLM 或標 `needs_review`，不讓交易卡在 `pending`。缺向量的商家記憶與 RAG chunk 由排程每 10 分鐘補上（實作決定，取代原本的指數退避重試）。
  - 加上 `embedding_request_duration_seconds` 與 `embedding_errors_total` 兩個指標，Grafana 設告警。
- **RAG 切片**：bge-m3 可吃 8,192 tokens，但檢索品質以 500～800 tokens 切片、重疊約 80 tokens 較穩。只用 dense 向量，不使用 bge-m3 的 sparse/ColBERT 輸出（Ollama 也不提供）。
- **網路**：本機到 server 走 Tailscale，server 的 embedding port 不對公網開放。

---

## 3. 分階段工作拆解

### Phase 0：準備（0.5 週）

- [x] 確認上方 §0 的其餘決策（PG18、Funnel 或 Tailscale 模式）；embedding 已定為 bge-m3／1024 維。
- [x] 完整 `pg_dump` 備份並演練還原到新 volume（Phase 1 的升級靠這一步）。
- [x] ~~修 WebSocket 驗證漏洞~~（原本就有驗證）；`APP_TOKEN` 綁定檢查未做，改以所有埠只綁 loopback 加上 webhook-gateway 處理。
- [x] 在 server 部署 bge-m3（例如 `ollama pull bge-m3`），確認可從本機容器經 Tailscale 連到 `/v1/embeddings`，回傳 1024 維；量測單筆與批次（32 筆）延遲。
- [x] `.env.example` 加入 `EMBEDDING_*` 欄位（值留空），`config.py` 加對應設定。

### Phase 1：基礎設施與監控（第 1～2 週）

- [x] compose：`postgres` 改 `pgvector/pgvector:1.0.0-pg18-trixie`，新 volume `database-vector`，以 dump/restore 搬資料；舊 volume 保留兩週。
- [x] Alembic migration：`CREATE EXTENSION vector`、`CREATE SCHEMA ledger, wealth`。
- [x] `core/metrics.py`：`prometheus-client`，API 加 `/metrics`（只綁內網）；worker 另開 metrics port，或寫入 Pushgateway。建議各 worker 開 `:9100`。
- [x] 指標埋點：HTTP 延遲直方圖、`jobs` 佇列深度（scheduler 定期 `SELECT count(*) GROUP BY queue,status`）、LLM token／耗時／費用（從既有 `llm_usage` 寫入點順手加）、39 個來源同步狀態。
- [x] `deploy/prometheus.yml`、`deploy/grafana/provisioning/{datasources,dashboards}`，Dashboard JSON 進版控。
- [x] CI：加 `pytest --cov`、Postgres service 改 pgvector 映像；tag 觸發 `docker buildx --platform linux/amd64,linux/arm64` 推 GHCR。
- **驗收**：既有資料筆數 dump 前後一致；Grafana 開機即有三張儀表板；CI 綠燈。

### Phase 2：記帳核心與 Apple Pay（第 3～5 週）

**資料表（`ledger` schema，全部帶 `user_id`）**

- `accounts`（bank / credit_card / cash，`NUMERIC(14,2)`、幣別）
- `categories`（樹狀、`monthly_budget`）
- `transactions`（`amount NUMERIC`、`merchant_raw`、`merchant_norm`、`occurred_at`、`source` = applepay|import|manual、`dedupe_hash`、`category_id`、`ai_confidence`、`classify_source`、`status` = pending|classified|needs_review、`is_reconciled`、`raw_payload JSONB`）
- `merchant_memory`（`merchant_norm`、`embedding vector(1024)`、`embedding_model`、`category_id`、`hits`，HNSW `vector_cosine_ops`）
- `webhook_keys`（`key_hash` SHA-256、`last_used_at`、`revoked_at`）

**Webhook（目標 < 150ms）**

1. 驗 `X-API-Key` → 2. 清洗金額（`NT$1,234`、`$1,234.00`、全形數字 → `Decimal`）→ 3. 去重 → 4. `INSERT transaction` + `INSERT job(queue='ledger')` 同一個 transaction → 5. 回 `202`。不在請求中呼叫 LLM 或 embedding。

**去重注意**：單純用 `floor(時間/120s)` 當指紋會在分桶邊界漏判（01:59 與 02:01 落在不同桶）。改成：`dedupe_hash = sha256(user, amount, merchant_norm)`，加上 `WHERE dedupe_hash=? AND occurred_at BETWEEN t-120s AND t+120s` 查詢，並用 `pg_advisory_xact_lock(hash)` 防止併發重送。

**分類 Worker：三段式（比規格多一段零成本的精確比對）**

0. **正規化精確比對**：`merchant_norm` 完全相同且有歷史分類 → 直接套用（「全家便利商店 XX店」去掉分店字尾後就能命中，不需要向量）。
1. **向量記憶**：cosine 相似度 ≥ 0.85 → 套用（已用 bge-m3 實測校正：不同商家最高 0.825；累積真實資料後再以人工標註複核）。
2. **LLM**：地端優先，沿用 `llm_routing` 與預算控制；輸出 JSON schema `{category, confidence, reason}`；低於門檻標 `needs_review`。
3. **回饋**：使用者修正時 upsert `merchant_memory`，並記 `ledger_classification_override_total`。

**iOS 捷徑**

- 觸發：「錢包」中的「交易」自動化，取用金額、商家、卡片名稱。
- 失敗時附加寫入 `pending_tx.jsonl`，另一個「連上家中 Wi-Fi」自動化批次補傳；補傳也經過去重，可以安全重送。
- 模式 A（Tailscale app 的「連線／中斷」捷徑動作）先做，模式 B（Funnel）見 §5。

- **驗收**：同規格書，再加「同一筆交易連送 5 次只入帳 1 筆」的整合測試，以及 webhook P95 < 150ms 的壓測紀錄。

### Phase 3：前端整合與跨模組（第 6～8 週）

- [x] 前端：「財務總覽」（淨值走勢、預算進度、大類支出、帳戶、持股）、「記帳」（月份、手動新增、行內改分類）、「待確認」（一鍵採用建議）、「帳單匯入」、「AI 顧問」、「記帳設定」（帳戶、分類預算、持股、AI 路由、商家記憶、Webhook 金鑰）。
- [ ] 月曆熱度圖與分類圓餅圖尚未做（目前以長條呈現）。
- [x] `wealth/queries.py`：淨值 = 現金帳戶 + 持股市值（模擬／實盤）− 未繳卡費；每日 scheduler 寫入 `wealth.net_worth_snapshots`，儀表板讀快照，不即時重算。
- [x] 帳單匯入：先做 **CSV**；PDF 留到後面（台灣各銀行 PDF 帳單格式不一，而且多半用身分證字號加密，需要逐家寫解析器）。對帳規則 ±3 天、金額相等、商家模糊比對（`rapidfuzz` 或 `pg_trgm`）。
- [x] 台股 RAG：`market.document_chunks`，來源為既有的 MOPS 重大訊息、新聞 RSS；回答強制附 `source_url` + 日期。
- [x] 跨模組問答：LLM tool calling 呼叫 `wealth/queries.py`，不使用自由 SQL。
- [x] 預算超支告警走既有 Telegram Outbox。
- [x] `mcp_server.py`（見 §4.1）。

### Phase 4：產品化（第 9～10 週，可延後）

- Helm Chart、k3d 驗證、安裝文件、捷徑分享連結。這一階段跟個人使用的價值無關，建議等前三個 Phase 用滿一個月、資料模型穩定後再做。

---

## 4. MCP 串接建議

目前這台機器上 Claude Code、Claude Desktop、T3 都**沒有設定任何 MCP server**，只有 claude.ai 內建的 Docs／Artifacts。可以串接的分成三類：

### 4.1 自己做一個：Wealth OS MCP Server（最推薦）

把 `wealth/queries.py` 用官方 Python SDK（`mcp` 套件的 FastMCP）包成 MCP Server，跑在同一個 backend 映像裡（streamable HTTP，只綁 Tailscale 介面）。這樣不必在 Wealth OS 前端自己做 AI 問答介面，就能在 Claude Desktop、Claude Code 或手機 Claude app 直接問「這三個月外食花多少、砍兩成能買幾股 0050」。

建議的工具（全部唯讀，寫入類另開並需確認）：

| Tool | 用途 |
| --- | --- |
| `get_net_worth(date_from, date_to)` | 淨值曲線 |
| `spending_summary(period, group_by)` | 分類／商家消費彙總 |
| `list_transactions(filters)` | 明細查詢 |
| `budget_status(month)` | 預算使用率 |
| `portfolio_positions()` / `quote(symbol)` | 持倉與報價 |
| `run_screener(strategy_version)` / `backtest_summary(id)` | 既有策略與回測 |
| `search_filings(symbol, query)` | Phase 3 的 RAG |
| `review_queue()` / `set_category(tx_id, category)` | 待審核（寫入類） |

這也是規格書「跨模組 AI 財務顧問」最省工的做法，而且很適合拿來當開源或 Micro-SaaS 的展示賣點。

### 4.2 開發與維運時給 Claude Code 用

| MCP | 用途 | 注意 |
| --- | --- | --- |
| **Postgres MCP Pro**（`crystaldba/postgres-mcp`） | 直接查 `twstock` 資料、看 explain、索引建議 | 用 `--access-mode=restricted`，**另建唯讀 DB role**，連線字串不要用 `twstock` 主帳號。 |
| **Grafana MCP**（`grafana/mcp-grafana`，官方） | Phase 1 之後查 Prometheus（PromQL）、看 dashboard、告警 | 用 Grafana service account token，權限設 Viewer。 |
| **GitHub MCP**（官方 `github/github-mcp-server`） | CI 狀態、PR、Issue 管理 | 本機目前也沒裝 `gh`，二擇一即可。 |

### 4.3 外部資料來源類（評估用，非必要）

| MCP | 說明 | 判斷 |
| --- | --- | --- |
| **FinMind 官方 MCP**（`uvx finmind-mcp`） | 75+ 種台股、期權、總經資料，需 FinMind token | 適合在 Claude 裡臨時研究；系統本身已直接串 FinMind API，**不要讓後端改經 MCP 取資料**（多一層、難測試、無版本化）。 |
| TWSE MCP（`twjackysu/TWStockMCPServer`、`twse-mcp` 等） | 證交所 OpenAPI | 社群維護，功能和你現有的 39 個來源重疊，僅供對照。npm 生態近期有供應鏈攻擊事件，安裝前鎖版本並看原始碼。 |

**原則**：MCP 用在「人／Claude 與系統互動」，系統內部的排程、資料抓取、分類流程繼續用程式直接呼叫 API，才能保留現有的版本化、重試、預算控制與測試能力。

---

## 5. 安全檢查清單

- [x] Funnel 只能對外開放 443／8443／10000 這三個 port，而且是整個 port 對外，**路徑白名單要靠 nginx**：另開一個只有 `location = /api/v1/webhooks/apple-pay` 的 server block，其餘 `return 403`，不要直接 Funnel 現有的 8088。
- [x] Webhook 加速率限制（nginx `limit_req`），金鑰可撤銷、可輪替。
- [x] `raw_payload` 不存完整卡號（只保存白名單欄位；Wallet 只給卡片名稱）。
- [ ] 加密 DB 備份與 `CREDENTIAL_ENCRYPTION_KEY` 分開保存（既有原則延伸到 ledger 資料）。
- [ ] MCP Server 與 Postgres MCP 一律唯讀 role；MCP 寫入工具需二次確認。（Wealth OS MCP 只有 `set_category` 一個寫入工具，標記 `destructiveHint=false`、非唯讀，是否逐次詢問取決於 MCP 客戶端的權限設定；Postgres MCP 唯讀 role 尚未建立。）

---

## 6. 風險與待決事項

1. **Embedding server 可用性**：bge-m3 在遠端，server 停機或網路中斷時分類會延遲（§2.1 已設計降級）。若 server 只有 CPU，批次回填 RAG 文件會很慢，首次索引要排在夜間。
2. **0.90 門檻**：要用真實商家資料以 bge-m3 實測校正，不要沿用其他模型的數字；中文短字串的 embedding 相似度通常偏高，容易誤判（「85度C」與「85度C 咖啡」沒問題，「全聯」與「全家」可能也很接近）。所以才需要 §3 的第 0 段精確比對。
3. **實盤持倉來源**：規格提到「實盤持倉市值」，但目前只有模擬帳戶。券商對帳單匯入（CSV）或手動輸入，要在 Phase 3 前決定。
4. **時程**：單人開發建議以 MVP 範圍估 8 週；第二波另估 3～4 週，Phase 4 不設期限。
