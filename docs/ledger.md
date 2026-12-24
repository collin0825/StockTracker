# 記帳模組：分類、去重、對帳

## 資料流

```
Webhook / 手動 / CSV ──▶ ingest()：解析金額 → 正規化商家 → 去重 → 寫入 status=pending
                                     └─ enqueue ledger_classify (queue=ledger)
worker-ledger ──▶ classify_transaction()
   0. 轉帳：規則分類
   1. memory_exact   ：merchant_norm 完全相同的商家記憶
   2. memory_vector  ：bge-m3 cosine ≥ similarity_threshold（預設 0.85）
   3. llm_local/cloud：A9 路由，輸出必須是現有葉分類；信心 ≥ review_threshold（0.7）才自動分類
   4. needs_review   ：附最近鄰或 LLM 的 suggested_category，等人工確認
人工修正 ──▶ 寫入 merchant_memory（source=user，LLM 結果永遠不會覆蓋它），
             可套用到同商家的其他待分類交易，背景補上向量
```

各階段來源寫在 `classify_source`，也記錄在 Prometheus 指標 `ledger_classification_source_total`。修正自動分類時會累加 `ledger_classification_override_total`，Grafana「AI」面板據此計算 7 日 AI 準確率。

## 商家正規化

NFKC 轉換、轉小寫，去掉 `LINE Pay*`、`街口` 等錢包前綴、括號內分店、尾端店號，以及「○○門市／分店／店／館／站」等分店詞。「便利商店」「書店」這類本身就是商家名的詞會保留。

範例：`麥當勞台北南京門市→麥當勞`、`星巴克忠孝分店→星巴克`、`LINE Pay*星巴克(信義店)→星巴克`、`7-11` 不變。

## 去重

- `client_id`：同一使用者內唯一，永久冪等。
- 指紋：`sha256(使用者, 金額, 正規化商家, 卡片, 方向)`，交易時間 ±2 分鐘內視為重複。用滑動窗口而不是固定時間桶，所以 12:00:59 與 12:01:01 也能抓到。
- 以 `pg_advisory_xact_lock` 序列化同一指紋，避免同時送達時兩筆都被寫入。

## 門檻校正（bge-m3，2026-12）

用正規化後的商家名實測：

| 組合 | cosine |
| --- | --- |
| 同商家、寫法不同（`starbucks 星巴克` vs `星巴克`） | 0.465–0.918 |
| 不同商家最高（`uber eats` vs `uber`） | 0.825 |

因此預設 `similarity_threshold=0.85`，寧可多進待確認，也不要誤分類。正規化已經處理掉大部分寫法差異，向量階段只負責補漏。門檻可在「記帳設定 → AI」調整。

## Embedding 中斷

bge-m3 在遠端 Ollama（[embedding-server.md](embedding-server.md)）。連不到或維度不符時：

- 分類直接跳過向量階段，交給 LLM 或待確認，**不會卡住 webhook，也不會讓分類停住**。
- 商家記憶與 RAG chunk 先存成沒有向量的資料，每 10 分鐘由排程補上。
- `embedding_errors_total` 上升時觸發 `EmbeddingServerFailing` 告警。

更換 embedding 模型後，到「記帳設定 → AI → 重建向量」，RAG 則呼叫 `POST /api/v1/market/rag/index`。

## LLM 路由建議

A9（記帳分類）與 A10（財務顧問）預設關閉，需在「記帳設定 → AI」選擇路由：

- A9 呼叫量大（每筆交易最多一次，配額 300/日），且輸入很小，適合地端模型。**建議另建一個專用的 Ollama provider 設定檔**，提高 `daily_calls` 並關閉 thinking。現有的「地端 Gemma4 26B」每日只有 12 次，且開啟 thinking，會很快用完並拖慢分類。
- A10 需要整合多個工具的結果，可以用 `local_then_cloud`。
- provider 的 `max_input_tokens` 是以 bytes 估算的上限。RAG 與顧問的證據會依它截斷，上限太小時答案會缺少引用。

## 外幣

- 帳戶可以設定幣別，交易預設跟隨帳戶，也可以單筆指定（例如用台幣卡在國外消費）。帳戶有交易後就不能更改幣別。
- 匯率來自 FinMind `TaiwanExchangeRate`（台灣銀行牌告），取**即期買賣中價**，沒有即期時用現鈔。支援 19 種外幣，不需要金鑰。
- 交易以**交易當天**的匯率換算成 `amount_twd` 並固定下來，支出與預算都用它加總。帳戶餘額與淨值則用**最新**匯率。
- 假日沿用前一個營業日。抓不到匯率時**不會用 1:1 假設**：該筆不計入支出、該帳戶不計入淨值，畫面會列出是哪些帳戶與幾筆交易，並每半小時重試。

目前的限制：跨幣別轉帳用當日匯率估算收款金額；外幣交易不會自動配對台幣帳單行。兩者都排在 [下一個里程碑](next-milestone.md)。

## 對帳（信用卡 CSV）

「匯入」頁上傳銀行 CSV，系統自動判斷中文欄名，民國年自動轉換：

- 比對規則：金額相同、日期在 `match_window_days`（預設 3 天）內、商家相似度 ≥0.45。窗口內只有一個候選且日期相差 1 天以內時，直接配對。
- 沒配對到的消費行會建立新交易（`source=import`，直接標成已對帳），已經配對到的既有交易會標成 `is_reconciled`。
- 含「繳款／payment」的負數行會轉成轉帳，`counter_account_id` 指向該卡。
- 每行有指紋，同一份帳單重複匯入時會顯示為 `already_imported`。

卡片負債 = 期初 + 消費 − 退款 − 轉入繳款 + 轉出；銀行餘額則反向計算。淨資產 = 現金 + 證券市值 − 卡片負債（模擬帳戶不計入）。
