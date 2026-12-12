# 匯率與利率的備份檔

網站部署時沒有 `data/`（不進 Git），每次啟動都要重新下載資料。這裡的三個檔案**只在即時下載失敗、本地也沒有檔案時使用**，頁面會標示「使用備份資料，截至某日」。
ETF 價格（Yahoo Finance）不做備份，因為 Yahoo 的使用條款限制轉發資料。

| 檔案 | 內容 | 出處 |
|---|---|---|
| `USDTWD.csv` | 美元兌新台幣日匯率（1 美元 = 多少新台幣） | FRED 序列 DEXTAUS（Board of Governors of the Federal Reserve System, H.10），https://fred.stlouisfed.org/series/DEXTAUS |
| `DTB3.csv` | 3 個月美國國庫券貼現率（%） | FRED 序列 DTB3（Board of Governors of the Federal Reserve System, H.15），https://fred.stlouisfed.org/series/DTB3 |
| `TWD_CP_31_90.csv` | 商業本票 31～90 天次級市場利率，月平均（%） | 中央銀行開放資料 EG41M01（政府資料開放授權條款），https://www.cbc.gov.tw/ |

格式和 `data/fx/`、`data/rates/` 的快取檔相同，由 `src/data/sync.py` 讀取。

更新方式（先下載最新資料，再複製過來，然後 commit）：

```
.venv\Scripts\python -m src.data.update_all
.venv\Scripts\python -m src.data.sync backup
```
