# 股價與五檔行情接入契約

目前提供正規化接收端、PostgreSQL 最新快照及 WebSocket 顯示；沒有在背景擷取 Yahoo／MIS 未驗證的網頁內部介面，也沒有連接券商帳戶。

## 接收端

`POST /api/v1/market/quotes`

後端設定 `MARKET_INGEST_TOKEN`，行情轉接器以 `X-Feed-Token` 傳送相同密鑰。若另設 `APP_TOKEN`，HTTP 請求也須帶一般應用 Bearer token。未設定行情密鑰時，接收端一律拒絕外部寫入。

```json
{
  "instrument_id": "TWSE:2330",
  "source": "your-authorized-feed",
  "mode": "live",
  "last_price": 100.0,
  "event_time": "2026-11-02T09:01:02+08:00",
  "price_time": "2026-11-02T09:01:01+08:00",
  "bids": [
    {"price":99.9,"volume":100},
    {"price":99.8,"volume":80}
  ],
  "asks": [
    {"price":100.1,"volume":90},
    {"price":100.2,"volume":70}
  ],
  "volume_unit":"lots",
  "delay_seconds":0
}
```

以上純為資料格式範例，不是真實報價。接入時必須使用當時的實際時間，不要直接複製範例時間。

- 商品主檔須先存在。價格為正，數量非負，最多買五檔／賣五檔。
- 買價由高到低、賣價由低到高；缺檔用較短陣列，不填虛構價量。
- `mode` 為 `live`、`delayed` 或 `replay`，有已知延遲的資料不能標成 `live`。
- `event_time` 為這份快照的來源時間，`price_time` 為最新成交時間，皆須包含時區。正式轉接器應保留成交與五檔各自的時間語意。
- `volume_unit` 必須明示 `shares`（股）或 `lots`（張）。不可把零股、整股或不同交易時段混用。
- 過舊亂序快照會被忽略，超前系統 30 秒以上的時間會拒絕。
- 上游需負責訂閱、重連、缺口與授權；本介面不把 HTTP 接收延遲等同交易所端到端延遲。

## 前端推送

WebSocket：`/api/v1/ws/market`。第一則訊息為：

```json
{"instrument_id":"TWSE:2330","token":"APP_TOKEN-if-configured"}
```

Token 不放在 URL。伺服器每 0.5 秒檢查快照並推送，這是本應用的更新節奏，不表示上游一定有相同頻率。未接通、延遲、重播及過期報價會分別標記；30 秒以上未更新的 live 快照提示停更／休市，須依報價時間核對。

REST 查詢：`GET /api/v1/market/quotes/{instrument_id}`。

## 未來資料來源選擇

Shioaji 的 Tick 與 BidAsk 可提供成交及五檔資料，需帳號與行情權限，轉接時只使用行情訂閱，不實作下單。[官方串流文件](https://sinotrade.github.io/tutor/market_data/streaming/stocks/)

證交所 MIS 與 Yahoo 奇摩台股可作官方／網頁查閱入口；若要作程式資料源，需另外確認可用介面、使用條件、更新頻率與穩定性，不因頁面顯示即時就將所有查詢方式視為同等即時。
