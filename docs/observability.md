# 監控：Prometheus + Grafana

| 服務 | 位址 | 帳號 |
| --- | --- | --- |
| Grafana | 正式主機家裡網路／Tailscale：`http://<主機區網 IP 或 Tailscale IP>:13000`；主機本機或從零安裝：[http://127.0.0.1:3000](http://127.0.0.1:3000) | `admin`／各環境設定檔的 `GRAFANA_ADMIN_PASSWORD`（正式主機 `/root/.wealth-os/.env`、從零安裝 `.env`） |
| Prometheus | [http://127.0.0.1:9090](http://127.0.0.1:9090) | 無（僅本機） |
| API 指標 | `http://127.0.0.1:8008/metrics` | 免 token，只綁本機 |

（Mac 試用環境 `scripts/local.sh` 預設不啟動 Grafana 與 Prometheus。）

Prometheus 每 15 秒抓 `api:8000/metrics`、各 `worker-*:9100` 與 `scheduler:9100`，保存 30 天，資料放在 `prometheus` volume。

## 設定檔烘焙進映像

`monitoring/prometheus/` 與 `monitoring/grafana/` 在建置時放進映像，部署主機不需要專案目錄。儀表板由 `monitoring/grafana/build_dashboards.py` 在建置過程中產生，電腦上不用安裝 Python。修改後重建即可：

```bash
podman compose up -d --build prometheus grafana
```

在 Grafana UI 裡改的儀表板會保存在 `grafana` volume，但已佈建（provisioned）的三張每次啟動都會被覆蓋。想保留修改，請改 `build_dashboards.py`。

## 儀表板

- **Wealth OS 總覽**（首頁）：API p95/p99、Apple Pay webhook 延遲（目標 <150 ms）、各狀態交易數、待確認數、佇列深度、資料來源同步狀態、今日 LLM 成本、登入結果與失敗率。
- **Workers**：各佇列工作量、成功／延後／失敗、耗時、最久待處理時間、近 24 小時失敗數。
- **AI**：分類來源佔比、7 日 AI 準確率（1 − 人工覆寫／自動分類）、LLM token／延遲／成本、地端→雲端 fallback、embedding 延遲與錯誤、商家記憶與 RAG chunk 的向量覆蓋率。

## 主要指標

- HTTP：`http_requests_total`、`http_request_duration_seconds{method,route,status}`。`route` 用路由樣板（例如 `/api/v1/ledger/transactions/{tid}`），避免基數爆炸。
- Worker：`worker_jobs_total{queue,kind,outcome}`、`worker_job_duration_seconds`
- LLM：`llm_tokens_total{module,model,type}`、`llm_request_duration_seconds`、`llm_cost_usd_total`、`llm_fallback_total`
- Embedding：`embedding_request_duration_seconds`、`embedding_errors_total{reason}`、`embedding_texts_total`
- 外部連線：`external_mcp_calls_total{server,status}`、`system_alert_messages_total{result}`
- 登入：`auth_login_total{result,method}`。`method` 是 password 或 tailscale；`result` 是 success、bad_password、bad_password_locked、locked、unknown_user、inactive、no_password、ip_throttled，以及 Tailscale 的 no_identity、not_linked、admin_identity
- 記帳：`ledger_webhook_total{status}`、`ledger_classification_source_total{source}`、`ledger_classification_override_total`、`ledger_reconcile_lines_total`
- 備份：`database_backup_age_seconds`、`database_backup_overdue_after_seconds`（多久算逾期，隨備份頻率改變，關閉時沒有這個指標）、`database_backup_size_bytes`（由 API 提供）、`database_backup_free_bytes`（由 `backup` 服務量測）
- 資料庫（每次被抓取時查詢）：`jobs_queue_depth`、`jobs_oldest_pending_seconds`、`jobs_failed_24h`、`jobs_failed_recent{kind,scheduled}`、`market_source_sync_status`、`ledger_transactions{status}`、`ledger_merchant_memory{embedded}`、`market_document_chunks{embedded}`、`llm_usage_cost_usd_today`、`wealth_os_database_up`、`database_tables_without_row_rules`（少了隔離規則的資料表數，`DB_RLS=off` 時沒有這個指標）

## 送到手機的系統告警

告警由專用的告警 bot 送出，和個人的報告、記帳分開。到「系統管理 → Telegram 機器人」建立並連接，步驟見 [Telegram](telegram.md)；還沒連接的管理員，仍由個人 bot 收到。每個告警在發生與解除時各送一則；送不出去會每 2 分鐘重試。

```
Prometheus 規則 ──────► scheduler 裡的告警執行緒 ──────────► 告警 bot
Docker／Podman 或網站停止 ─► 主機的 systemd／launchd 監看程式 ─► 告警 bot
```

- **容器內**（`backend/app/core/alerts.py`）：每 30 秒讀一次 Prometheus 的告警，**直接**送出，不經過工作佇列，並把收件人記在記憶體，所以資料庫、API 或 worker 壞掉時照樣送得出去。Prometheus 自己沒有回應也會通知。
- **主機上**（`scripts/deploy.py`）：同一個 5 分鐘計時器檢查 Docker／Podman、主要容器與網頁，連續兩次失敗才通知，恢復時再通知一次；部署成功、失敗也會通知。它會在系統正常時每 15 分鐘把收件人存到 `/root/.wealth-os/alerts.json`（其他主機在 `~/.wealth-os/alerts.json`，權限 0600，內含 bot token，和同目錄的 `.env` 一樣要保護）。
- 計劃性停機前可以先靜音：Windows 正式主機在 PowerShell 執行 `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py mute 8`（小時；`mute 0` 立刻恢復），其他主機執行 `python3 ~/.wealth-os/deploy.py mute 8`。
- **整台主機關機、睡眠或斷網時，兩者都送不出來。** 要涵蓋這種情況，需要外部服務定期確認這台機器還活著。

「Telegram 機器人」頁下方會顯示目前的告警、上次檢查與上次發送時間，也能發送測試告警。訊息只含服務、佇列與資料來源名稱，不含個人或財務資料。

### 排程結果

會寄送或產生報告的流程（盤前、盤後、休市日整理，以及自己建立的），每次由排程啟動後送**一則**結果。手動執行、每 10 分鐘的背景整理、備份與清理都不送。AI 欄位各種狀態的意思與處理方式見 [使用手冊：看懂排程通知裡的 AI 狀態](../README.md#看懂排程通知裡的-ai-狀態)。

| 標題 | 什麼時候 |
| --- | --- |
| 排程成功 | 每一步都完成 |
| 排程完成，但有缺 | 報告有出來，但改用沒有 AI 的版本、有資料來源失敗，或有人沒收到 |
| 排程失敗 | 沒有任何人收到報告，或過了最後期限 30 分鐘還沒做完 |
| 排程沒有執行 | 過了時間約 10 分鐘還沒有開始，或超過補跑期限 |
| 排程補跑成功／完成／失敗 | 電腦關機或睡眠後補做 |

```text
【排程完成，但有缺】盤前研究
預定 12/24 05:05，05:05 開始，花了 41 分鐘
AI：有使用，但「綜合研判」沒有完成，報告改用程式整理的內容
資料來源：24 個更新了，2 個失敗（FRED、SEC）
報告：已送出
原因：「綜合研判」模型請求逾時，已使用規則摘要
```

- 不符合日期條件時不會執行，也不會通知（盤前／盤後在休市日、休市日整理在交易日）。暫停全部排程、停用流程或改時間之後，之前的時間不算錯過。
- 電腦剛睡醒時會先等補跑，補跑結束才通知，不會先說「沒有執行」。
- 要稍後才能再下載的來源（對方限制次數）不算失敗，只寫出數量。
- 訊息只有流程、角色與資料來源的名稱、數量和程式寫的原因。模型寫的內容、股票、金額與收件人都不會出現。
- 每位管理員在「Telegram 機器人」選擇「全部」（預設）、「只有異常」（有缺、失敗、沒有執行、補跑）或「不要」。只由告警 bot 送；還沒連接告警 bot 的管理員只會在失敗時由個人 bot 收到。
- 同一次失敗不會再收到 `ReportOrNoticeFailed`：排程裡的失敗工作在 `jobs_failed_recent` 帶有 `scheduled="true"`，由排程結果說明。選「不要」的人則改收這個告警。

判斷與寄送在 `backend/app/run_notices.py`，是 `scheduler` 裡另一個執行緒，每 30 秒看一次，所以排程迴圈卡住時也能發現沒有開始的排程。整個 `scheduler` 停止時，由 `TargetDown` 或主機上的監看程式通知。

### 規則（`monitoring/prometheus/rules.yml`）

預設送「嚴重」與「警告」；選「全部」才會收到「提醒」。

| 等級 | 告警 | 條件 |
| --- | --- | --- |
| 嚴重 | `DatabaseDown` | API 連不上資料庫 1 分鐘 |
| 嚴重 | `RowRulesMissing` | 有帳本資料表少了隔離規則，持續 1 分鐘；補回方法見 [自動部署](deploy.md#補回資料列的隔離規則) |
| 嚴重 | `TargetDown` | API、worker 或 scheduler 離線 3 分鐘 |
| 嚴重 | `MonitoringDown` | Prometheus 約 2.5 分鐘沒有回應（由告警執行緒判斷） |
| 警告 | `ReportOrNoticeFailed` | 報告、寄送或預算提醒工作失敗（排程裡的失敗見[排程結果](#排程結果)） |
| 警告 | `BackupFailed` | 有一次資料庫備份失敗 |
| 警告 | `BackupOverdue` | 每天備份時超過 26 小時、每週備份時超過 7 天 2 小時沒有成功的備份，持續 10 分鐘（開機後會先補做；關閉自動備份時不告警） |
| 警告 | `BackupSpaceLow` | 備份位置放不下 3 份備份，或少於 2 GB |
| 警告 | `JobsFailing` | 同一種工作 30 分鐘內失敗超過 5 次 |
| 警告 | `ApiErrors` | 10 分鐘內 HTTP 5xx 超過 5 次 |
| 警告 | `QueueBacklog` | 最久待處理工作 > 15 分鐘，持續 10 分鐘 |
| 警告 | `ManySourcesFailing` | 3 個以上資料來源同步失敗，持續 1 小時 |
| 警告 | `LoginFailuresHigh` | 15 分鐘內登入失敗 > 20 次 |
| 提醒 | `SourceSyncFailing` | 某資料來源同步失敗，持續 6 小時 |
| 提醒 | `EmbeddingServerFailing` | 15 分鐘內 embedding 錯誤 > 5 次（不含未設定） |
| 提醒 | `LedgerReviewPiling` | 待確認交易 > 30 筆，持續 1 小時 |
| 提醒 | `ApplePayWebhookSlow` | webhook p95 > 150 ms，持續 10 分鐘 |

改規則後要重建映像：`podman compose up -d --build prometheus`。
