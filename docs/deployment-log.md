# 部署紀錄：搬到 Windows 主機（2026-12-25）

這裡記錄**實際執行過**的指令、在哪裡執行、結果如何，包括失敗的部分。一般步驟見 [部署到 Windows Server](windows-server.md)。

代號：`<主機>` 是 Windows 主機的區網位址，`<部署帳號>` 是安裝系統的 Windows 帳號，`<主要使用者>` 是平常登入那台主機的另一個帳號，`<Ollama 資料夾>` 是 Ollama 的安裝位置。

## 日常會用到的指令

在主機上用 `<部署帳號>` 開 PowerShell 執行。WSL 屬於安裝它的帳號，換成別的帳號會看不到 `wealth-os`。

| 要做什麼 | 指令 |
| --- | --- |
| 看目前版本與失敗紀錄 | `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py status` |
| 看服務有沒有在執行 | `wsl -d wealth-os -u root -- docker ps` |
| 看部署紀錄 | `wsl -d wealth-os -u root -- tail -n 50 /root/.wealth-os/deploy.log` |
| 看某個服務的紀錄 | `wsl -d wealth-os -u root -- docker logs --tail 100 twstock-research-api-1` |
| 重新啟動某個服務 | `wsl -d wealth-os -u root -- docker restart twstock-research-api-1` |
| 立刻檢查有沒有新版 | `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py run` |
| 退回上一版 | `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py rollback` |
| 計劃停機，8 小時內不送主機告警 | `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py mute 8` |
| 列出備份 | `wsl -d wealth-os -u root -- docker exec twstock-research-backup-1 python -m app.core.backup list` |
| 還原備份 | `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py restore <備份檔名>` |
| 停用自動更新，網站照常執行 | `wsl -d wealth-os -u root -- python3 /root/.wealth-os/deploy.py uninstall` |
| 停止整套系統 | `Stop-ScheduledTask 'Wealth OS'; wsl --terminate wealth-os` |
| 再啟動整套系統 | `Start-ScheduledTask 'Wealth OS'` |

平常更新不用做任何事：合併到 `main`、檢查通過後，主機每 5 分鐘詢問一次，自己備份、更新，失敗就退回。

重新啟動 Ollama（停掉工作不會連帶停掉它開的程式，所以要多一行）：

```powershell
Stop-ScheduledTask 'Ollama at startup'
Get-Process ollama, llama-server -ErrorAction SilentlyContinue | Stop-Process -Force
Start-ScheduledTask 'Ollama at startup'
```

## 執行過的步驟

### 1. 發佈正式版（Mac 與 GitHub）

| 時間 | 指令或動作 | 結果 |
| --- | --- | --- |
| 20:04 | `git push origin 736883f:refs/heads/dev` | `smoke` 失敗（代碼 125）：GitHub 的機器同時有 podman 和 docker，映像用 docker 建，測試腳本卻用 podman 找。改成可以用 `ENGINE` 指定 |
| 20:11 | 推送 `842a104` | `smoke` 通過，包含在 x86_64 映像裡讀 PDF；`backend` 失敗 |
| 20:22 | 推送 `1fecfb6`：後端測試分三份同時跑，並把失敗的測試名稱顯示在檢查結果上 | 找到兩個原因：GitHub 上沒有設加密金鑰、沒有 `age` 工具。都是檢查環境的問題，不是程式錯誤 |
| 20:28 | 推送 `71bde54` | 見下方 |

### 2. 登入與檢查主機（只讀）

登入前先用 `ssh-keyscan` 記下主機指紋，之後只接受同一把。密碼由安全輸入框寫成檔案，再由程式讀取，沒有出現在指令、紀錄或聊天裡。**沒有在主機放 SSH 金鑰**：管理員共用同一個金鑰檔 `administrators_authorized_keys`，放進去等於所有管理員帳號都能用它登入。

| 查到的 | 影響 |
| --- | --- |
| Windows 11 企業版，組建 26300；記憶體 48 GB；C 槽剩 340 GB；`<部署帳號>` 是管理員 | 符合需求 |
| 沒有 WSL，也沒有 Docker | 全新安裝，不影響原有的東西 |
| `<主要使用者>` 正用遠端桌面登入 | 先問過才重開機 |
| Ollama 要等 `<主要使用者>` 登入才啟動 | 重開機後沒人登入就沒有 AI，要改（步驟 4） |
| 前幾天有兩晚關機 | 關機時 05:05 不會跑。使用者決定主機整天開著 |
| Tailscale 已是「沒人登入也保持連線」 | 不用改 |

### 3. 安裝 WSL、Ubuntu 與 Docker（主機）

1. `powershell -ExecutionPolicy Bypass -File setup.ps1`：**第一次沒有裝成**。`wsl --install` 在 SSH 裡只印出提示就結束。
2. 改用微軟的安裝檔，核對簽章與雜湊之後安裝。`setup.ps1` 已改成這種做法：

   ```powershell
   Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform -NoRestart
   msiexec /i wsl.3.0.5.0.x64.msi /qn /norestart
   ```

3. `shutdown /r /t 30`：20:22:40 斷線，20:23:16 就能再登入。
4. 再執行一次 `setup.ps1`：約 1 分鐘裝好 Ubuntu 24.04、Docker 29.1.3 與開機工作「Wealth OS」。這時沒有人登入。
5. `.wslconfig` 加上 `memory=6GB`。不設的話 WSL 最多可以用掉一半記憶體，會和 Ollama 搶。
6. 從容器裡確認連得到 Ollama（3 個模型、向量長度 1024）、`ghcr.io` 和 `api.telegram.org`。

### 4. 讓 Ollama 開機就啟動（主機，使用者同意）

- 建立工作排程器工作「Ollama at startup」：開機時以 `<部署帳號>` 執行同一個 `ollama.exe serve`，模型資料夾、對外位址與內容長度都和原本相同。
- 原本想用 `<主要使用者>` 的身分執行，但 Windows 拒絕：沒有那個帳號的密碼，不能替它建立免登入的工作。
- 關掉 `<主要使用者>` 登入時的自動啟動，避免同時開兩個（和工作管理員「啟動應用程式」裡的開關是同一個）。
- 結果：開機後沒有人登入，Ollama 自己啟動，並使用顯示卡。
- **工作的優先權預設是 7（低於一般）**，載入 gemma4 要 48 秒。改成 4（一般）。「Wealth OS」也一起改了，並寫進 `setup.ps1`。

要還原：

```powershell
Unregister-ScheduledTask 'Ollama at startup'
```

再到 `<主要使用者>` 的「工作管理員 → 啟動應用程式」把 Ollama 改回「已啟用」。
