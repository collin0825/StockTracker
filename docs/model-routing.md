# 模型接入與分工

更新：2026-11-02。

## 本機配置

Ollama端點 http://192.168.10.161:11434 目前有gemma4:26b及qwen2.5-coder:14b；使用者選Gemma用於A3事件整理與A6綜合研判。資料取得、價格／指標、回測、帳務與通知由程式負責。

Gemma已啟用Thinking，地端Output Token不限制，送原生num_predict=-1；上下文16,384，服務逾時360秒。思考內容不保存全文或寄出，只記錄字數與實際Token／耗時。免費地端可選不限輸出，雲端仍有輸出及費用上限。[Ollama參數](https://docs.ollama.com/modelfile)

4,096總輸出曾耗盡於思考而沒有結論；取消人為輸出上限後，正式報告實測110.6秒、4,557輸出Token（含思考）、結束原因stop，格式與引用檢查成功。這是單次實測，不代表內容逐句正確或未來速度保證。數字與排名由程式提供，AI做精簡質性摘要。

## 事件路由

每個事件對A3／A6可各自選：只雲端、只地端、先地端後雲端備援。每次嘗試獨立記錄用量；指定只地端時不呼叫雲端。雲端必須模型啟用且全域推論開啟，付費另須允許付費及足夠預算。

同一端點可建立多個模型配置，共用金鑰參照；每個配置與角色有各別配額。新模型不會自動啟用。本機仍只用地端，沒有實際雲端推論。

## Gemini前端接入

1. 在 [Google AI Studio](https://aistudio.google.com/) 的API keys選自己的專案並建立Key。[官方說明](https://ai.google.dev/gemini-api/docs/api-key)
2. 到「模型與成本」編輯Gemini，Base URL為 https://generativelanguage.googleapis.com，在密碼欄貼Key，後端加密保存。
3. 讀取模型清單、選模型；本機使用者已保存Key並選gemini-3.8-flash，尚未啟用。
4. 核對Google專案方案、配額與價格後啟用配置。官方Standard有免費層，應用免費核取方塊不是供應商計費開關。[官方價格](https://ai.google.dev/gemini-api/docs/pricing)
5. 在「Agent與事件」設定A3／A6的路由與指定配置；需要雲端時再開全域推論。讀取模型清單不執行推論。

Key不需要貼到聊天或寫入VITE環境。事件設定來源、角色與模型，排程只定觸發時間；目前交付目標為05:30及18:30。
