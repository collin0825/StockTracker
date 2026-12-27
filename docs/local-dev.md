# 在 Mac 上試用

正式版只在 Windows 主機上執行。Mac 上另外有兩套試用的網站，資料庫、連接埠和設定都是分開的，做什麼都不會影響正式版。

| | feature | dev | 正式版 |
| --- | --- | --- | --- |
| 內容 | 這個資料夾裡正在改的程式 | 已合併到 `dev` 的程式 | 你按「部署到主機」選定的版本 |
| 網址（由 `WEB_PORT` 控制） | `http://localhost:8288`（預設） | `http://localhost:8188`（預設） | `http://<主機>:18088`（主機內預設 `8088`） |
| 資料 | 24 檔編出來的股票 | 正式資料的副本 | 真的資料 |
| 設定檔 | `~/.wealth-os/feature.env`（範本：`config/feature.env.example`；捷徑：`config/feature.env`） | `~/.wealth-os/dev.env`＋`~/.wealth-os/local/safe.env`（範本：`config/dev.env.example`；捷徑：`config/dev.env`） | 主機的 `/root/.wealth-os/.env`（範本：`config/prod.env.example`） |
| 帳號密碼 | `admin`，第一次的密碼在設定檔的 `INITIAL_ADMIN_PASSWORD` | 和正式版相同 | |
| 排程、Telegram、備份 | 沒有 | 沒有（由 `safe.env` 與清理腳本強制關閉） | 有（實際開關在網站資料庫裡） |
| AI | 預設關閉（要試再填 `OLLAMA_BASE_URL`） | 主機上的 Ollama；不會用付費的雲端模型 | 有 |
| 更新 | 自己執行 `feature up` | 每 5 分鐘檢查一次 | 你按下按鈕之後 |

兩個網址都只有這台 Mac 打得開。要同時登入兩個，其中一個把網址的 `localhost` 換成 `127.0.0.1`；用同樣的 `localhost`，登入一邊會讓另一邊登出。

```
feature ──PR──▶ dev ──PR──▶ main ──你按「部署到主機」──▶ 正式版
（Mac 8288）    （Mac 8188）
```

**不要在 Mac 上直接執行整套 `podman compose up`。** 那會啟動另一套正式版：兩邊搶同一個 Telegram bot，報告也會寄兩次。

### 舊檔名自動搬移與專案內捷徑

- **從舊檔名升級**：如果 `~/.wealth-os/` 還是舊的 `dev.env`（feature）與 `prod.env`（dev），`scripts/local.sh` 執行時會自動按順序把 `dev.env → feature.env`、`prod.env → dev.env`（保留原始內容與 600 權限、不覆蓋既有檔案），並同步更新定時器使用的 `~/.wealth-os/local/local.sh`。
- **專案內捷徑**：`scripts/local.sh` 會在 `config/` 建立 `config/feature.env` 與 `config/dev.env` 捷徑，連到 `~/.wealth-os/` 的對應檔（若已是真實檔案則不覆蓋）。這兩個檔已由 `.gitignore` 與 `.dockerignore` 排除，不會進 Git 也不會進映像。

## 開發時：feature

```bash
sh scripts/local.sh feature up       # 用這個資料夾的程式建置並啟動；改完程式再執行一次
sh scripts/local.sh feature logs api # 看紀錄
sh scripts/local.sh feature down     # 停止，資料保留
sh scripts/local.sh feature reset    # 停止，並刪掉資料
```

第一次執行會從 `config/feature.env.example` 自動建立 `feature.env`（內含 `WEB_PORT=8288`），密碼與金鑰都是隨機產生的。若既有設定檔少了 `WEB_PORT`，`scripts/local.sh` 會自動補上 `8288`（`dev` 則是補上 `8188`），不會動到其他設定。想改連接埠，直接改設定檔裡的 `WEB_PORT` 再重新啟動即可。

完整的 CD 流程與各環境設定檔對照見 [自動部署：CD 怎麼運作](deploy.md#cd-怎麼運作)。

## 合併之後：dev

```bash
sh scripts/local.sh dev up           # 下載並啟動
sh scripts/local.sh dev status
sh scripts/local.sh dev down         # 停止，資料保留；自動更新也會跟著暫停
sh scripts/local.sh dev install      # 安裝自動更新，改過 scripts/local.sh 之後要再執行一次
sh scripts/local.sh dev uninstall
```

`dev` 有新版本而且檢查通過時，會自動下載並換上。沒有啟動成功的版本不會一直重試，Mac 會跳出通知，紀錄在 `~/.wealth-os/local/dev/update.log`。

### 換成最新的正式資料

```bash
ssh <帳號>@<主機> 'wsl -d wealth-os -u root --exec sh -c "docker exec twstock-research-postgres-1 pg_dump -Fc --no-privileges -U twstock twstock | base64 -w 76"' \
  | tr -d '\r' | base64 -d | sh scripts/local.sh dev load
sh scripts/local.sh dev up
```

資料只經過 SSH，中間不存成檔案。先轉成文字再傳，是因為 Windows 會改動直接傳過來的二進位資料。這會**換掉**目前的副本，在 dev 裡試著輸入的東西會不見。

載入時會先清除這些內容，才允許啟動（`scripts/local/clean.sql`）：

- API 金鑰、Telegram bot 的 Token、帳單 PDF 密碼、連接外部工具的密碼
- 所有登入狀態、邀請連結、個人 Token、Apple Pay 的網址金鑰
- 還沒做完的工作，避免同一份報告再寄一次

這份副本也用另一把加密金鑰。只要還找得到任何一個加密過的值，載入就會失敗，並把整個副本刪掉。

**記帳與持股仍是真的資料**，所以這台 Mac 要有登入密碼，磁碟要加密。

## 記憶體

Podman 虛擬機共 3.6 GB，沒有 swap。每個容器都有上限。

| 狀態 | 還剩 |
| --- | --- |
| 只有 dev（約 700 MB） | 約 2.3 GB |
| dev 和 feature | 約 1.7 GB |

瀏覽器測試需要 1.5 到 2 GB。測試前先停掉 feature；還是不夠，就再執行 `dev down`。

## 檢查

```bash
sh scripts/test-local.sh
```

確認這兩套拿不到正式版的 Token 與金鑰、沒有開啟排程和 Telegram、不會用到正式版的資料，以及副本真的清乾淨了。GitHub 每次檢查也會執行。
