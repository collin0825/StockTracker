# 免費 API 金鑰待辦

核對：2026-11-02。台股核心行情、歷史、產業分類、三大法人與官方買賣金額不需額外Key；Fed與中央社RSS亦免金鑰。

| 金鑰 | 補強功能 | 免費限制／申請 |
| --- | --- | --- |
| FRED_API_KEY | 美債利率、匯率與總經 | 登入免費帳戶申請自己的應用Key；[官方說明](https://fred.stlouisfed.org/docs/api/api_key.html) |
| ALPHA_VANTAGE_API_KEY | SPY、QQQ、SMH等美股日線 | 一般免費額度25次／日，本應用保守20次；不是免費即時行情。[官方申請與限制](https://www.alphavantage.co/support/#api-key) |
| FINMIND_TOKEN | 個股歷史及免費籌碼資料集備援 | 免費會員600次／小時，本應用保守300次；各資料集權限不同。[快速開始](https://finmind.github.io/quickstart/)、[方案](https://finmind.github.io/en/Pricing/) |

從「資料來源與網站」編輯來源，輸入Key／Token即可加密保存。報告頁的免費Key待辦會顯示已設定狀態；不需要把Key貼到聊天。SEC的User-Agent是聯絡識別，不是API金鑰。Gemini Key與Telegram Token已有各自管理頁，不等於上述資料API金鑰。

美股資料免費層可能在收盤後延遲更新。系統呈現來源實際交易日，缺資料時不讓模型補造價格。
