# 部署到 Windows Server

正式環境執行在 Windows Server，這台 Mac 只用來開發。映像全部是 Linux，而 Docker Desktop [不支援 Windows Server](https://docs.docker.com/desktop/setup/install/windows-install/)，所以做法是：

```
合併到 main ─▶ GitHub Actions ─▶ GHCR :latest
                                   ▲ 每 5 分鐘詢問，不開對外連接埠
Windows Server
  └ WSL2 專用 Ubuntu「wealth-os」
      ├ Docker Engine：網站、API、worker、資料庫、Prometheus、Grafana
      └ systemd 計時器：scripts/deploy.py（更新、備份、失敗時退回、監看）
```

Windows 不用安裝 Python 或 Docker。

> **狀態（2026-12-25）**：Linux 端與搬資料已在隔離的 Ubuntu 24.04 實際演練（見文末）。`setup.ps1` 只做過語法與設定檔合併測試，**還沒在真正的 Windows Server 執行過**，尤其要確認「重開機且沒人登入時會自動啟動」。

## 需求

| 項目 | 需求 |
| --- | --- |
| Windows | Server 2022 或 2025（[官方支援 WSL2](https://learn.microsoft.com/windows/wsl/install-on-server)）。2019 請用下方的 Hyper-V |
| 虛擬化 | BIOS 已開啟。如果伺服器本身是虛擬機，要開巢狀虛擬化 |
| 記憶體 | 留給這套系統至少 4 GB。WSL 預設最多使用一半的實體記憶體 |
| 網路 | 連得到 `ghcr.io`、`api.telegram.org`，以及 `.env` 裡的 Ollama |

## 步驟

**順序很重要。** 兩台主機同時執行時，報告會重複寄送，帳務也會分岔。

1. **確認 Mac 不會自己更新**（已設定）。`python3 ~/.wealth-os/deploy.py status` 的 `channel` 要是 `none`，否則合併到 `main` 後新版會先裝到 Mac。
2. **合併**：功能分支 → `dev` → `main`，等 GitHub Actions 發佈 `:latest`。
3. **準備伺服器**：把 `scripts/windows/` 複製過去，用系統管理員身分的 PowerShell 執行。第一次可能要求重新開機，開機後再執行一次。

   ```powershell
   powershell -ExecutionPolicy Bypass -File setup.ps1
   ```

4. **在 Mac 打包**，停機從這裡開始。資料夾要放在內建硬碟；外接碟的 ExFAT 無法限制誰能讀取，程式會拒絕。

   ```bash
   sh scripts/export.sh ~/wealth-os-move
   ```

   它會停止資料庫以外的服務、匯出資料庫、記錄每張表的筆數、複製 `.env`，並關閉這台 Mac 的監看計時器。中途失敗會把服務重新啟動。
5. **複製整個資料夾到伺服器**，例如用遠端桌面或 `scp -r`，不要用雲端硬碟或通訊軟體傳。然後在伺服器的那個資料夾再執行一次 `setup.ps1`。它會匯入到空的資料庫，逐表核對筆數後才啟動。
6. **驗收**：登入、帳務筆數、AI 分類、發送測試告警；**重新開機且不登入**，幾分鐘後網站仍要打得開。
7. **刪除兩邊的搬家資料夾**。裡面有全部帳務資料與金鑰。

要退回 Mac：先在伺服器停止服務，再執行 `export.sh` 最後印出的那行 `podman start …`。切換後新增的資料不會回到 Mac，所以要儘早驗收。

## 從其他裝置連線

網站只開在伺服器的 `127.0.0.1:8088`。建議在伺服器安裝 Tailscale 後執行 `tailscale serve --bg 8088`，手機和 Mac 就能用 HTTPS 連線，不必開放連接埠。先看 [開放到 Tailscale 之前](auth.md#開放到-tailscale-之前)。

## 日常操作（在伺服器上）

```powershell
wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py status
wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py rollback
wsl -d wealth-os -u root -- tail -f /root/.wealth-os/deploy.log
```

設定檔是 `/root/.wealth-os/.env`。部署前的備份在 `/root/.wealth-os/backups/`，每天的自動備份在底下的 `daily/`。兩者都和資料庫在同一台機器上，而且在 WSL 的虛擬硬碟裡；建議把每天的備份改放到另一顆硬碟，例如在設定檔加上 `BACKUP_DIR=/mnt/d/WealthOS-Backups`，並另外保管兩把金鑰（見 [備份與還原](backup.md)）。其他行為見 [自動部署](deploy.md)。

## `setup.ps1` 對 Windows 做了什麼

- 沒有 WSL 時安裝它；安裝一個名為 `wealth-os` 的 Ubuntu 24.04，不影響其他 WSL 系統。
- 在使用者的 `.wslconfig` 設定 `instanceIdleTimeout=-1` 與 `vmIdleTimeout=-1`，其他設定保留，原檔備份為 `.wslconfig.before-wealth-os`。沒有這兩項，WSL 會在閒置約 15 秒後停止，[systemd 服務也擋不住](https://learn.microsoft.com/windows/wsl/systemd)。
- 建立工作排程器工作「Wealth OS」：開機時以目前使用者的身分啟動，不需要登入，也不儲存密碼。
- 只有加入 `database.dump` 的資料夾才會匯入資料；重複執行不會覆蓋已經安裝的系統。

移除：在工作排程器刪除「Wealth OS」，再執行 `wsl --unregister wealth-os`。**後者會刪除裡面的資料庫與備份。**

## 備案：Hyper-V 虛擬機

適用於 Windows Server 2019，或 WSL2 在無人登入時無法穩定執行的情況。建立一台 Ubuntu Server 24.04 虛擬機（2 顆以上 CPU、6 GB 記憶體、自動啟動），把搬家資料夾複製進去後執行：

```bash
sudo sh setup.sh "$PWD"
```

## 演練紀錄（2026-12-25）

在隔離、斷網的 Ubuntu 24.04 上，用實際映像與正式資料庫的副本執行，結束後已全部刪除：

| 情境 | 結果 |
| --- | --- |
| 全新 Ubuntu 執行 `setup.sh` | Docker 29.1 安裝完成，約 14 秒 |
| 匯入並首次啟動 | 51 張表、1,003,766 筆逐表一致；11 個服務約 40 秒全部啟動；加密的設定可以解開 |
| 重新開機 | 服務自動恢復 |
| 發佈新版 | 先備份再更新，約 30 秒 |
| 重複執行 `setup.sh`／`install --from` | 不覆蓋既有資料 |
| `export.sh` 匯出成功，再由乾淨的主機匯入 | 筆數一致，正常啟動 |
| 匯出途中 `pg_dump` 失敗 | 原本的服務自動重新啟動，不留下不完整的檔案 |
| `:latest` 尚未發佈就匯出 | 拒絕執行，服務不受影響 |
