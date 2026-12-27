# 內建資料來源清單

更新：2026-12-25。以下由 `backend/app/seed.py` 的來源定義整理，共 41 個。預設啟停是全新安裝值；既有資料庫的設定及更新狀態請看前端管理頁。

已建置 Adapter 不等於來源目前可用、免費帳戶可取用所有資料，或資料已完整回補。需金鑰的來源可在前端加密保存，或以表列環境參照提供。

| ID | 內容 | 端點 | 金鑰參照 | 初始啟用 |
| --- | --- | --- | --- | --- |
| `finmind_night` | FinMind・台指期夜盤 | [原始來源](https://api.finmindtrade.com/api/v4/data) | `FINMIND_TOKEN` | 否 |
| `taiex_latest` | 台股加權指數・最新月日線 | [原始來源](https://www.twse.com.tw/indicesReport/MI_5MINS_HIST) | 無 | 是 |
| `twse_latest` | 上市全市場・最新收盤與成交額 | [原始來源](https://www.twse.com.tw/exchangeReport/MI_INDEX) | 無 | 是 |
| `tpex_latest` | 上櫃全市場・最新收盤與成交額 | [原始來源](https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes) | 無 | 是 |
| `twse_institutional` | 上市・三大法人個股籌碼 | [原始來源](https://www.twse.com.tw/fund/T86) | 無 | 是 |
| `twse_institutional_history` | 上市・三大法人個股籌碼・歷史補抓（逐日，見 [籌碼流向](institutional-flows.md)） | [原始來源](https://www.twse.com.tw/fund/T86) | 無 | 是 |
| `tpex_institutional_history` | 上櫃・三大法人個股籌碼・歷史補抓（逐日） | [原始來源](https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade) | 無 | 是 |
| `twse_institutional_summary` | 上市・三大法人買賣金額 | [原始來源](https://www.twse.com.tw/fund/BFI82U) | 無 | 是 |
| `tpex_institutional_summary` | 上櫃・三大法人買賣金額 | [原始來源](https://www.tpex.org.tw/openapi/v1/tpex_3insti_summary) | 無 | 是 |
| `taiex` | 台股加權指數・日線 | [原始來源](https://openapi.twse.com.tw/v1/indicesReport/MI_5MINS_HIST) | 無 | 是 |
| `taiex_stats` | 台股大盤・成交統計 | [原始來源](https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK) | 無 | 是 |
| `twse_profile` | 上市公司・產業分類 | [原始來源](https://openapi.twse.com.tw/v1/opendata/t187ap03_L) | 無 | 是 |
| `tpex_profile` | 上櫃公司・產業分類 | [原始來源](https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O) | 無 | 是 |
| `twse_bulk_history` | 上市全市場・歷史補抓 | [原始來源](https://www.twse.com.tw/exchangeReport/MI_INDEX) | 無 | 是 |
| `tpex_bulk_history` | 上櫃全市場・歷史補抓 | [原始來源](https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes) | 無 | 是 |
| `tpex_history` | 上櫃自選股・歷史日線 | [原始來源](https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock) | 無 | 是 |
| `twse_history` | 證交所・免費歷史日線 | [原始來源](https://www.twse.com.tw/exchangeReport/STOCK_DAY) | 無 | 是 |
| `twse` | 證交所・上市日線 | [原始來源](https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL) | 無 | 是 |
| `tpex` | 櫃買中心・上櫃日線 | [原始來源](https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes) | 無 | 是 |
| `twse_calendar` | 台股開休市日曆 | [原始來源](https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule) | 無 | 是 |
| `twse_revenue` | 上市月營收 | [原始來源](https://openapi.twse.com.tw/v1/opendata/t187ap05_L) | 無 | 是 |
| `tpex_revenue` | 上櫃月營收 | [原始來源](https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O) | 無 | 是 |
| `twse_announcements` | 上市重大訊息 | [原始來源](https://openapi.twse.com.tw/v1/opendata/t187ap04_L) | 無 | 是 |
| `tpex_announcements` | 上櫃重大訊息 | [原始來源](https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O) | 無 | 是 |
| `finmind` | FinMind・個股歷史 | [原始來源](https://api.finmindtrade.com/api/v4/data) | `FINMIND_TOKEN` | 是 |
| `alpha_vantage` | 美股觀測・Alpha Vantage | [原始來源](https://www.alphavantage.co/query) | `ALPHA_VANTAGE_API_KEY` | 是 |
| `fred` | FRED・總經序列 | [原始來源](https://api.stlouisfed.org/fred/series/observations) | `FRED_API_KEY` | 是 |
| `fed_rss` | Fed・貨幣政策 | [原始來源](https://www.federalreserve.gov/feeds/press_monetary.xml) | 無 | 是 |
| `cna_finance` | 中央社・產經證券 | [原始來源](https://feeds.feedburner.com/rsscna/finance) | 無 | 是 |
| `cna_technology` | 中央社・科技 | [原始來源](https://feeds.feedburner.com/rsscna/technology) | 無 | 是 |
| `cna_world` | 中央社・國際 | [原始來源](https://feeds.feedburner.com/rsscna/intworld) | 無 | 是 |
| `gdelt` | GDELT・全球事件 | [原始來源](https://api.gdeltproject.org/api/v2/doc/doc) | 無 | 否 |
| `sec` | SEC・公司申報 | [原始來源](https://data.sec.gov/submissions/CIK0001045810.json) | `SEC_USER_AGENT` | 否 |
| `bls_calendar` | BLS・經濟事件日曆 | [原始來源](https://www.bls.gov/schedule/) | 無 | 否 |
| `bea_calendar` | BEA・經濟事件日曆 | [原始來源](https://www.bea.gov/news/schedule) | 無 | 否 |
| `tsmc_ir` | 台積電・季度結果 | [原始來源](https://investor.tsmc.com/english/quarterly-results) | 無 | 否 |
| `twse_income` | 上市一般業・損益表 | [原始來源](https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci) | 無 | 是 |
| `twse_balance` | 上市一般業・資產負債表 | [原始來源](https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci) | 無 | 是 |
| `tpex_income` | 上櫃一般業・損益表 | [原始來源](https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap06_O_ci) | 無 | 是 |
| `tpex_balance` | 上櫃一般業・資產負債表 | [原始來源](https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap07_O_ci) | 無 | 是 |
| `tpex_institutional` | 上櫃・三大法人 | [原始來源](https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading) | 無 | 是 |

HTML 來源目前只建立連結索引；Fed／中央社 RSS 儲存標題、摘要及原始連結，不自動鏡像新聞全文。財報為一般業資料集，即時報價／五檔需另接授權來源。

API／RSS／網站均可在「資料來源與網站」停用、替換或新增；資料來源的 URL 可入版控，本機模型 IP、私人 API Key 與聊天識別碼不應寫入來源程式。

## 管理 API 與爬蟲網站

每個來源可選擇內建 Adapter，或通用 `json_bars`、`json_facts`、`json_events`、`rss`、`html`。同格式來源可換 URL；格式不同時要同步修改欄位對應。

JSON 日線範例：

```json
{
  "adapter": "json_bars",
  "market": "TWSE",
  "root_path": "data.items",
  "mapping": {
    "code": "symbol",
    "name": "name",
    "date": "date",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "volume": "volume"
  }
}
```

需要 key 的來源，可在來源編輯視窗輸入金鑰，使用 Fernet 加密存入 PostgreSQL，或放於各環境設定檔（正式主機 `/root/.wealth-os/.env`、Mac 試用 `~/.wealth-os/{feature,dev}.env`、從零安裝時為專案根目錄 `.env`）的 `CUSTOM_API_KEY`，來源的 key reference 設為 `CUSTOM_API_KEY`；可透過進階設定指定 `api_key_param`，或 `auth_header` 搭配 `auth_scheme`。金鑰不進入前端或來源 URL。

FinMind 預設取得自選股原始日線。複製該來源後，可在設定指定免費資料集，例如：

```json
{"adapter":"finmind","dataset":"TaiwanStockFinancialStatements","start_date":"2024-01-01"}
```

網站擷取使用 HTTPX、feedparser、BeautifulSoup。`html` Adapter 目前做同網域連結與文件發現，可配置 `link_selector` 及 `keywords`；不會自動抓取所有新聞全文。需要執行 JavaScript 的網頁，需另外開發並驗證對應的瀏覽器 Adapter。

新增內網資料來源須在後端設定 `DATA_EXTRA_HOSTS` 明確允許該主機，避免任意內網存取。來源修改會保存設定版本，不覆蓋歷史行情版本。網站條款、RSS 使用範圍及發布時間依來源各別管理。
