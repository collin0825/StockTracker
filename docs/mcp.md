# Wealth OS MCP 伺服器

`mcp` 服務把 Wealth OS 的帳務、預算、持股和台股研究資料，以 [Model Context Protocol](https://modelcontextprotocol.io) 工具形式提供給 Claude Code、Claude Desktop 等 MCP 客戶端。

- 實作：`backend/app/mcp_server.py`，官方 Python SDK（FastMCP），Streamable HTTP，stateless + JSON 回應。
- 位址：`http://127.0.0.1:8090/mcp`，只綁本機。
- 驗證與身分：每次呼叫都代表一位使用者，只看得到那個人的記帳、持股與自選股。
  - **建議**：在「帳號 → 帳號與登入 → 存取權杖」建立自己的 `wpat_…` 權杖，用 `Authorization: Bearer wpat_…` 連接，MCP 就會以你的帳號身分操作，而且**只看得到勾選範圍內的工具**。
  - `MCP_TOKEN`（由 `scripts/configure.py` 產生）或 `APP_TOKEN`：身分是系統擁有者，也就是最早建立的啟用中管理員。
  - `.env` 設 `MCP_READ_ONLY=true` 會移除**所有連線**的寫入工具。
- Host 標頭只接受 `127.0.0.1`、`localhost`、`mcp`，用來防 DNS rebinding。要用其他名稱連線（例如 `tailscale serve`），在 `.env` 的 `MCP_ALLOWED_HOSTS` 加上該主機名稱，以逗號分隔。

## 連接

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
      "args": ["compose", "--project-directory", "/Volumes/KINGSTON/personal_training/AI/stock-research",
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

## 工具

除 `set_category` 外皆為唯讀（`readOnlyHint`）。權杖沒有對應的權限時，該工具不會出現在清單，直接呼叫也會被拒絕。

| 工具 | 用途 | 需要的權限 |
| --- | --- | --- |
| `net_worth` | 目前淨資產：現金、證券市值、信用卡負債、各帳戶餘額 | `wealth:read` |
| `net_worth_history` | 每日淨資產快照序列 | `wealth:read` |
| `spending_total` | 指定期間（可限分類）的支出合計 | `ledger:read` |
| `spending_breakdown` | 依分類／大類／商家／日／月分組 | `ledger:read` |
| `budget_status` | 本月各分類預算使用率與進度 | `ledger:read` |
| `list_transactions` | 交易查詢（期間、分類、商家關鍵字、狀態） | `ledger:read` |
| `review_queue` | 待人工確認的交易與 AI 建議分類 | `ledger:read` |
| `categories` | 分類樹 | `ledger:read` |
| `set_category` | **寫入**：修正一筆交易分類，並更新商家記憶 | `ledger:write` |
| `quote` | 個股最新收盤 | `research:read` |
| `affordability` | 某筆金額可買幾股（含 0.1425% 手續費、最低 20 元） | `research:read` |
| `what_if_cut` | 「若每月少花 X 類」可省多少、可多買幾股 | `ledger:read`、`research:read` |
| `portfolio` | 持股市值與損益 | `wealth:read` |
| `search_filings` | 重大訊息／新聞 RAG 檢索（向量優先，關鍵字備援） | `research:read` |
| `watchlist_signals` | 自選股的策略訊號 | `research:read` |

## 安全

- 不要把 8090 經 Tailscale Funnel 公開。如果要讓其他裝置使用，用 `tailscale serve` 只開給 tailnet，並另外輪換 `MCP_TOKEN`。
- 想讓 AI 用 SQL 自由查詢，再加 Postgres MCP，並使用唯讀角色（見 [規劃](wealth-os-plan.md)），不要用 `twstock` 主帳號。
