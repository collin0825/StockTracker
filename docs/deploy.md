# 自動部署

> 正式環境是 Windows Server，安裝與搬家步驟見 [部署到 Windows Server](windows-server.md)。正式版在那裡執行，開發用的 Mac 不執行它；Mac 上的試用網站見 [在 Mac 上試用](local-dev.md)。

## CD 怎麼運作

整個開發到上線分成三個環境：**Mac 的 `feature`**、**Mac 的 `dev`**、**Windows 正式主機**。合併到 `main` 不會自動更新主機，必須等你手動按「部署到主機」。

```text
本機修改程式（feature）──PR──▶ dev ──PR──▶ main ──你按「部署到主機」──▶ Windows 正式主機
    │                           │            │              │                  │
    ▼                           ▼            ▼              ▼                  ▼
Mac :8288                  GitHub CI    GitHub CI      deploy.yml         主機 systemd
scripts/local.sh           發佈 :dev     發佈 :main     scripts/           每 5 分鐘執行
讀 ~/.wealth-os/feature.env    │        與 :sha-…      release.py         deploy.py run
                               ▼                       把 :latest         拉 :latest → 備份
                           Mac launchd                 指到該版本          → 更新 → 健康檢查
                           每 5 分鐘執行                                   （失敗自動退回）
                           local.sh dev update
                           Mac :8188
                           讀 dev.env + safe.env
```

### 每個環境用哪個設定檔

| 環境 | 執行位置 | 實際設定檔（不進 Git） | Git 裡的範本 | 預設網站埠（`WEB_PORT`） | 怎麼更新 |
| --- | --- | --- | --- | --- | --- |
| `feature` | Mac | `~/.wealth-os/feature.env`（專案捷徑 `config/feature.env`） | `config/feature.env.example` | `8288` | 自己執行 `sh scripts/local.sh feature up` |
| `dev` | Mac | `~/.wealth-os/dev.env`（專案捷徑 `config/dev.env`，再用 `~/.wealth-os/local/safe.env` 覆蓋） | `config/dev.env.example` | `8188` | 合併到 `dev` 後由 Mac 定時器每 5 分鐘自動拉 `:dev` |
| 正式版 | Windows 主機（WSL Ubuntu） | `/root/.wealth-os/.env`（這就是主機的 `prod.env`） | `config/prod.env.example` | `8088`（未填時用預設值） | 合併到 `main` 後按「部署到主機」，主機定時器每 5 分鐘拉 `:latest` |

有三個重點要特別留意：

- **主機的 `/root/.wealth-os/.env` 是正式機設定檔，範本為 `config/prod.env.example`**：對外連接埠（`WEB_PORT` 等）與 Ollama 位址（`OLLAMA_BASE_URL`）都由各自的設定檔控制；沒填連接埠時會沿用 `compose.yaml` 的預設值，主機不需為了範本更動任何設定。
- **排程和 Telegram 的實際開關在網站（資料庫）裡**：設定檔裡的 `SCHEDULER_ENABLED`、`TELEGRAM_ENABLED` 等只是**第一次啟動空資料庫時的初始值**；系統上線後要開關排程或改 bot，請直接到網站頁面操作。
- **Mac 的 `dev` 會用 `safe.env` 蓋掉正式設定裡的危險項目**：啟動 `dev` 時，`scripts/local.sh` 會疊上 `~/.wealth-os/local/safe.env`，強制關閉 Telegram、排程、付費雲端模型（`ALLOW_PAID_LLM=false`），並換成獨立的資料庫密碼與憑證加密金鑰、清空所有 bot token 與 API Key，避免和正式機搶 bot 或重複寄送報告。

### 每一步對應的檔案

| 步驟 | 對應檔案 | 負責做什麼 |
| --- | --- | --- |
| 設定檔範本與產生 | `config/feature.env.example`、`config/dev.env.example`、`config/prod.env.example`、`scripts/configure.sh`、`scripts/configure.py` | 說明每個變數用途，並在首次執行時建立設定檔、補齊隨機密碼與金鑰 |
| 服務與連接埠定義 | `compose.yaml`、`scripts/local/compose.yaml` | 定義所有容器與 `${WEB_PORT:-8088}` 等可調連接埠；Mac 試用版只開網站埠並限制記憶體 |
| CI 檢查與發佈映像 | `.github/workflows/ci.yml` | PR 與推送 `dev`／`main` 時跑後端、前端、容器與瀏覽器測試，通過後推映像到 GHCR（`:dev`、`:main`、`:sha-…`，**不會動 `:latest`**） |
| 點選上線版本 | `.github/workflows/deploy.yml`、`scripts/release.py` | 你按「部署到主機」時檢查版本在 `main` 上、測試全過、五個映像齊全，再把 `:latest` 指過去 |
| 主機自動拉取與監看 | `scripts/deploy.py`（由主機 systemd 定時器執行） | 主機每 5 分鐘主動問 GHCR `:latest`；有新版就先備份再更新、驗收，失敗自動退回上一版，同時負責主機斷線告警 |
| Mac 試用環境與自動更新 | `scripts/local.sh`、`scripts/local/clean.sql` | 啟動 `feature`／`dev`、匯入正式副本時清除所有憑證與登入紀錄，並用 Mac launchd 每 5 分鐘更新 `dev` |

---

上線分成三步，**合併到 `main` 不會更新主機**：

1. **開 PR**，等檢查通過。
2. **你同意並合併到 `main`**。GitHub 再檢查一次並產生這一版的映像，約 6 到 15 分鐘。
3. **你按「部署到主機」**。主機約 5 分鐘內更新。

主機**主動去拉**映像，不需要對外開放任何連接埠，GitHub 上也沒有這台主機的任何憑證。

```
合併進 main ─▶ GitHub Actions 檢查與發佈映像 ─▶ GHCR :main、:sha-…
你按「部署到主機」 ─▶ 確認這一版可以用 ─────────▶ GHCR :latest
                                                  ▲ 每 5 分鐘詢問一次
主機定時器 ─▶ scripts/deploy.py run ───────────────┘
   發現新版本 → 等五個映像都到齊 → 下載 → 備份資料庫 → 啟動 → 健康檢查
                                                              └ 失敗 → 回復上一版
```

## 怎麼按部署

**電腦**（「Run workflow」要按兩次）

1. 開 [部署到主機](https://github.com/collin0825/StockTracker/actions/workflows/deploy.yml)，並登入 GitHub。
2. 按右邊的 **Run workflow** 展開選單。
3. 「Use workflow from」維持 `main`，版本**留空**。
4. 按選單裡綠色的 **Run workflow**。

> **不要對舊的部署紀錄按「Re-run all jobs」**：那會重跑當時那一版的程式碼，不會部署剛合併的新版。每次上線都要從 Workflows 清單進入「部署到主機」重新按兩次 **Run workflow**。
>
> 若是 PR 的自動檢查因暫時性問題失敗，才點進該次檢查頁面按右上角的 **Re-run failed jobs**。完整上線與確認流程見 [使用手冊：更新到新版](../README.md#12-更新到新版)。

**手機**：安裝 GitHub App 並登入，開這個專案 → **Actions** → **Workflows** → **部署到主機** → 執行。`main` 與版本的填法和電腦相同。

等一分鐘左右，結果會出現在那次執行的頁面：

| 顯示 | 意思 |
| --- | --- |
| 綠色「已選定 sha-…」 | 主機約 5 分鐘內會先備份再更新，更新成功或失敗都由告警 bot 通知 |
| 「還在檢查」 | 剛合併，映像還沒做好，等檢查完成再按一次 |
| 「檢查沒有通過」「缺少映像」 | 這一版不能用，主機不受影響 |

按下後，程式會先確認這一版在 `main` 上、檢查通過、五個映像都有主機能用的版本，才會更動（`scripts/release.py`）。任何一項不符合就停下來，主機維持原樣。

### 換回舊版本

在「版本」填舊版的提交編號，例如 `860a3e5`，再按一次。

**中間改過資料庫就不能這樣退**，按鈕會拒絕並說明原因：資料庫結構不會跟著程式退回，舊程式也認不得新的結構。這時在主機執行 `deploy.py rollback`，它會用上一版的程式搭配現在的資料庫，新增的資料都會保留。

同一個版本在主機上失敗過，或是用 `rollback` 退掉，再按一次按鈕不會重裝。要重試，在主機執行 `deploy.py run --force`。

## 安裝

> Windows 正式主機是由 `scripts/windows/setup.ps1` 透過 `--from` 自動安裝（見 [部署到 Windows Server](windows-server.md)），主機上沒有專案資料夾，設定檔就是 `/root/.wealth-os/.env`。下面這段指令適用於**在有專案目錄的 Linux／macOS 主機**手動安裝自動部署。

```bash
python3 scripts/deploy.py install
```

這會：

- 建立 `~/.wealth-os/`（只有你的帳號能讀；Windows 正式主機的 WSL 裡以 root 執行，所以是 `/root/.wealth-os/`），放設定、`.env` 的副本、備份與紀錄。
- 建立每 5 分鐘執行一次的定時器：macOS 用 launchd；Linux 用 systemd，以 root 安裝時是系統服務，不需要登入，否則是使用者服務。

不直接讀專案裡的 `.env` 與腳本，是因為 macOS 的背景工作不一定有權限讀外接磁碟，而且磁碟可能沒掛載。只有在「用專案目錄管理、且安裝時以 `--env-file` 指定外部來源檔」的主機，改完來源檔後才要執行 `sync-env` 把設定同步到 `~/.wealth-os/.env`。**透過 `--from` 搬家的 Windows 正式主機沒有專案來源檔，直接編輯 `/root/.wealth-os/.env` 即可，不要執行 `sync-env`**（它只會把記錄的來源檔覆蓋過來，且不會重建容器）。

| 選項 | 預設 | 說明 |
| --- | --- | --- |
| `--channel` | `latest` | `latest` 是你按「部署到主機」選定的版本；`dev` 跟 `dev` 分支，適合測試機；`none` 只監看，不更新 |
| `--interval` | `300` | 檢查間隔（秒） |
| `--env-file` | 專案根目錄的 `.env` | 要複製的來源設定檔（改完來源檔後才需 `sync-env`） |
| `--from` | — | 接手另一台主機用 `scripts/export.sh` 打包的資料夾，首次部署時匯入；會直接把設定寫入 `~/.wealth-os/.env` |

重新執行 `install` 時，沒有指定的選項沿用原本的設定。

## 日常操作

Windows 正式主機在 PowerShell 執行時，請在前面加上 `wsl -d wealth-os -u root --`，並把 `scripts/deploy.py` 換成 `/root/.wealth-os/deploy.py`（見 [部署到 Windows Server](windows-server.md#日常操作在伺服器上)）：

```bash
python3 scripts/deploy.py status      # 目前版本、上一版、失敗紀錄
python3 scripts/deploy.py run         # 立刻檢查一次（有新版本才會更新；沒有新版本時不會重建容器）
python3 scripts/deploy.py run --force # 連先前失敗或手動退掉的版本也重試（相同版本仍不會重建）
python3 scripts/deploy.py rollback    # 回到上一版
python3 scripts/deploy.py sync-env    # 僅限有外部來源檔的主機：從安裝時記下的 env_file 覆蓋到 ~/.wealth-os/.env（不重建容器）
python3 scripts/deploy.py mute 8      # 計劃性停機：8 小時內不送主機監看訊息，0 = 恢復
python3 scripts/deploy.py uninstall   # 停止自動部署，服務與資料不受影響
tail -f ~/.wealth-os/deploy.log
```

- **改完主機設定檔怎麼生效**：沒有新版本時，`deploy.py run`（含 `--force`）發現版本沒變就會直接結束，**不會重建容器**。改完 `/root/.wealth-os/.env` 要立刻套用，請用目前版本的 `compose-<tag>.yaml` 手動重建容器，完整指令見 [使用手冊：平常操作與改完設定檔怎麼生效](../README.md#平常操作與改完設定檔怎麼生效)；否則會等到下一次發佈新版本時才一起套用。
- `rollback` 之後，被退掉的版本不會再自動裝回來，有更新的版本時才會繼續。
- 改了 `scripts/deploy.py` 本身，要再執行一次 `install` 才會更新主機上的副本。
- 自動部署啟用後，在專案目錄執行 `podman compose up --build` 會換回本機建置的映像，直到下一個新版本發佈。

## 失敗時會發生什麼

- **下載或備份失敗**：什麼都不動，下次再試。
- **啟動或健康檢查失敗**：保存容器紀錄到 `~/.wealth-os/last-failure.log`，再用上一版的映像啟動。同一個壞版本不會自動重試。
- **資料庫不會自動還原**：退回程式時，資料庫維持在新版結構，部署期間新增的資料也都保留。
- 每次部署前的備份在 `~/.wealth-os/backups/`（Windows 正式主機在 `/root/.wealth-os/backups/`），保留最近 5 份，並確認過可以讀取。需要還原時手動執行（Windows 主機在 WSL 裡把 `podman` 換成 `docker`、`~/.wealth-os` 換成 `/root/.wealth-os`）：

```bash
# 會丟掉備份之後的所有資料。先停止其他服務，重建資料庫，再還原與啟動。
podman ps --format '{{.Names}}' | grep '^twstock-research-' | grep -v postgres > /tmp/wos-services
xargs podman stop < /tmp/wos-services
podman exec twstock-research-postgres-1 dropdb -U twstock --maintenance-db postgres --force twstock
podman exec twstock-research-postgres-1 createdb -U twstock --maintenance-db postgres twstock
podman exec -i twstock-research-postgres-1 pg_restore -U twstock -d twstock --no-privileges --exit-on-error < ~/.wealth-os/backups/檔名.dump
podman start -a twstock-research-migrate-1   # 重新建立程式用的資料庫角色與權限，少了這一步程式會連不上
xargs podman start < /tmp/wos-services
```

這些是部署前的備份，沒有加密，和每天的自動備份分開保留。每天的備份、還原指令 `deploy.py restore` 與異地存放見 [備份與還原](backup.md)。

這些備份和資料庫在同一台機器上，**不能取代異地備份**。備份含有全部帳務資料，`.env` 含有所有金鑰，請勿放進雲端同步資料夾。

## 寫資料庫遷移的規則

自動回復要能成功，舊程式就必須能在新結構上執行：

- 同一版只能**新增**：可為空的欄位、有預設值的欄位、新資料表、新索引。
- 刪除、改名、改型別或加上 `NOT NULL` 要拆成兩版：先讓程式不再使用，下一版再刪。
- 在 `ledger` 或 `wealth` 新增資料表時，同時在 `core/rls.py` 決定它屬於哪個空間，否則測試會失敗。政策會在遷移前自動移除、遷移後重建，遷移裡不用處理。
- 不要在遷移裡自行提交交易，例如 `autocommit_block` 或 `CREATE INDEX CONCURRENTLY`。移除政策、遷移與重建政策是同一個交易，失敗時才能全部退回；中途提交會讓資料表停在沒有政策的狀態。

## 補回資料列的隔離規則

收到「帳本資料表少了隔離規則」的告警時，在主機上重新執行一次 `migrate`，其他服務不用停：

```bash
podman start -a twstock-research-migrate-1   # Windows 主機把 podman 換成 docker
```

它會重建資料庫角色與所有規則，不會更動資料。約 1 分鐘後會收到告警解除。正常的更新不會讓規則消失，更新失敗也不會；出現這個告警，通常是有人直接用擁有者的身分改過資料庫。

## 實際演練（2026-12-24）

用獨立的專案名稱、連接埠、資料庫與本機映像庫，走完整流程：

| 情境 | 結果 | 網站中斷 |
| --- | --- | --- |
| 首次部署 A | 十二個服務全部啟動，健康檢查通過 | — |
| A → B（正常版本） | 備份後更新 | 約 16 秒 |
| B → C（程式無法啟動，且多一個遷移） | 自動回到 B，資料保留 | 約 21 秒 |
| 定時器再次執行 | 不重試 C | 0 |
| 手動 `rollback` 到 A | 成功，定時器沒有把它蓋掉 | — |
| 把部署前的備份還原到較新結構的資料庫 | 資料與結構都回到備份當時 | — |

更新時會短暫中斷，因為每個服務只有一份。Apple Pay 捷徑在這段時間送出會失敗，請使用[離線累積後補傳](apple-pay-shortcut.md)的設定。

## 主機監看

同一個計時器也負責容器自己無法回報的狀況：Docker／Podman 沒有執行、主要容器停止或網頁打不開時，用系統告警 bot 通知系統管理員的手機；部署成功與失敗也會通知。細節與限制見 [監控](observability.md#送到手機的系統告警)。

## 限制

- 在 macOS 上，主機要開機、已登入，而且 Podman machine 在執行。Podman 沒開時會跳過，等它啟動後再部署；**不會替你啟動 Podman**。
- 沒有驗證映像簽章，信任來自 GitHub 帳號：能寫入這個專案的人，就能合併與按部署。所以要為 `main` 開啟[保護規則](github-actions.md#main-的保護規則)，並為 GitHub 帳號開啟兩步驟驗證。
