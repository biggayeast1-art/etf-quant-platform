# ETF 量化平台

以台灣投資人視角打造的美股 ETF 研究平台：ETF 篩選、策略回測、機器學習訊號、績效評估與模擬交易。

![ETF 篩選器畫面](docs/screenshot.png)

## 亮點：用新台幣看，風險其實比較小

美股大跌時，資金常湧向美元避險，美元因此升值。對持有美股的台灣投資人來說，換回新台幣時的匯兌收益會抵銷一部分跌幅。

以 QQQ（那斯達克 100）在 2022 年升息熊市為例：

| | 從高點到低點的跌幅 |
|---|---|
| 美元計價 | −35.1%（2021-12-27 → 2022-11-03） |
| 新台幣計價 | −28.1%（2021-11-19 → 2022-12-28） |

同一段期間，1 美元從約 27.7 新台幣升到 32.3 新台幣（+17%），讓新台幣的跌幅少了約 7 個百分點。
近 10 年 QQQ 日報酬與匯率變動的相關係數約 −0.17，因此新台幣計價的年化波動與最大回撤都比美元計價小。
這正是本專案堅持「報酬以新台幣計算，且美元報酬與匯率影響分開顯示」的原因。

## 目前功能（階段 1）
- **24 檔代表性美股 ETF**：涵蓋美國大盤、科技、小型股、國際、新興市場、高股息、公債、公司債、黃金、REITs（清單與挑選理由見 [src/screener/etf_list.csv](src/screener/etf_list.csv)）
- **新台幣報酬**：以複利關係計算 `(1 + 台幣報酬) = (1 + 美元報酬) × (1 + 匯率變動)`，可拆解匯率影響
- **績效指標**：年化報酬、年化波動、最大回撤（含發生期間），每個指標都有手算驗證的單元測試
- **篩選器網頁**：可選 3／5／10／15／20 年，切換美元／新台幣，依類別篩選、依任一指標排序
- **公平比較**：所有 ETF 用完全相同的期間計算；資料不夠長的 ETF 會標示「資料不足」，不會偷偷改用較短的期間
- **不使用未來資料**：匯率對齊時只往過去找，對不到的日期會明確回報

## 快速開始（Windows PowerShell）

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

**更新資料**（第一次使用前執行一次；之後想拿最新資料時再執行）：

```powershell
.venv\Scripts\python -m src.data.update_all
```

會下載清單內全部 ETF 的價格（Yahoo Finance）與美元兌新台幣匯率（FRED），存到 `data/`（不進 Git）。約需一分鐘。

**啟動網站**：

```powershell
.venv\Scripts\python -m streamlit run app/main.py
```

瀏覽器開啟 http://localhost:8501 。關閉請在終端機按 `Ctrl+C`。網站開著時更新了資料，請按頁面上的「重新讀取資料」。

**執行測試**：

```powershell
.venv\Scripts\python -m pytest
```

macOS／Linux 把 `.venv\Scripts\python` 換成 `.venv/bin/python`。完整指令與常見問題見 [docs/USAGE.md](docs/USAGE.md)。

## 資料來源與限制

| 資料 | 來源 | 限制 |
|---|---|---|
| ETF 價格 | Yahoo Finance（透過 yfinance） | 非官方資料源；部分 ETF 早期歷史可能來自前身產品（例如 SMH 2011 年前） |
| 美元兌新台幣匯率 | FRED 序列 DEXTAUS（聯準會 H.10 紐約中午匯率） | 每週更新，通常落後 1～2 週；與台灣銀行牌告匯率略有差距，且未計換匯價差 |

計算上的限制：
- 報酬使用還原權值價格，**假設配息全額再投入、未扣股息預扣稅**（台灣投資人的預扣稅率目前一般為 30%），也未計手續費，實際報酬會較低。稅後計算排在階段 2。
- ETF 清單以「今天仍存在、規模夠大」挑選，有**倖存者偏差**。
- 比較期間的結束日受匯率資料限制，通常比最新股價早幾天。

## 如何換成自己券商的實際費率

回測預設使用「2026 年台灣複委託主流優惠」的假設：

| 項目 | 主流（預設） | 保守情境 |
|---|---|---|
| 一般下單手續費 | 0.1%，無最低收費 | 0.25%，最低 10 美元 |
| 定期定額手續費 | 0.1%，每筆最高 1 美元 | 0.25%，最低 10 美元 |
| 滑價 | 每邊 0.05% | 同左 |
| 換匯價差（買進／賣出美元） | 各 0.2% | 同左 |
| 股息預扣稅 | 30%（可逐檔覆寫） | 同左 |

**注意：台灣券商的許多優惠是限時活動**（例如新戶、期間限定的低費率或定期定額免最低收費），到期後可能回到牌告費率。請以自己券商目前的實際收費為準，回測前先確認。

手續費用 `CommissionSchedule` 表達：費率、最低收費、最高收費（上限）、每筆固定金額，四者都可設定。例如某券商「一般下單 0.15%、最低 3 美元；定期定額每筆固定 0.5 美元」：

```python
from src.backtest.config import BacktestConfig, CommissionSchedule, CONSERVATIVE_COSTS

my_broker = BacktestConfig(
    commission=CommissionSchedule(rate=0.0015, min_usd=3.0),
    dca_commission=CommissionSchedule(rate=0.0, fixed_usd=0.5),
    fx_spread_buy=0.0015,          # 換匯價差也依自己的銀行調整
    withholding_tax_by_ticker={"BND": 0.0},  # 例如券商對債券 ETF 的利息相關配息免扣
)
conservative = BacktestConfig(**CONSERVATIVE_COSTS)  # 一行切換到保守情境
```

最低交易門檻會自動由「最低收費＋每筆固定金額」推算（確保手續費不超過交易金額 1%）。要覆寫情境組裡已有的欄位，寫成 `BacktestConfig(**{**CONSERVATIVE_COSTS, "min_trade_usd": 200})`。

## 專案結構
```
src/data/           資料抓取與清理（價格、匯率、一次更新全部）
src/screener/       ETF 清單與篩選表格計算
src/metrics/        新台幣報酬與績效指標
src/backtest/       回測引擎（階段 2）
src/paper_trading/  模擬交易（階段 3）
src/ml/             機器學習（階段 4）
app/                網站（Streamlit，只負責顯示）
tests/              單元測試
docs/               專案計畫、操作說明、截圖
```

## 進度
- [x] 階段 1：資料層 + ETF 篩選器
- [ ] 階段 2：回測引擎 + 績效評估（手續費、滑價、股息預扣稅；與 SPY 買進持有、定期定額比較）
- [ ] 階段 3：模擬交易 + 網站整合
- [ ] 階段 4：機器學習（滾動式驗證）、夜盤分析、比特幣

詳細計畫與設計決定見 [docs/PLAN.md](docs/PLAN.md)。

## 免責聲明
本專案僅供學習與研究，不構成任何投資建議。
