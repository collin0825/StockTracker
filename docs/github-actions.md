# GitHub Actions 與本機服務

本版提供三個工作流程：

| 工作流程 | 觸發 | 用途 |
| --- | --- | --- |
| `Wealth OS checks` | `main`／`dev` push、`v*` tag、指向 `main`／`dev` 的 PR、手動 | `backend`：遷移、模型一致性、退版再升版、測試與覆蓋率。`frontend`：Node 24 建置。`smoke`：部署腳本測試，並在空資料庫上實際啟動容器，確認網頁與 API 能用，再用瀏覽器走一次兩人共用帳本的流程（失敗時附上截圖）。push 另外以 buildx 建 `linux/amd64,linux/arm64` 映像推到 GHCR |
| `部署到主機` | 僅手動 | 把 `main` 上的一個版本設成 `latest`，主機就會安裝它。只移動標籤，不重新建置。步驟見 [怎麼按部署](deploy.md#怎麼按部署) |
| `Optional research batch` | 僅手動 | 透過持久化資料庫執行指定事件，預設不寄送 |

映像發佈（`images` job）只在 push（不含 PR，避免 fork 程式取得寫入權限）且 `backend`、`frontend`、`smoke` 都通過後執行，以 `GITHUB_TOKEN` 推到 `ghcr.io/<owner>/<repo>/{backend,web,webhook-gateway,prometheus,grafana}`：

| 來源 | 映像標籤 |
| --- | --- |
| push `dev` | `dev`、`sha-<短雜湊>` |
| push `main` | `main`、`sha-<短雜湊>` |
| tag `vX.Y.Z` | `X.Y.Z`、`X.Y` |
| 手動執行「部署到主機」 | `latest` |

五個套件目前都是公開的（映像內不含 `.env` 或任何金鑰），所以部署主機不用登入 GHCR。**主機只安裝 `latest`，而只有「部署到主機」會改它**，見 [自動部署](deploy.md) 與 [部署到 Windows Server](windows-server.md)。直接用 `podman compose up --build` 時仍使用本機建置的 `localhost/twstock-*` 映像。

標準GitHub-hosted runner可執行批次與CI，不負責常駐網站或保存正式PostgreSQL。正式網頁、API、資料庫與每日05:30／18:30交付仍由原本Podman服務及資料庫中的排程管理。

## 分支流程

```
feature/*  ──PR──▶  dev  ──PR──▶  main  ──tag vX.Y.Z──▶  版本映像
             checks      checks＋:dev    checks＋:main ──你按「部署到主機」──▶ :latest ──▶ 主機更新
```

- 新功能從 `dev` 切 `feature/<名稱>`，完成後開 PR 到 `dev`；CI 通過再合併。
- 開發時在 Mac 的 `localhost:8288` 試用；合併到 `dev` 後，`localhost:8188` 會自動更新，見 [在 Mac 上試用](local-dev.md)。
- `dev` 累積到可上線時開 PR `dev → main`；需要固定版本時在 `main` 打 `vX.Y.Z` tag。
- **合併進 `main` 不等於上線**，要另外按「部署到主機」。不直接推送 `main` 或 `dev`。
- PR 的 concurrency 會取消舊的執行；branch／tag push 不會被中斷，以免映像推送只做一半。

### `main` 的保護規則

在 GitHub 專案頁設定一次（用電腦）：**Settings → Rules → Rulesets → New ruleset → New branch ruleset**。

| 欄位 | 設定 |
| --- | --- |
| Ruleset Name | `main` |
| Enforcement status | **Active** |
| Bypass list | 留空，這樣連管理員也不能跳過 |
| Target branches | Add target → **Include default branch** |
| Restrict deletions | 打勾 |
| Require a pull request before merging | 打勾；Required approvals 維持 **0**。GitHub 不讓人核准自己開的 PR，設成 1 會沒辦法合併；你按下合併就是同意 |
| Require status checks to pass | 打勾，加入 `backend (0)`、`backend (1)`、`backend (2)`、`frontend`、`smoke` |
| Block force pushes | 打勾 |

最後按 **Create**。`dev` 想要同樣的保護，就再建一個，目標改選 `dev`。

## 可選雲端批次

手動工作流程需在GitHub Actions Secrets配置：

- `RESEARCH_DATABASE_URL`：雲端runner可到達、經適當保護的持久化PostgreSQL。不要直接公開家中資料庫連接埠。
- `RESEARCH_CREDENTIAL_ENCRYPTION_KEY`：對應該資料庫內加密憑證的主金鑰。
- 可選 `GEMINI_API_KEY`、`FINMIND_TOKEN`、`ALPHA_VANTAGE_API_KEY`、`FRED_API_KEY`，也可沿用該資料庫已加密保存的金鑰。

工作流程只使用資料庫中已存在且啟用的事件、來源與模型政策。不建立公開模型服務、不自動啟用雲端、不覆蓋前端排程。家中的區網Ollama預設無法由GitHub-hosted runner直接到達；若事件選只地端而無網路通道，推論會依既有政策降級。

需要寄送時，手動啟動工作流程並明確勾選 `deliver`；Telegram的接收者與啟用狀態仍從該資料庫讀取。不要同時開啟相同事件的兩套自動寄送排程。

本版沒有替使用者新增GitHub Secrets、架設遠端資料庫或安裝self-hosted runner。

## 本機批次入口

在後端環境或Podman容器使用：

```bash
python -m app.batch screen trend
python -m app.batch outcomes
python -m app.batch event event-postclose
# 只有明確需要寄送時才加 --deliver
```

預設最多執行30分鐘；沿用資料庫中的背景工作、來源配額、模型上限與交付去重。失敗或逾時保留工作狀態，未知Telegram交付不盲目重送。

若需self-hosted runner，建議使用隔離的私有執行repo及可信任分支；公開PR的程式檢查留在GitHub-hosted runner，不把不可信任程式帶進存有本機憑證的內網。

## 費用與排程邊界

公開repo的標準GitHub-hosted runner免費；私有repo依帳戶方案提供額度，資料庫／模型／額外儲存依供應商計費。Actions排程可能延遲，公開repo長期無活動可能停用排程，因此目前的固定交付時間繼續由本機排程負責。

官方資料：[Runner](https://docs.github.com/en/actions/concepts/runners/github-hosted-runners)、[計費](https://docs.github.com/en/actions/concepts/billing-and-usage)、[排程](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)、[私有網路](https://docs.github.com/en/actions/concepts/runners/private-networking)、[自架安全](https://docs.github.com/en/actions/reference/security/secure-use#hardening-for-self-hosted-runners)。
