# 登入與多使用者

Wealth OS 用帳號密碼登入。**每個帳號的選股與記帳完全分開**，管理員管理共用的系統設定。

## 哪些資料分開、哪些共用

| 每人獨立（以 `user_id` 隔離） | 共用（所有人可讀，只有管理員可改） |
| --- | --- |
| 自選股與排序（`watchlist_items`） | 行情、財報、事件、新聞與 RAG 段落 |
| 策略、版本、選股紀錄、成績單、AI 策略草稿 | 資料來源與網站、排程、Agent 與事件 |
| 回測、模擬帳戶（委託、持倉、現金） | 模型設定、成本預算、記帳 AI 路由與門檻 |
| 條件監控規則與觸發紀錄、研究筆記 | Telegram、資料保存、研究報告 |
| 記帳：帳戶、分類與預算、交易、對帳、商家記憶、Apple Pay 金鑰 | |
| 持股、淨值快照、AI 財務顧問問答 | |
| 背景工作（只看得到自己發起的；管理員看得到全部） | |

- 存取別人的資料一律回 404，與「不存在」無法區分。管理員**也看不到**其他人的記帳與選股，只能管理帳號。
- 新帳號自動建立預設記帳分類與四套策略範本，其餘從空白開始。
- `instruments.watched` 代表「至少有一人關注」。共用的資料蒐集（歷史補抓、來源同步）用它決定抓哪些股票，所以不會洩漏是誰在關注。
- **系統擁有者**是最早建立、目前仍啟用的管理員。共用的 Telegram 研究報告使用他的自選股與策略；預算提醒也只發他的，因為 Telegram 只有一個聊天室。其他人的資料不會出現在 Telegram。

## 角色

| 角色 | 可以做的事 |
| --- | --- |
| `member` 一般使用者 | 讀取共用資料；完整管理自己的自選股、策略、回測、模擬帳戶、監控、筆記、記帳、持股、顧問問答、Webhook 金鑰與存取權杖 |
| `admin` 管理員 | 上述全部，加上變更共用設定（來源、排程、模型、Telegram、記帳 AI 路由、保存期限、重建向量），以及管理帳號 |

權限由後端 `app/core/auth.py` 的 `enforce()` 統一判斷：寫入路徑不在白名單（`MEMBER_WRITE`）的，一律需要管理員。前端只是依角色隱藏選單。

## 第一次登入

```bash
python3 scripts/configure.py      # 在 .env 產生 INITIAL_ADMIN_PASSWORD（只補空值）
podman compose up -d --build
```

1. 開啟 <http://127.0.0.1:8088>，帳號 `admin`，密碼是 `.env` 的 `INITIAL_ADMIN_PASSWORD`。
2. 系統會強制你改成自己的密碼。改完後 `.env` 裡的初始密碼就不再有作用：只有在資料庫完全沒有帳號時才會用它建立管理員。
3. 第一位管理員會**接收升級前的所有資料**：舊策略、回測、監控規則、草稿、自選股與記帳（`claim_legacy`）。

也可以不設初始密碼，改用命令列建立管理員：

```bash
podman compose exec api python -m app.core.users create-admin 你的帳號   # 互動式輸入密碼
```

## 帳號管理

到「帳號 → 使用者管理」（僅管理員可見）：

- **新增使用者**：設定帳號、角色與臨時密碼（可一鍵產生）。對方第一次登入必須改密碼。
- **重設密碼**：同時登出該帳號所有裝置，下次登入須改密碼。
- **停用**：立即登出所有裝置，Webhook 金鑰與存取權杖一併失效。資料保留，可以再啟用。
- **解鎖**：解除錯誤次數過多造成的鎖定。
- **刪除**：要再輸入一次帳號名稱確認，會**永久刪除該帳號的全部個人資料**，無法復原。
- 系統至少要保留一位啟用中的管理員；不能停用、降級或刪除自己。

每個人都可以在「帳號 → 帳號與登入」：

- 變更顯示名稱與密碼（變更後會登出其他裝置）。
- 查看與撤銷登入裝置。
- 建立存取權杖給 MCP 或腳本使用。
- 查看自己的登入紀錄。

命令列維護：

```bash
podman compose exec api python -m app.core.users list
podman compose exec api python -m app.core.users reset-password NAME   # 忘記密碼時
podman compose exec api python -m app.core.users unlock NAME
```

## 安全設計

- **密碼**：scrypt（N=2¹⁴、r=8、p=1、16 bytes salt）。長度 10–128、不可包含帳號名稱，常見密碼會被拒絕。
- **Session**：
  - 隨機 `sess_…` 放在 `wos_session` cookie，屬性為 `HttpOnly`、`SameSite=Strict`、`Path=/`。透過 HTTPS 進來時（看 `X-Forwarded-Proto`）會自動加上 `Secure`；`COOKIE_SECURE=true` 可強制開啟。
  - 資料庫只存 SHA-256。登出時在伺服器端撤銷，不只是清掉 cookie。
- **CSRF**：cookie 驗證的寫入請求必須帶 `X-Requested-With: wos`。前端會自動加，跨站表單送不出這個標頭。
- **有效期**：一般登入 `SESSION_HOURS=12` 小時，閒置超過同樣時間就失效。勾「保持登入」為 `SESSION_REMEMBER_DAYS=30` 天，閒置 `SESSION_REMEMBER_IDLE_DAYS=7` 天失效。
- **暴力破解**：
  - 同一帳號連續錯 5 次，鎖定 15 分鐘。
  - 同一 IP 在 15 分鐘內失敗 20 次，暫停該 IP 登入。
  - 帳號不存在時仍會執行一次 scrypt，避免從回應時間猜出帳號。
  - 指標 `auth_login_total{result}`，告警 `LoginFailuresHigh`，見 [監控](observability.md)。
- **稽核**：`core.login_events` 記錄登入成功與失敗、登出、改密碼、重設、帳號異動與權杖建立，包含 IP 與 User-Agent。
- **存取權杖**（`wpat_…`）：
  - 權限等同其擁有者，只顯示一次，資料庫只存雜湊，可設定到期日並隨時撤銷。
  - 不能用權杖來建立新權杖，也不能用它變更密碼。
- **`APP_TOKEN`**：給機器使用的舊權杖，身分是系統擁有者。人員登入請使用帳號密碼。
- **WebSocket**：瀏覽器的 session cookie 會隨 handshake 送出；腳本可以在第一則訊息帶 `token`（權杖或 `APP_TOKEN`）。

## 開放到 Tailscale 之前

服務預設只綁 `127.0.0.1`。要用 `tailscale serve` 開放 8088 給自己的 tailnet：

- 確認所有帳號都已經改成自己的密碼。
- 可以設定 `COOKIE_SECURE=true`。
- Apple Pay 仍建議走只放行 webhook 的 `webhook-gateway`（見 [Apple Pay 捷徑](apple-pay-shortcut.md)），**不要**用 Funnel 公開 8088。
