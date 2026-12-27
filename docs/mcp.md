# MCP

- **連接外部 MCP**（主要用途）：Wealth OS 當客戶端，把別人提供的 MCP 工具接進來給 AI 財務顧問使用。
- [選用：讓外部 AI 讀取 Wealth OS](#選用讓外部-ai-讀取-wealth-os)：反方向，預設不啟動。

## 連接外部 MCP

系統管理員到「系統管理 → 外部 MCP」：

1. 按「新增伺服器」貼上網址，或直接加入頁面上的台股範例。需要金鑰時一起填入，金鑰以 Fernet 加密保存、不會再顯示。
2. 儲存時會立刻連線並讀取工具清單。**所有工具一開始都是關閉的**，逐一勾選需要的再保存；可以在同一個視窗「試用」一次看結果。
3. 之後在「AI 財務顧問」發問，模型只有在內建工具答不出來時才會呼叫外部工具，最多 2 次；結果會標示「外部服務（未經本系統驗證）」並附在回答下方。

一般使用者看不到這一頁。伺服器預設只給系統管理員自己的顧問用，勾選「一般使用者的顧問也可以使用」才會開放。

### 支援範圍

| 項目 | 支援 |
| --- | --- |
| 傳輸 | Streamable HTTP（多數公開服務的 `/mcp` 端點） |
| 驗證 | 無、`Authorization: Bearer`，或自訂標頭（例如 `X-API-Key`） |
| 不支援 | OAuth 登入流程、舊式 SSE，以及要在本機執行指令的 stdio 伺服器（例如 FinMind 的 `uvx finmind-mcp`）；後者等於在系統裡執行第三方程式 |

內網或同一台主機的 MCP：在各環境設定檔（正式主機 `/root/.wealth-os/.env`、Mac 試用 `~/.wealth-os/{feature,dev}.env`、從零安裝時為專案根目錄 `.env`）設 `MCP_EXTRA_HOSTS=主機名稱`（逗號分隔）後重建容器（見 [使用手冊：平常操作與改完設定檔怎麼生效](../README.md#平常操作與改完設定檔怎麼生效)）。公開主機一律要 HTTPS。

### 已實測的伺服器

`https://TW-Stock-MCP-Server.fastmcp.app/mcp`（[twjackysu/TWStockMCPServer](https://github.com/twjackysu/TWStockMCPServer)，第三方維護、免金鑰、有合理使用上限）：2026-12-25 連線成功，177 個工具全部標示唯讀，已實際查到本益比與殖利率。頁面會先幫你勾選內建工具做不到的 10 項，例如股利、月營收、技術指標、同業比較、ETF 成分與融資融券，仍要按保存才生效。

### 安全設計

外部伺服器送來的一切都當作不可信的資料：

- 模型先**一次決定**要呼叫哪些工具，之後才看得到外部內容；看到之後不能再呼叫任何工具。所以外部內容就算夾帶指令，也無法觸發動作或把帳務送出去。
- 決定參數的那一步只看得到問題與工具清單，看不到帳務；並要求參數只放股票代號、日期等公開查詢條件。問題本身寫的字仍可能被放進參數，不要在問題裡寫不想給第三方看的內容。
- 參數要先通過該工具的 JSON Schema 檢查；不會去下載 schema 裡的外部參照。
- 工具的說明或參數一旦改變就自動停用，等系統管理員重新確認。
- 不跟隨轉址、不連內網、限制回應 2 MB 與 25 秒，並有每台伺服器的 24 小時呼叫上限。改了網址就清除原本的金鑰，避免送到別的地方。
- `core.mcp_calls` 記錄誰在何時呼叫哪個工具、成功與否與耗時，**不記錄參數**。指標為 `external_mcp_calls_total{server,status}`。

系統自己的排程、資料收集與分類仍直接呼叫各來源的 API，不經過 MCP，才保有版本化、重試與測試。

程式：`backend/app/modules/external_mcp/`，測試 `backend/tests/test_external_mcp.py` 對一個真的 MCP 伺服器跑。

## 選用：讓外部 AI 讀取 Wealth OS

預設不啟動。需要時執行 `podman compose --profile mcp-server up -d mcp`；停用時執行 `podman compose --profile mcp-server stop mcp`。

選用的 `mcp` 服務把 Wealth OS 的帳務、預算、持股和台股研究資料，以 [Model Context Protocol](https://modelcontextprotocol.io) 工具形式提供給 Claude Code、Claude Desktop 等 MCP 客戶端。

- 實作：`backend/app/mcp_server.py`，官方 Python SDK（FastMCP），Streamable HTTP，stateless + JSON 回應。
- 位址：`http://127.0.0.1:8090/mcp`，只綁本機。
- 驗證與身分：每次呼叫都代表一位使用者，只看得到那個人的記帳、持股與自選股。
  - **建議**：在「帳號 → 帳號與登入 → 存取權杖」建立自己的 `wpat_…` 權杖，用 `Authorization: Bearer wpat_…` 連接，MCP 就會以你的帳號身分操作，而且**只看得到勾選範圍內的工具**。
  - `MCP_TOKEN`（由 `scripts/configure.sh` 產生）或 `APP_TOKEN`：身分是系統擁有者，也就是最早建立的啟用中管理員。`MCP_TOKEN` 只能用個人帳本。
  - 在各環境設定檔設 `MCP_READ_ONLY=true` 會移除**所有連線**的寫入工具。
- Host 標頭只接受 `127.0.0.1`、`localhost`、`mcp`，用來防 DNS rebinding。要用其他名稱連線（例如 `tailscale serve`），在各環境設定檔的 `MCP_ALLOWED_HOSTS` 加上該主機名稱，以逗號分隔（改完重建容器）。

### 連接

Claude Code（HTTP）：

```bash
# 用自己的存取權杖（前端「帳號與登入 → 存取權杖」建立）
claude mcp add --transport http wealth-os http://127.0.0.1:8090/mcp \
  --header "Authorization: Bearer wpat_你的權杖"
```

stdio（不經網路，例如 Claude Desktop）：

```json
{
  "mcpServers": {
    "wealth-os": {
      "command": "podman",
      "args": ["compose", "--project-directory", "/Users/<你的帳號>/Desktop/Projects/stock-research",
               "exec", "-T", "mcp", "python", "-m", "app.mcp_server", "--stdio", "--user", "你的帳號"]
    }
  }
}
```

快速檢查：

```bash
curl -s http://127.0.0.1:8090/mcp -H "Authorization: Bearer wpat_你的權杖" \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

### 工具

帳務工具預設使用你的**個人帳本**。要用共用帳本，先用 `spaces` 取得 id，再放進各工具可省略的 `space` 參數；建立權杖時沒有勾選的共用帳本，完全看不到。角色與帳戶限制和網頁相同。

除 `set_category` 外皆為唯讀（`readOnlyHint`）。權杖沒有對應的權限時，該工具不會出現在清單，直接呼叫也會被拒絕。

| 工具 | 用途 | 需要的權限 |
| --- | --- | --- |
| `spaces` | 可以使用的帳本：id、名稱、你的角色 | `ledger:read` |
| `net_worth` | 目前淨資產：現金、證券市值、信用卡負債、各帳戶餘額 | `wealth:read` |
| `net_worth_history` | 每日淨資產快照序列 | `wealth:read` |
| `spending_total` | 指定期間（可限分類）的支出合計 | `ledger:read` |
| `spending_breakdown` | 依分類／大類／商家／日／月分組 | `ledger:read` |
| `budget_status` | 本月各分類預算使用率與進度 | `ledger:read` |
| `list_transactions` | 交易查詢（期間、分類、商家關鍵字、狀態） | `ledger:read` |
| `review_queue` | 待人工確認的交易與 AI 建議分類 | `ledger:read` |
| `household_balances` | 共用帳本的分帳餘額與建議還款 | `ledger:read` |
| `categories` | 分類樹 | `ledger:read` |
| `set_category` | **寫入**：修正一筆交易分類，並更新商家記憶 | `ledger:write` |
| `quote` | 個股最新收盤 | `research:read` |
| `affordability` | 某筆金額可買幾股（含 0.1425% 手續費、最低 20 元） | `research:read` |
| `what_if_cut` | 「若每月少花 X 類」可省多少、可多買幾股 | `ledger:read`、`research:read` |
| `portfolio` | 持股市值與損益 | `wealth:read` |
| `search_filings` | 重大訊息／新聞 RAG 檢索（向量優先，關鍵字備援） | `research:read` |
| `watchlist_signals` | 自選股的策略訊號 | `research:read` |

### 安全

- 不要把 8090 經 Tailscale Funnel 公開。如果要讓其他裝置使用，用 `tailscale serve` 只開給 tailnet，並另外輪換 `MCP_TOKEN`。
- 想讓 AI 用 SQL 自由查詢，再加 Postgres MCP，並使用唯讀角色（見 [規劃](wealth-os-plan.md)），不要用 `twstock` 主帳號。
