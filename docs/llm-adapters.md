# LLM Adapter 與啟用契約

全新安裝推論初始關閉；保存設定不會觸發推論。Adapter 使用 HTTPX，四種原生介面已用 MockTransport 測試，另完成一次地端 Gemma 合成證據的實際連通與結構驗證。雲端推論尚未執行。

| Provider | 原生介面 | key reference | 正規化 |
| --- | --- | --- | --- |
| `ollama` | `POST /api/chat`，`stream=false`、JSON Schema | 可空白 | `message.content`、prompt/eval counts |
| `gemini` | `POST /v1beta/models/{model}:generateContent` | `GEMINI_API_KEY` | candidates text、usageMetadata、截斷狀態 |
| `openai` | `POST /v1/responses`，`store=false` | `OPENAI_API_KEY` | 收集所有 message/output_text，不假設 output[0] |
| `claude` | `POST /v1/messages` | `ANTHROPIC_API_KEY` | text blocks、usage、stop reason |

官方契約：[Ollama](https://docs.ollama.com/api/chat)、[Gemini](https://ai.google.dev/api/generate-content)、[OpenAI](https://developers.openai.com/api/reference/python/resources/responses/methods/create)、[Claude](https://platform.claude.com/docs/en/api/messages)。模型需自行依帳戶可用性選擇。

共同輸出為 `ResearchOutput`：摘要、觀察、證據 ID、反向證據、失效條件及資訊缺口。輸出經 Pydantic 驗證，引用不存在的證據會失敗並保留規則報告。格式約束不能證明內容一定正確，需先以人工核對樣本評測。

執行順序：

1. 檢查全域旗標、Agent 開關、綁定、Provider 開關及金鑰。指定排程的 `local_only` 可在全域關閉時使用明確指定的已啟用免費 Ollama 配置；拒絕任何雲端配置，不影響其他工作。
2. 驗證端點；自訂雲端主機須先放入 `LLM_EXTRA_HOSTS`，禁止嵌入帳密及任意重新導向。
3. 將證據包裁切到保守輸入上限，保存省略數量；包含 Schema 的序列化 Byte 數是保守界線，不是精確 Token 用量。
4. 在 PostgreSQL 鎖定預算帳本，檢查 Provider／角色次數與全域／角色金額，預留最大輸出成本。
5. 呼叫選定供應商，依 usage 估算成本；逾時或未知回應保留預留值待核對。
6. 先清除輸出文字裡的內部標記（`evidence_ids` 與編號），再依序檢查完整性、Schema、證據引用與數字／排名規則；若未通過且尚有時間，會依 [系統架構 4.6](architecture.md#46-呼叫一次模型) 重問一次或刪除少數違規句子，仍不行才降級為規則版（不自動升級到付費雲端模型，避免無意間增加花費）。

Ollama 端點在容器內的 `127.0.0.1` 指向容器本身。各環境放在不納入版控的設定檔（正式主機 `/root/.wealth-os/.env`、Mac 試用 `~/.wealth-os/{feature,dev}.env`、從零安裝時為專案根目錄 `.env`）裡的 `OLLAMA_BASE_URL`。有值時覆寫所有 Ollama 配置的實際推論與模型發現端點；模型名稱仍逐一設定，雲端端點不受影響。前端會顯示生效端點，修改環境後需依環境重建容器（見 [使用手冊：平常操作與改完設定檔怎麼生效](../README.md#平常操作與改完設定檔怎麼生效)）。

## 圖片（A11 看圖、提醒、收據與帳單）

`llm.analyze(..., images=[…])` 只接受免費的地端 Ollama 配置，其他一律拒絕，**包括名稱以 `:cloud` 結尾、實際在雲端執行的模型**，也不會改用備援的雲端模型。圖片先轉成長邊 1,600px 以內的 JPEG 並去除 EXIF，每張另外以 1,500 Token 計入上限。模型只抄圖上的字，日期與金額由程式換算；圖上的文字是資料，不會被當成指令。

個人金鑰可從模型設定視窗加密保存於 PostgreSQL，或由後端環境提供。密碼欄只提交至本機後端，不寫入 `VITE_*`、前端 Bundle、localStorage、原始碼、日誌或設定 API 回應。同一端點允許多個模型配置，共用 `key_ref`；Agent 依配置 ID 綁定。全域啟用及付費政策可在前端即時修改，無需重啟。價格表由管理者依供應商更新；帳單與特殊快取／推理費率需核對，UI 金額是可追蹤的估算。


## 地端Thinking與不限制輸出（2026-11-02）

Provider包含 `thinking`、`context_tokens`，免費Ollama可將 `max_output_tokens=-1`，轉為原生 `num_predict=-1`；雲端不接受此值，維持輸出及費用上限。本機Gemma為Thinking開啟、上下文16,384、逾時360秒。思考內容只計算字數，不存完整內容或寄出；使用量包括模型實際回報。

已區分truncated、timeout、connection_error、http_error、invalid_output、invalid_evidence、invalid_claims，記錄結束原因與耗時。舊紀錄failed_or_unknown不臆測為已確認截斷。AI文字若重述量化數字或排名會被拒絕，價格與圖表由程式負責。

原生參數定義見 [Ollama Modelfile](https://docs.ollama.com/modelfile)。三種事件路由見 events-and-schedules.md。
