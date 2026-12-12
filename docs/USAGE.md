# 操作說明

以下指令都在專案資料夾執行（PowerShell；路徑換成你放專案的位置）：

```powershell
cd "C:\Users\user\Desktop\ETF選股"
```

## 第一次安裝

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## 常用指令

| 做什麼 | 指令 |
|---|---|
| **更新全部資料**（清單內所有 ETF 價格＋匯率） | `.venv\Scripts\python -m src.data.update_all` |
| 下載指定 ETF 價格 | `.venv\Scripts\python -m src.data.prices SPY QQQ VTI` |
| 更新匯率與利率的備份檔（先執行 update_all；更新後 commit `backup_data/`） | `.venv\Scripts\python -m src.data.sync backup` |
| 連網測試：批次下載和逐檔下載的價格是否一致（PowerShell） | `$env:ETF_NETWORK_TESTS=1; .venv\Scripts\python -m pytest tests/test_data_sync.py` |
| 列出 ETF 清單 | `.venv\Scripts\python -m src.screener.universe` |
| 下載清單內全部 ETF 價格 | `.venv\Scripts\python -m src.screener.universe --download` |
| 下載匯率 | `.venv\Scripts\python -m src.data.fx` |
| 新台幣報酬（近 10 年） | `.venv\Scripts\python -m src.metrics.returns SPY --years 10` |
| 績效指標（年化報酬、波動、最大回撤） | `.venv\Scripts\python -m src.metrics.performance SPY QQQ --years 10` |
| 回測對帳：買進持有 vs adj_close（成本 0、稅 0） | `.venv\Scripts\python -m src.backtest.reconcile SPY --years 10` |
| 成本拆解：無成本 vs 主流／保守成本的新台幣報酬 | `.venv\Scripts\python -m src.backtest.cost_report SPY QQQ --years 10` |
| 定期定額：TWR、XIRR（帳面／變現後）、買進次數、閒置現金 | `.venv\Scripts\python -m src.backtest.dca_report SPY QQQ --years 10` |
| 動能輪動：9 檔標的池 12-1 動能前 3（含絕對動能版），近 10／20 年；逐月選股存到 data/reports/ | `.venv\Scripts\python -m src.backtest.momentum_report` |
| 下載無風險利率：美元 DTB3＋新台幣商業本票 31～90 天（`update_all` 也會一起更新） | `.venv\Scripts\python -m src.data.rates` |
| 穩健性檢查：動能參數網格、樣本內／外、滾動起始日、逐一移除標的、60/40 敏感度（約 1～2 分鐘） | `.venv\Scripts\python -m src.backtest.robustness_report`（單核心加 `--workers 1`） |
| 總表：2-1～2-5 所有策略的 Sharpe、Sortino、Calmar、alpha／beta、顯著性（10／20 年、美元與新台幣） | `.venv\Scripts\python -m src.backtest.summary_report`（新台幣預設用商業本票利率；改固定利率加 `--rf-twd 0.01`） |
| 再平衡：SPY 60%＋IEF 40%，近 10／20 年，換手率與成本、IEF 稅率對照 | `.venv\Scripts\python -m src.backtest.rebalance_report`（保守成本加 `--preset conservative`） |
| 啟動網站（篩選器、回測工具、投資規劃、研究結論、穩健性檢查） | `.venv\Scripts\python -m streamlit run app/main.py`（瀏覽器開 http://localhost:8501，關閉按 Ctrl+C） |
| 產生新的研究結果版本（重跑總表＋穩健性，約 2 分鐘；不可覆蓋舊版本；工作目錄要先 commit，否則拒絕執行） | `.venv\Scripts\python -m src.research.snapshot build v3` |
| 有未提交修改時仍要產生（manifest 會註記「有未提交的修改」，不建議用於正式版本） | `.venv\Scripts\python -m src.research.snapshot build v3 --allow-dirty` |
| 檢查某版本的研究結論是否都還成立 | `.venv\Scripts\python -m src.research.claims v3`（不寫版本＝目前網頁用的版本） |
| 網頁改用某版本（findings.md 不能是草稿、結論檢查要全部通過） | `.venv\Scripts\python -m src.research.snapshot use v3` |
| 下載 00646 每日淨值與市價（元大投信官網，存到 data/nav/） | `.venv\Scripts\python -m src.data.nav` |
| 投資途徑比較：複委託 VOO／台股 00646／IBKR CSPX，單筆與定期定額、敏感度情境、途徑 3 每月／每季／每年匯款、00646 差距拆解、3-3 代理序列驗證（結果存到 data/reports/routes_*.csv） | `.venv\Scripts\python -m src.routes.report`（第一次會自動下載 00646、CSPX 價格；加 `--publish` 發布到 results/routes/，程式須已 commit） |
| 依投入金額選途徑：每月 NT$1～20 萬、單筆 NT$30～1,000 萬，途徑 3 的最佳匯款頻率、損益兩平金額（模擬與公式）、匯款費與預扣稅敏感度、投資年數（結果存到 data/reports/routes_amounts_*.csv，約 1 分鐘） | `.venv\Scripts\python -m src.routes.amounts_report`（加 `--publish` 發布到 results/amounts/，程式須已 commit） |
| 結果範圍：2000 年起每個月初一個起點，投資 1～20 年的好／中／壞（新台幣、含成本與稅；結果存到 data/reports/ranges_*.csv，約 2 分鐘） | `.venv\Scripts\python -m src.routes.ranges_report`（加 `--publish` 複製到 results/ranges/，程式須已 commit） |
| 跑測試 | `.venv\Scripts\python -m pytest` |

指令開頭的 `.venv\Scripts\python` 代表「用專案虛擬環境裡的 Python」，不需要先啟動虛擬環境。

研究結果版本放在 `results/`（進 Git）。資料更新後網頁上的研究結論不會自動改變：build 新版本 → 改寫 `results/v2/findings.md`（刪掉第一行的草稿標記）→ use。

想增減 ETF：直接編輯 `src/screener/etf_list.csv`。用 Excel 編輯時，存檔類型要選「CSV UTF-8」。

## 常見問題

**`.venv\Scripts\activate` 出現「已停用指令碼執行」**

Windows 預設擋下腳本。直接用上面表格的寫法即可，不需要 activate。

**`No module named 'src'`**

不在專案資料夾，先執行最上面的 `cd`。
