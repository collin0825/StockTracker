# Telegram 接入與管理

到側欄「Telegram 通知」設定即可，無需修改程式。

1. 在 Telegram 開啟官方 [BotFather](https://t.me/BotFather)，使用 `/newbot` 建立自己的 Bot。
2. 將取得的 Token 貼入本應用，保持發送關閉並儲存。完整 Token 不會在讀取 API 回傳。
3. 開啟自己的 Bot，傳送 `/start`。回到管理頁按「載入最近對話」，選擇對應的 Chat ID，再儲存。群組須先加入 Bot；已有 Webhook 的 Bot 請手動填入 Chat ID，此版不修改 Webhook。
4. 「檢查連線」呼叫 `getMe` 與 `getChat`，不發送訊息；不代表一定具有群組發送權限，仍須實際測試。
5. 勾選允許發送並儲存，再手動按「發送測試訊息」。只發送固定測試文字至所設定的 Chat ID。
6. 在「排程管理」調整盤前報告、交付時間及交易日條件，最後啟用全域排程。預設目標 08:40，交付截止 08:50。

`getUpdates` 只用於使用者主動載入最近對話，不保存消息內容，也不輪詢收集聊天。若有其他程式使用同一 Bot，建議手動提供 Chat ID，以避免更新的消費語意彼此影響。

Token 使用 Fernet 驗證式加密保存於 PostgreSQL；主金鑰 `CREDENTIAL_ENCRYPTION_KEY` 存於本機 `.env`，由 `scripts/configure.py` 生成。備份資料庫時須另行備份此金鑰；遺失時需重新輸入 Token。前端 Token 輸入欄為密碼型態；後端不回傳明文、不在 HTTPX 日誌輸出含 Bot Token 的 URL。

管理頁設定優先於 `.env` 的舊設定，變更即生效，不需重啟。清除 Token 也會停用環境 Token 備援；請同時關閉發送。Telegram Outbox 會保存分段交付 ID；未知交付狀態需人工核對，不盲目重送。

API：`GET/PUT /api/v1/settings/telegram`、`POST .../chats`、`POST .../check`、`POST .../test`。正式報告由 `/api/v1/reports/{id}/send` 建立工作。

本次開發未使用真實 Telegram Token，也未對外發送訊息；加密、遮蔽、檢查與發送閘門採模擬 Bot API 驗證。介面依 [Telegram 官方 Bot API](https://core.telegram.org/bots/api) 實作。
