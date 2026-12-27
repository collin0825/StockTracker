# Embedding Server（bge-m3）

Wealth OS 的商家記憶與財報／新聞 RAG 使用 **bge-m3（1024 維）**。模型跑在區網的 Ollama server，本機 compose 不啟動任何 embedding 容器，後端只當 client。

## 2026-12-24 實際執行紀錄

Server：區網的 Ollama，位址只放在各環境設定檔的 `OLLAMA_BASE_URL`（正式主機 `/root/.wealth-os/.env`、Mac 試用 `~/.wealth-os/feature.env` 或 `~/.wealth-os/dev.env`、從零安裝時為專案根目錄 `.env`；測試當時為 Ollama `0.40.25`，原有 `gemma4:26b-a4b`、`muse-glimmer-1.5:30b`）。

以下指令先載入位址（Mac 專案根目錄沒有 `.env`，請依環境選對應設定檔）：

```bash
export $(grep ^OLLAMA_BASE_URL= ~/.wealth-os/feature.env)   # Mac 試用環境（或改用 dev.env）
# export $(grep ^OLLAMA_BASE_URL= .env)                    # 從零安裝、直接用 Compose 時
```

### 1. 確認聊天模型不能當 embedding 用

```bash
curl -s -m 60 $OLLAMA_BASE_URL/api/embed \
  -d '{"model":"gemma4:26b-a4b","input":["全家便利商店"]}'
# → {"error":"This server does not support embeddings. Start it with `--embeddings`"}
```

### 2. 透過 Ollama HTTP API 下載 bge-m3（不需要 SSH）

```bash
curl -s -m 590 $OLLAMA_BASE_URL/api/pull \
  -d '{"model":"bge-m3","stream":false}'
# → {"status":"success"}
```

這等同在 server 上執行 `ollama pull bge-m3`。模型約 1.2 GB，可與 Gemma 並存。

### 3. 驗證 OpenAI 相容介面與維度

```bash
curl -s -m 60 $OLLAMA_BASE_URL/v1/embeddings \
  -H 'Content-Type: application/json' \
  -d '{"model":"bge-m3","input":["全家便利商店 南京店","全家","全聯福利中心"]}'
```

結果：三筆皆為 1024 維。未正規化前的 cosine 相似度：

| 比對 | 相似度 |
| --- | --- |
| 「全家便利商店 南京店」vs「全家」 | 0.664 |
| 「全家」vs「全聯福利中心」 | 0.422 |

因此商家名稱必須先正規化（去分店、括號、全形），再進向量比對；門檻用實測校正，不沿用規格書的 0.90。

### 4. 檢查已安裝模型

```bash
curl -s $OLLAMA_BASE_URL/api/tags | python3 -c \
  "import json,sys;print([m['name'] for m in json.load(sys.stdin)['models']])"
```

## 後端設定（各環境設定檔，不進版控）

寫在正式主機 `/root/.wealth-os/.env`、Mac `~/.wealth-os/{feature,dev}.env`（捷徑 `config/{feature,dev}.env`）或從零安裝時的專案根目錄 `.env`，改完後依環境重建容器（見 [使用手冊：平常操作與改完設定檔怎麼生效](../README.md#平常操作與改完設定檔怎麼生效)）：

```dotenv
EMBEDDING_BASE_URL=          # 留空時沿用 OLLAMA_BASE_URL
EMBEDDING_MODEL=bge-m3
EMBEDDING_DIM=1024
EMBEDDING_API_KEY=
EMBEDDING_TIMEOUT_SECONDS=10
```

## 移除或更新

```bash
# 更新到最新版 bge-m3（重新 pull 同名模型）
curl -s $OLLAMA_BASE_URL/api/pull -d '{"model":"bge-m3","stream":false}'
# 刪除
curl -s -X DELETE $OLLAMA_BASE_URL/api/delete -d '{"model":"bge-m3"}'
```

更新模型版本後，已存的向量與新向量不一定相容。請在「記帳設定」執行「重算向量」，或呼叫 `POST /api/v1/ledger/embeddings/rebuild`。
