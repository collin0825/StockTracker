# Apple Pay 自動記帳：iOS 捷徑設定

刷 Apple Pay 後，iPhone「捷徑」的「交易」個人自動化把金額、商家與卡片 POST 到 Wealth OS。後端只做驗證、正規化、去重、寫入，**202 回應前不呼叫任何模型**（實測 3–9 ms），分類交給 `worker-ledger` 背景處理。

## 1. 產生 Webhook 金鑰

**每個人用自己的帳號登入後**，到「記帳設定 → Apple Pay 金鑰 → 新增」建立金鑰。

- 金鑰綁定建立它的帳號，用這把金鑰送進來的交易只會記到那個人的帳上。家人各自用自己的 iPhone 與金鑰。
- 金鑰（`wos_` 開頭）**只顯示一次**，資料庫只存 SHA-256。遺失就撤銷後重建。
- 帳號被停用時，金鑰會立即失效。

也可用 API：

```bash
curl -s -X POST http://127.0.0.1:8008/api/v1/ledger/webhook-keys \
  -H "Authorization: Bearer wpat_你的權杖" -H 'Content-Type: application/json' \
  -d '{"name":"iPhone"}'
```

建議同時在「帳戶」把信用卡的 `card_aliases` 填上錢包顯示的卡片名稱（例如 `國泰 CUBE`），交易會自動歸到該帳戶，對帳與卡費餘額才算得出來。

## 2. 讓 iPhone 連得到

API 只綁在 `127.0.0.1`。手機透過 Tailscale 連進來，有兩種方式，兩者都只經過 `webhook-gateway`：只允許 POST 兩個 webhook 路徑，其餘一律 403，並以 nginx 限流（單筆 30 次／分，batch burst 5）。

先啟動閘道：

```bash
podman compose --profile funnel up -d webhook-gateway
```

| 模式 | 指令 | 誰連得到 | 建議 |
| --- | --- | --- | --- |
| A：僅 tailnet | `tailscale serve --bg 8089` | 已登入你 tailnet 的裝置 | **預設**。iPhone 的 Tailscale 開「隨選 VPN」 |
| B：公開 Funnel | `tailscale funnel --bg 8089` | 網際網路上任何人（仍需 X-API-Key） | 不想在手機常駐 VPN 時使用 |

網址為 `https://<電腦名稱>.<tailnet>.ts.net/api/v1/webhooks/apple-pay`。`tailscale serve status` 可查看目前設定，`tailscale serve reset` 會關閉全部 serve／funnel。

閘道後方所有請求看起來都來自同一來源 IP，因此限流實際上是全域的，個人使用足夠。

## 3. 建立捷徑自動化

「捷徑 → 自動化 → 新增 → 交易（Transaction）」，選要觸發的卡片，設為「立即執行」，然後建立以下動作：

1. **文字**：用捷徑輸入組出一行 JSON：

   ```json
   {"amount":"[金額]","merchant":"[商家]","card":"[卡片或票卡]","occurred_at":"[目前日期 ISO 8601]","client_id":"[目前日期 ISO 8601]-[金額]"}
   ```

   - `occurred_at` 用「格式化日期 → ISO 8601、包含時間」，一定要帶時區（例如 `2026-12-24T12:30:05+08:00`），沒時區會被拒絕。
   - `client_id` 是冪等鍵。同一筆重送不會重複入帳，而且不受 ±2 分鐘去重窗口限制。
2. **附加到文字檔**：附加到 `Shortcuts/pending_tx.jsonl`（每筆一行，記得勾「新增一行」）。
3. **取得檔案**：讀取 `pending_tx.jsonl`。
4. **取得 URL 內容**：設定如下。
   - URL：`…/api/v1/webhooks/apple-pay/batch`
   - 方法：`POST`
   - 標頭：`X-API-Key: wos_…`、`Content-Type: application/x-ndjson`
   - 要求本文：「檔案」→ 步驟 3 的檔案
5. **如果**回應包含 `received`：**儲存檔案**，用空文字覆寫 `pending_tx.jsonl`。

收不到訊號時，步驟 4 會失敗並中止捷徑，但交易已經寫進步驟 2 的檔案，下一次刷卡會連同舊資料一起補送。重送安全，靠的是 `client_id` 去重加上 ±2 分鐘指紋去重。也可以另做一個只有步驟 3–5 的「補傳」捷徑手動執行。

只需要單筆、不在意離線時，可以直接 POST `…/apple-pay`，本文是同一行 JSON，`Content-Type: application/json`。

## 欄位

| 欄位 | 必填 | 說明 |
| --- | --- | --- |
| `amount` | ✓ | 字串或數字。接受 `NT$1,234`、`$85`、`85元`、全形數字。負數或括號代表退款／收入。不接受 0 與超過 1 億 |
| `merchant`（或 `name`） | ✓ | 原始商家名稱。後端正規化（去錢包前綴、分店、店號）後才比對記憶 |
| `card` | | 對應帳戶的 `card_aliases` |
| `occurred_at` | | ISO 8601 帶時區。省略則用伺服器收到的時間。不可晚於現在 10 分鐘以上 |
| `client_id` | | ≤64 字元，冪等鍵 |
| `note` | | 備註 |

不認識的欄位會被忽略，不會因此拒收這筆付款。

## 回應

- 單筆：`202 {"id": "...", "status": "accepted" | "duplicate"}`
- 批次（≤200 筆、≤256 KB）：`202 {"received", "accepted", "duplicates", "invalid", "results": [...]}`。單筆格式錯誤只標記為 `invalid`，不影響其他筆。
- 金鑰錯誤或已撤銷：`401`。

## 測試

```bash
curl -s -X POST https://<host>.ts.net/api/v1/webhooks/apple-pay \
  -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"amount":"NT$85","merchant":"星巴克 信義店","card":"測試卡","client_id":"t-1"}'
```

送出後約 3 秒，前端「待確認」或「記帳」頁就會看到這筆交易。測完記得在「記帳」頁刪掉，並撤銷測試金鑰。
