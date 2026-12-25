# Third-party attribution

TradingView Lightweight Charts™

Copyright (с) 2025 TradingView, Inc. https://www.tradingview.com/

Licensed under Apache License 2.0. The application retains the chart attribution logo and a visible TradingView link. See `docs/licenses/LightweightCharts-LICENSE.txt` for the package license and the upstream [NOTICE](https://github.com/tradingview/lightweight-charts/blob/master/NOTICE).


Noto Sans TC（Google Fonts）用於本機PNG圖表，採SIL Open Font License；完整授權見 backend/app/assets/OFL-NotoSansTC.txt。

[Pillow](https://python-pillow.org) 用於讀取與縮小帳單照片，採 MIT-CMU 授權；全文見 [Pillow-LICENSE](licenses/Pillow-LICENSE.txt)。

[zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) 用於讀取電子發票的 QR code，採 Apache License 2.0；全文見 [zxing-cpp-LICENSE](licenses/zxing-cpp-LICENSE.txt)。它的安裝檔內含 [libzint](https://sourceforge.net/projects/zint/)（產生條碼用，只有測試會用到），採 BSD-3-Clause；全文見 [libzint-LICENSE](licenses/libzint-LICENSE.txt)。

[pypdfium2](https://github.com/pypdfium2-team/pypdfium2) 用於讀取帳單 PDF，採 Apache License 2.0 或 BSD-3-Clause。它的安裝檔內含 [PDFium](https://pdfium.googlesource.com/pdfium/)（BSD-3-Clause 與 Apache License 2.0）和 PDFium 用到的 FreeType、libjpeg-turbo、OpenJPEG、Little CMS、ICU、libpng、libtiff、zlib 等套件，都是寬鬆授權，沒有 GPL 或 AGPL；全文合併在 [pypdfium2-LICENSES](licenses/pypdfium2-LICENSES.txt)。只收 Linux（glibc）安裝檔用到的部分；映像檔裡另有套件附的完整原件。

[dnd kit](https://github.com/clauderic/dnd-kit)（@dnd-kit/core、accessibility、utilities）用於編排頁的拖拉，採 MIT；全文見 [dnd-kit-MIT](licenses/dnd-kit-MIT.txt)。它用到的 [tslib](https://github.com/microsoft/tslib) 採 0BSD；全文見 [tslib-0BSD](licenses/tslib-0BSD.txt)。只有打開編排頁時才會下載。

Matplotlib及其相依授權依各套件分發內容。


## 策略研究參考專案

此版參考下列MIT專案的策略配置、選股解釋與訊號追蹤設計，功能以本專案PostgreSQL及既有引擎重新實作，沒有引入原專案執行服務或資料庫。

- [stock-strategies-only](https://github.com/kevin801221/stock-strategies-only)，參考提交 b1110f5b8cdfe3adbffb3c7556095ac3e49f213c，Copyright (c) 2026 Kevin Luo；授權全文：[MIT](licenses/stock-strategies-only-MIT.txt)。
- [daily_stock_analysis](https://github.com/ZhuLinsen/daily_stock_analysis)，參考提交 7630c4cd4953404e082ec04b5436327d96b1f343，Copyright (c) 2026 ZhuLinsen；授權全文：[MIT](licenses/daily_stock_analysis-MIT.txt)。

資料來源、新聞與行情的授權及帳戶權限依原供應商另行處理。
