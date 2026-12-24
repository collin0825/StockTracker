# 監控：Prometheus + Grafana

| 服務 | 位址 | 帳號 |
| --- | --- | --- |
| Grafana | [http://127.0.0.1:3000](http://127.0.0.1:3000) | `admin`／`.env` 的 `GRAFANA_ADMIN_PASSWORD` |
| Prometheus | [http://127.0.0.1:9090](http://127.0.0.1:9090) | 無（僅本機） |
| API 指標 | `http://127.0.0.1:8008/metrics` | 免 token，只綁本機 |

Prometheus 每 15 秒抓 `api:8000/metrics`、各 `worker-*:9100` 與 `scheduler:9100`，保存 30 天，資料放在 `prometheus` volume。

## 設定檔烘焙進映像

Podman VM 無法 bind-mount `/Volumes/KINGSTON`，所以 `deploy/prometheus/`、`deploy/grafana/` 是在 build 時 `COPY` 進映像的。修改後需要重建：

```bash
python3 deploy/grafana/build_dashboards.py      # 重新產生儀表板 JSON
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
- 登入：`auth_login_total{result}`（success、bad_password、bad_password_locked、locked、unknown_user、inactive、ip_throttled）
- 記帳：`ledger_webhook_total{status}`、`ledger_classification_source_total{source}`、`ledger_classification_override_total`、`ledger_reconcile_lines_total`
- 資料庫（每次被抓取時查詢）：`jobs_queue_depth`、`jobs_oldest_pending_seconds`、`jobs_failed_24h`、`market_source_sync_status`、`ledger_transactions{status}`、`ledger_merchant_memory{embedded}`、`market_document_chunks{embedded}`、`llm_usage_cost_usd_today`、`wealth_os_database_up`

## 告警規則（`deploy/prometheus/rules.yml`）

| 告警 | 條件 |
| --- | --- |
| `ApplePayWebhookSlow` | webhook p95 > 150 ms 持續 10 分鐘 |
| `TargetDown` | 任一抓取目標離線 5 分鐘 |
| `QueueBacklog` | 最久待處理工作 > 15 分鐘，持續 10 分鐘 |
| `EmbeddingServerFailing` | 15 分鐘內 embedding 錯誤 > 5 次（不含未設定） |
| `LedgerReviewPiling` | 待確認交易 > 30 筆，持續 1 小時 |
| `SourceSyncFailing` | 某資料來源同步狀態為失敗，持續 6 小時 |
| `LoginFailuresHigh` | 15 分鐘內登入失敗 > 20 次 |

告警目前只顯示在 Prometheus／Grafana，沒有接 Alertmanager。要推送到 Telegram，可以在 Grafana 建 contact point（Telegram bot），或之後再加 Alertmanager。

Grafana 官方 MCP（`mcp-grafana`）可以讓 AI 直接查儀表板與指標，請用 Viewer 權限的 service account token 連接。
