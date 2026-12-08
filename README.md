# ETF 量化平台

以台灣投資人視角打造的美股 ETF 研究平台：ETF 篩選、策略回測、機器學習訊號、績效評估與模擬交易。

## 特色
- 報酬以新台幣計算，可拆解美元報酬與匯率影響
- 回測納入手續費、滑價與股息預扣稅
- 每個策略都與基準比較（SPY 買進持有、定期定額）
- 機器學習採滾動式驗證（walk-forward）

## 專案結構
```
src/data/           資料抓取與清理
src/screener/       ETF 篩選器
src/backtest/       回測引擎
src/ml/             機器學習
src/metrics/        績效指標
src/paper_trading/  模擬交易
notebooks/          研究筆記本
tests/              測試
app/                網站（Streamlit）
```

## 安裝與執行
```bash
python -m venv .venv
.venv\Scripts\activate        # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app/main.py
pytest
```
完整指令與常見問題（含 Windows 無法 activate 的解法）見 [docs/USAGE.md](docs/USAGE.md)。

## 進度
- [ ] 階段 1：資料層 + ETF 篩選器
- [ ] 階段 2：回測引擎 + 績效評估
- [ ] 階段 3：模擬交易 + 網站整合
- [ ] 階段 4：機器學習、夜盤分析、比特幣

## 免責聲明
本專案僅供學習與研究，不構成任何投資建議。
