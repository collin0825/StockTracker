# 部署到 Windows Server

正式環境執行在 Windows Server，這台 Mac 只用來開發。映像全部是 Linux，而 Docker Desktop [不支援 Windows Server](https://docs.docker.com/desktop/setup/install/windows-install/)，所以做法是：

```
合併到 main ─▶ GitHub Actions 檢查 ─▶ 你按「部署到主機」 ─▶ GHCR :latest
                                                                 ▲ 每 5 分鐘詢問，不開對外連接埠
Windows Server
  └ WSL2 專用 Ubuntu「wealth-os」
      ├ Docker Engine：網站、API、worker、資料庫、Prometheus、Grafana
      └ systemd 計時器：scripts/deploy.py（更新、備份、失敗時退回、監看）
```

Windows 不用安裝 Python 或 Docker。

> **狀態（2026-12-25）**：正式環境已搬到一台 Windows 11 企業版主機，Mac 上的正式版已停止。實際執行過的指令、結果與日常操作見 [部署紀錄](deployment-log.md)。Windows Server 本身還沒有試過。

## 需求

| 項目 | 需求 |
| --- | --- |
| Windows | Server 2022 或 2025（[官方支援 WSL2](https://learn.microsoft.com/windows/wsl/install-on-server)）。2019 請用下方的 Hyper-V |
| 虛擬化 | BIOS 已開啟。如果伺服器本身是虛擬機，要開巢狀虛擬化 |
| 記憶體 | 留給這套系統至少 4 GB。WSL 預設最多使用一半的實體記憶體 |
| 網路 | 連得到 `ghcr.io`、`api.telegram.org`，以及設定檔（`/root/.wealth-os/.env`）裡的 Ollama |

## 步驟

**順序很重要。** 兩台主機同時執行時，報告會重複寄送，帳務也會分岔。

1. **確認 Mac 不會自己更新**（已設定）。`python3 ~/.wealth-os/deploy.py status` 的 `channel` 要是 `none`，否則新版會先裝到 Mac。
2. **合併並選定版本**：功能分支 → `dev` → `main`，等檢查完成，再[按「部署到主機」](deploy.md#怎麼按部署)發佈 `:latest`。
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

要退回 Mac：先在伺服器停止服務，再執行 `export.sh` 最後印出的那行 `podman start …`（完整指令見 [部署紀錄](deployment-log.md#退回-mac)）。切換後新增的資料不會回到 Mac，所以要儘早驗收。

## 從其他裝置連線

網站只開在伺服器的 `127.0.0.1:8088`。建議在伺服器安裝 Tailscale 後執行 `tailscale serve --bg 8088`，手機和 Mac 就能用 HTTPS 連線，不必開放連接埠。先看 [開放到 Tailscale 之前](auth.md#開放到-tailscale-之前)。

### 開放給自己和家人的裝置

> 還沒有執行過，要等部署時一起做並逐項確認。指令與規則取自 Tailscale 官方文件：[Serve](https://tailscale.com/kb/1242/tailscale-serve)、[分享主機](https://tailscale.com/kb/1084/sharing)、[存取規則](https://tailscale.com/kb/1337/policy-syntax)。

1. 在伺服器執行：

   ```powershell
   tailscale serve --bg 8088
   tailscale serve status
   ```

   網址是 `https://<主機名稱>.<tailnet>.ts.net`。取消：`tailscale serve --https=443 off`。`tailscale serve reset` 會清掉**全部**設定，包括 Apple Pay 用的那一個。
2. **不要對 8088 用 `tailscale funnel`**，那會把整個網站放上網際網路。Apple Pay 捷徑若要走 `webhook-gateway`，用另一個連接埠，例如 `tailscale serve --bg --https=8443 8089`。
3. 家人在自己的 tailnet 時，用「分享主機」把這台伺服器分享給他，不必讓他加入你的 tailnet。
4. **分享之前先限制存取規則。** 預設規則的來源是 `*`，官方文件寫明它包含分享進來的人，所以對方也連得到遠端桌面（3389）、Ollama（11434）等等。到 Tailscale 管理頁的 Access controls，把全開的那一條換成：

   ```json
   {
     "grants": [
       { "src": ["autogroup:member"], "dst": ["*"], "ip": ["*"] },
       { "src": ["autogroup:shared"], "dst": ["*"], "ip": ["tcp:443"] }
     ],
     "tests": [
       { "src": "family@example.com", "accept": ["100.100.100.100:443"], "deny": ["100.100.100.100:3389", "100.100.100.100:11434", "100.100.100.100:22"] }
     ]
   }
   ```

   第一條讓你自己的裝置照舊，第二條讓分享進來的人只能連 HTTPS。`tests` 的帳號與位址換成對方和伺服器的，存檔時 Tailscale 會檢查（如果不接受分享進來的帳號，就拿掉 `tests`，改用對方的手機實測）。原本若有別的規則，請保留需要的，只移除來源是 `*` 的那一條。

部署後逐項確認：

- [ ] 手機開得了 `https://….ts.net`，而且從手機連不到伺服器的 3389、11434（分享給家人後，用家人的手機再試一次）。
- [ ] 「使用者管理 → 註冊與登入方式」最下面的「你現在的連線」是 `100.` 開頭的位址，並寫著經由這台電腦上的代理。寫著有代理不在信任清單時，先照 [來源位址](auth.md#來源位址) 處理。
- [ ] 開啟 Tailscale 登入後重新整理，那一行會出現你的 Tailscale 帳號。
- [ ] 家人的手機看得到「以某某繼續」，中文名字顯示正常；登出後不會自動登入。
- [ ] 分享進來的人算不算免費方案的 6 人上限：官方文件沒有寫，要在管理頁的帳務頁面看實際人數。
- [ ] Android 手機從 Chrome 安裝本站、離線開啟都正常。
- [ ] iPhone 與 Android 各拍一張真的電子發票和一張沒有 QR code 的收據：能開相機、讀得到、確認後入帳。
- [ ] 用每家銀行真的電子帳單 PDF 各試一次（含密碼），再用 iPhone 與 Android 各拍一頁紙本帳單：加總相同、日期與店名正確，匯入後再傳一次會全部略過。版面讀錯時，記下是哪一家銀行。如果每個 PDF 都說「沒辦法安全地開啟」，是核心不支援 seccomp，見 [匯入信用卡帳單](ledger.md#匯入信用卡帳單)。
- [ ] Android「分享到 App」：還沒有做。加上 manifest 的 `share_target`（圖片與 PDF）之前，要先用真的手機確認只限 Tailscale 內網的網站能不能安裝成 App 並出現在分享選單；目前查不到可靠的說明，不要當成已支援。

## 日常操作（在伺服器上）

```powershell
wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py status
wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py rollback
wsl -d wealth-os -u root -- tail -f /root/.wealth-os/deploy.log
```

設定檔是 `/root/.wealth-os/.env`（範本 `config/prod.env.example`）；改完要立刻生效須依目前版本重建容器（`deploy.py run` 在沒有新版本時不會重建，完整指令見 [使用手冊：平常操作與改完設定檔怎麼生效](../README.md#平常操作與改完設定檔怎麼生效)）。部署前的備份在 `/root/.wealth-os/backups/`，每天的自動備份在底下的 `daily/`。兩者都和資料庫在同一台機器上，而且在 WSL 的虛擬硬碟裡；建議把每天的備份改放到另一顆硬碟，例如在設定檔加上 `BACKUP_DIR=/mnt/d/WealthOS-Backups`，並另外保管兩把金鑰。自動備份預設每天一次，可以在「資料庫與保存」改成每週或關閉（見 [備份與還原](backup.md)）。其他行為見 [自動部署](deploy.md)。

## `setup.ps1` 對 Windows 做了什麼

- 沒有 WSL 時安裝它（微軟的安裝檔，先核對簽章；在 SSH 裡也能執行）；安裝一個名為 `wealth-os` 的 Ubuntu 24.04，不影響其他 WSL 系統。
- 在使用者的 `.wslconfig` 設定 `instanceIdleTimeout=-1` 與 `vmIdleTimeout=-1`，並在沒有設定過時加上 `memory=6GB`，免得 WSL 和同一台的模型伺服器搶記憶體（要改用 `setup.ps1 -Memory 8GB`）。其他設定保留，原檔備份為 `.wslconfig.before-wealth-os`。沒有這兩項，WSL 會在閒置約 15 秒後停止，[systemd 服務也擋不住](https://learn.microsoft.com/windows/wsl/systemd)。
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
