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

平常更新：合併到 `main`、等檢查通過，再到 GitHub [按「部署到主機」](deploy.md#怎麼按部署)。主機每 5 分鐘詢問一次，自己備份、更新，失敗就退回。**合併本身不會更新主機。**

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
| 20:28 | 推送 `71bde54` | **全部檢查通過**，這是第一次在 x86_64 上全過 |
| 20:30 | 用 `git cherry-pick -x 492b10e` 帶入「排程結果送到告警 bot」，推送 `860a3e5` | **全部通過**。接著直接推到 `main`，檢查通過後發佈 `:latest`，五個映像都有 amd64 和 arm64 |
| 21:05 | 推送 `33e092b`（修正映像的資料夾權限，見步驟 7） | 全部通過。**沒有進 `main`**：21:00 起，進 `main` 要先開 PR、由使用者同意 |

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
- 工作的優先權預設是 7（低於一般），改成 4（一般），免得忙的時候排在最後。「Wealth OS」也一起改了，並寫進 `setup.ps1`。
- 速度：gemma4 載入後每秒約 66～74 字，和改之前的 71～80 差不多。重開機後第一次使用要先載入約 48 秒（從硬碟讀 17 GB），改優先權沒有變快。
- **閒置 30 分鐘就卸載模型（22:00 加上，使用者同意）**：主機原本的系統變數是 `OLLAMA_KEEP_ALIVE=-1`，模型載入後永遠不卸載，gemma4 一直占用約 17 GB 記憶體。開機工作的指令加了 `set "OLLAMA_KEEP_ALIVE=30m"`，只影響這個工作，系統變數沒有動。代價是閒置後第一次使用要等約 50 秒。
- 工作管理員裡的 `llama-server` 是 Ollama 自己的程式，每載入一個模型就有一個，不是另外安裝的。

要改回「永遠不卸載」：

```powershell
$t = Get-ScheduledTask 'Ollama at startup'
$a = $t.Actions[0]
Set-ScheduledTask 'Ollama at startup' -Action (New-ScheduledTaskAction -Execute $a.Execute -Argument $a.Arguments.Replace('OLLAMA_KEEP_ALIVE=30m', 'OLLAMA_KEEP_ALIVE=-1'))
```

再照上面的「重新啟動 Ollama」執行一次。

要把 Ollama 的啟動方式整個還原：

```powershell
Unregister-ScheduledTask 'Ollama at startup'
```

再到 `<主要使用者>` 的「工作管理員 → 啟動應用程式」把 Ollama 改回「已啟用」。

### 5. 讓手機用 IP 連進來（主機，使用者要求）

網站在 WSL 裡只開給主機自己（`127.0.0.1:8088`）。由 Windows 把 **18088** 轉進去，防火牆只允許家裡的區網與自己的 Tailscale 裝置：

```powershell
netsh interface portproxy set v4tov4 listenaddress=0.0.0.0 listenport=18088 connectaddress=127.0.0.1 connectport=8088
New-NetFirewallRule -DisplayName 'Wealth OS (home network and Tailscale)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 18088 -RemoteAddress LocalSubnet,100.64.0.0/10 -Profile Any
```

- **一開始用 8088 對外，結果完全連不上。** Windows 的轉送佔住 `0.0.0.0:8088` 之後，WSL 就不能提供 `127.0.0.1:8088`，變成自己轉給自己，而且 WSL 的轉送程式會卡住，要 `wsl --shutdown` 再啟動才恢復。所以對外與內部的連接埠一定要不同。
- 沒有動路由器，也沒有用 Tailscale 的 `serve` 或 `funnel`，網際網路上連不進來。
- 這是 HTTP，沒有加密。經過 Tailscale 時由 Tailscale 加密；在家裡的 Wi-Fi 則沒有。離線記帳和安裝成 App 需要 HTTPS，用這個網址時不能用。
- **開著 18088 時，不要開啟「用 Tailscale 登入」**（預設就是關閉）。18088 是一般轉送，任何連得到的人都能自己加上 Tailscale 的身分標頭，見 [登入的條件](auth.md#用-tailscale-登入)。已實測：關閉時帶假的標頭登入會得到 403，登入頁也不會出現「以某某繼續」。
- **網站看不到真正的來源位址**。登入紀錄裡每個裝置都是 `172.18.0.1`（主機自己）。因此：
  - 15 分鐘內全部裝置加起來輸入錯 20 次密碼，所有人都要等一下才能再登入；已經登入的人不受影響。同一個帳號錯 5 次鎖定 15 分鐘，照常有效。
  - 請求裡自己填的 `X-Forwarded-For` 會被採信，所以登入紀錄的位址不能當作證據，上面那個 20 次的限制也擋不住有心人。真正的保護是帳號鎖定和夠長的密碼。

12/26 依使用者要求以相同方式開放 Grafana（外部 **13000** 轉到 `127.0.0.1:3000`，同樣只允許家裡區網與 Tailscale，未登入無法讀取資料）：

```powershell
netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=13000 connectaddress=127.0.0.1 connectport=3000
New-NetFirewallRule -DisplayName 'Wealth OS Grafana (home network and Tailscale)' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 13000 -RemoteAddress LocalSubnet,100.64.0.0/10 -Profile Any
```

要取消開放時執行：

```powershell
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=13000
Remove-NetFirewallRule -DisplayName 'Wealth OS Grafana (home network and Tailscale)'
```
  - 之後改用 `tailscale serve` 就會有正確的位址，也能安裝成 App 和離線記帳。

取消：

```powershell
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=18088
Remove-NetFirewallRule -DisplayName 'Wealth OS (home network and Tailscale)'
```

### 6. 試搬與重開機測試（使用者要求）

目的是在正式搬之前，先確認「重開機、沒人登入，網站會自己恢復」。Mac 照常執行；主機上的試用版**只有網站與資料庫，沒有排程、背景工作和 Telegram**，所以不會重複寄送。

1. Mac：`podman exec twstock-research-postgres-1 pg_dump -Fc --no-privileges -U twstock twstock > database.dump`，用 `scp` 傳到主機只有 `<部署帳號>` 能讀的資料夾。
2. 主機：用另一個專案名稱 `wos-trial` 啟動，映像是 `sha-71bde54`。匯入 6 秒，67 張表、1,202,195 筆，逐表相同；資料庫從 `f6a4c8e1b237` 升級到 `a7c3e9d1f582`。
3. `shutdown /r /t 5`，之後不登入主機，只從 Mac 經過區網觀察：

   | 時間 | 事件 |
   | --- | --- |
   | 20:41:25 | 主機關閉 |
   | 20:41:50 | Windows 開機 |
   | 20:42:07 | 網站有回應 |
   | 20:42:31 | Ollama 有回應（接著測試向量，正常） |

   沒有人登入，兩個開機工作都在執行；從 Tailscale 的位址開 18088 也有回應（在主機上測的，不是從手機）。

原本想在主機上自己建置試用版，但主機用無線網卡，下載 Python 套件太慢，改用 GitHub 發佈的映像。

### 7. 正式搬家，第一次失敗

20:59:49 停掉 Mac 的服務並打包，資料也傳到主機了，但第一次部署停在：

```
docker run 失敗：cat: /app/release/compose.yaml: Permission denied
```

- **原因**：建置映像時自動產生的資料夾 `/app/release` 少了「進入」權限，只有 root 進得去。之前沒有發現，是因為這是第一次用正式的安裝程式在新主機上安裝。
- **處理**：主機上沒有任何東西啟動過。21:04:04 Mac 恢復，網站中斷約 4 分鐘，資料沒有變動。
- **修正**：`deploy.py` 改用 root 讀這個檔案（`28c395b`），所以已經發佈的版本也能安裝；映像的權限也修好，並在 GitHub 加一項檢查（`33e092b`）。後者還沒有進 `main`。
- 另外 `export.sh` 最後一行訊息會出錯，並以失敗結束（變數後面緊接全形括號）。那時檔案都已經打包好，不影響內容；已修正（`ed14886`）。

主機的無線網路每條連線只有約 150 KB/s，98 MB 的映像檔要下載很久。改成分 24 段同時下載、核對雜湊，再交給 Docker，34 秒完成：

```bash
ctr -n moby content ingest --expected-digest sha256:<雜湊> --expected-size <大小> layer < <檔案>
```

### 8. 正式搬家，第二次完成

| 時間 | 在哪裡 | 指令 | 結果 |
| --- | --- | --- | --- |
| 21:08:07 | Mac | `sh scripts/export.sh ~/wealth-os-move` | 停止 12 個服務，打包 67 張表、1,202,202 筆 |
| 21:09:24 | Mac | `scp ~/wealth-os-move/* <主機>:wealth-os-move/` | 六個檔案的 SHA-256 都相同。主機的資料夾先用 `icacls` 限制成只有 `<部署帳號>` 和系統能讀 |
| 21:09:44 | 主機 | `powershell -ExecutionPolicy Bypass -File setup.ps1` | 成功 |
| 21:11:17 | 主機 | 由上一步自動執行 | 匯入 1,202,202 筆，逐表與 Mac 相同 |
| 21:11:33 | 主機 | 由上一步自動執行 | 版本 `sha-860a3e5` 上線。**網站中斷約 3 分半** |
| 21:13 | Mac | `podman stop twstock-research-postgres-1` | Mac 上全部停止，資料保留 |

### 9. 驗收

| 項目 | 結果 |
| --- | --- |
| 12 個服務 | 全部執行中，紀錄裡沒有錯誤 |
| 資料庫 | 逐表筆數相同，結構版本 `a7c3e9d1f582` |
| 從 Mac 經過區網開 `http://<主機>:18088` | 正常，0.03 秒；沒登入時讀不到資料 |
| 排程 | 已啟用；下一次是 12/28（一）05:05 盤前、17:50 盤後，台北時間 |
| Telegram | 兩個 bot 都連上，沒有衝突；「排程結果」是「全部」 |
| 測試告警 | 已送出一則 |
| 模型 | 「地端 Gemma4 26B」的輸入上限由 18000 改為 24000 |
| 盤前研究試跑（不寄送） | 四個步驟全部通過，「綜合研判」用主機的模型花了 66 秒 |
| 自動更新的計時器 | 每 5 分鐘執行，結果正常 |

`.env` 的 `APP_TOKEN` 是空的，所以程式不能用 API 登入。排程、bot 與試跑改在 API 容器裡用程式本身的功能檢查，沒有為了測試另外建立帳號或金鑰。

**還沒有驗證**：真的手機（家裡 Wi-Fi 與 Tailscale）、真的排程執行與「排程結果」通知、由計時器更新到新版本。

## 退回 Mac

搬家之後在主機新增的資料**不會**回到 Mac。先停主機，再啟動 Mac；兩邊不能同時執行。

1. 主機（系統管理員 PowerShell）：

   ```powershell
   Disable-ScheduledTask 'Wealth OS'
   Stop-ScheduledTask 'Wealth OS'
   wsl --terminate wealth-os
   ```

2. Mac：

   ```bash
   xargs podman start < ~/.wealth-os/services-before-move.txt
   python3 ~/.wealth-os/deploy.py install --channel none   # 恢復主機監看
   ```

第一次搬家失敗時用第 2 步的第一行恢復過 Mac。第 1 步還沒有實際執行過。
