# 備份與還原

備份整個資料庫：記帳、淨值、帳號、行情、報告與設定都在裡面。操作在「系統管理 → 資料庫與保存」。

## 多久備份一次

| 自動備份 | 行為 |
| --- | --- |
| 每天（新安裝的預設） | 預設 04:00（台北時間），保留最近 7 天各一份，再往前 4 週各一份 |
| 每週 | 預設週日 04:00，保留最近 4 週各一份；改成每週後，下一次備份時會把同一週的多份整理成一份 |
| 關閉 | 只在按「立即備份」時備份；不補做、不告警，已有的自動備份不會刪除 |

關閉時，頁面會寫出「自動備份已關閉」和最近一次備份的時間。**關閉期間新增的資料沒有備份**，硬碟壞了就救不回來；開始認真記帳之後，建議至少選每週。換了頻率或時間，都從那一刻重新算，不會立刻補做或告警。

## 一定要另外保管的兩把金鑰

備份檔是加密的，**少了金鑰就打不開**。金鑰刻意不放進備份檔，也不會顯示在網站上。請現在就把這兩行抄到主機以外的地方，例如密碼管理器：

```bash
# Windows 正式主機（在主機 PowerShell 執行）
wsl -d wealth-os -u root -- grep -E '^(BACKUP|CREDENTIAL)_ENCRYPTION_KEY=' /root/.wealth-os/.env

# Mac 試用環境（對應 config/feature.env、config/dev.env）
grep -E '^(BACKUP|CREDENTIAL)_ENCRYPTION_KEY=' ~/.wealth-os/feature.env

# 從零安裝、直接用 Compose（在專案根目錄執行）
grep -E '^(BACKUP|CREDENTIAL)_ENCRYPTION_KEY=' .env
```

| 金鑰 | 用途 | 遺失的後果 |
| --- | --- | --- |
| `BACKUP_ENCRYPTION_KEY` | 打開備份檔 | 所有備份都救不回來 |
| `CREDENTIAL_ENCRYPTION_KEY` | 解開資料庫裡的 API 金鑰、Telegram Token 與帳單 PDF 密碼 | 帳務資料救得回來，但這些金鑰、Token 與密碼要重新輸入 |

畫面上的「金鑰識別碼」可以核對手上那把是不是目前用的，它不是金鑰本身。換掉 `BACKUP_ENCRYPTION_KEY` 之後，舊備份仍要用舊的那把打開。

## 備份怎麼做

- 由獨立的 `backup` 服務執行，只有它看得到備份資料夾；網站、其他背景工作都讀不到，所以網站也不提供下載。
- `pg_dump` 的輸出直接加密，**沒有加密的內容不會寫到磁碟**。先寫暫存檔，再解密並完整讀過一遍，通過了才換成正式檔名。失敗時舊的備份一份都不會少。
- 加密用 [age](https://age-encryption.org)，是公開的標準格式。沒有這套系統，用任何一台裝了 age 的電腦也能打開。
- 份數與時間可以改。手動備份另外留最近 3 份，不會擠掉自動備份。部署新版本之前的備份是另一組，互不影響（見 [自動部署](deploy.md)）。
- 主機在預定時間沒有開機，開機後會補做一次。關機很多天也只補一份。
- 檔名是 `wealth-os-日期-時間-daily.dump.age`，權限只有擁有者能讀。

### 放在哪裡

預設在主機的 `~/.wealth-os/backups/daily/`（Windows 正式主機在 `/root/.wealth-os/backups/daily/`）。**這和資料庫在同一台主機上，硬碟壞了會一起不見。** 要改到別的地方，在各環境的設定檔（正式主機 `/root/.wealth-os/.env`、從零安裝為專案根目錄 `.env`）設定：

```bash
BACKUP_DIR=/mnt/d/WealthOS-Backups   # 絕對路徑，不要放在專案目錄裡；資料夾要先建立
BACKUP_OFFSITE=true                  # 確定它在另一台裝置、或會同步出去時才設定；畫面上的提醒會跟著改
```

改完後讓設定生效：

- **Windows 正式主機**：改 `/root/.wealth-os/.env` 後，沒有新版本時 `deploy.py run` 不會重建容器；要立刻生效請依 [使用手冊：平常操作與改完設定檔怎麼生效](../README.md#平常操作與改完設定檔怎麼生效) 重建 `backup` 容器，否則會等下一次發佈新版本時才套用。
- **從零安裝、直接用 Compose**：執行 `podman compose up -d --force-recreate backup`（Docker 換成 `docker`）。

檔案已經加密，可以放進雲端同步資料夾，但金鑰不要放在同一個地方。舊位置的檔案不會自動搬過去。

### 什麼時候會收到告警

| 告警 | 條件 |
| --- | --- |
| `BackupFailed` | 有一次備份失敗 |
| `BackupOverdue` | 每天備份時超過 26 小時、每週備份時超過 7 天 2 小時沒有成功的備份，補做之後仍然沒有。關閉自動備份時不會告警 |
| `BackupSpaceLow` | 剩餘空間放不下 3 份備份，或少於 2 GB |

## 定期確認救得回來

這個指令把最近一次備份還原到臨時資料庫，逐一核對每個資料表的筆數，然後刪除臨時資料庫。正式資料不會被更動，但需要大約和資料庫一樣大的空間：

```bash
podman exec twstock-research-backup-1 python -m app.core.backup rehearse    # 用 Docker 的主機把 podman 換成 docker
```

`list` 列出所有備份，`check 檔名` 只檢查能不能解密和讀完。

## 還原

還原會用備份取代目前的資料庫，**備份之後的資料會不見**。原本的資料庫只是改名，不會刪除，所以可以反悔。

**Windows 正式主機**（在主機 PowerShell 執行），一個指令就會停止服務、還原、再重新啟動（其他自動部署主機改為直接執行 `python3 ~/.wealth-os/deploy.py restore …`）：

```powershell
wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py restore wealth-os-20261225-040003-daily.dump.age
```

**用原始碼執行的電腦**，在專案目錄：

```bash
podman compose stop $(podman compose config --services | grep -vE '^(postgres|migrate)$')
podman compose run --rm --no-deps backup python -m app.core.backup restore wealth-os-20261225-040003-daily.dump.age
podman compose up -d
```

備份必須在單獨的容器裡還原，不要用 `exec` 進入執行中的 `backup` 服務。還有服務連著資料庫時會拒絕執行，並且不更動任何資料。

舊版本的備份可以還原到新版本，啟動時會自動升級結構。確認沒問題後，再刪除原本的資料庫（名稱在還原的訊息裡）：

```bash
podman exec twstock-research-postgres-1 dropdb -U twstock twstock_before_20261225_101348
```

### 主機整台壞掉

1. 在新主機安裝（見 [部署到 Windows Server](windows-server.md)），或在新電腦照 README 啟動一次，產生空的系統。
2. 把新主機設定檔（Windows 主機 `/root/.wealth-os/.env`、從零安裝為專案根目錄 `.env`）裡的 `BACKUP_ENCRYPTION_KEY` 與 `CREDENTIAL_ENCRYPTION_KEY` 換成另外保管的那兩把。
3. 把備份檔放進備份資料夾，照上面的方式還原。之後用原本的帳號密碼登入。

### 沒有這套系統，只想拿出資料

```bash
printf '%s\n' 'AGE-SECRET-KEY-…' > key.txt
age -d -i key.txt wealth-os-20261225-040003-daily.dump.age > wealth-os.dump    # 之後用 PostgreSQL 18 的 pg_restore
```

解開的檔案沒有加密，用完請連同 `key.txt` 刪除。

## 已經演練過的情況

2026-12-25，在隔離的副本上使用正式資料（106 萬筆、資料庫 471 MB、備份檔 81 MB）：

| 情況 | 結果 |
| --- | --- |
| 從網頁按「立即備份」 | 5 秒完成，已確認可以讀取 |
| `rehearse` 還原到臨時資料庫 | 5 秒，60 個資料表的筆數全部相同 |
| 刪掉 10 萬筆行情後還原 | 筆數恢復，網站正常啟動 |
| 全新的資料庫主機，只有備份檔與金鑰 | 筆數相同，原本的帳號可以登入 |

自動測試另外涵蓋檔案被截斷或竄改、金鑰不對、空間不足、還原途中有服務連回來（`backend/tests/test_backup.py`）。**還沒在真的 Windows Server 與另一顆硬碟上試過。**
