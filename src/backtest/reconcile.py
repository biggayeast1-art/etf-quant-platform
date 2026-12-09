"""對帳：用真實資料比較「引擎跑買進持有」與「adj_close 算出的報酬」。

成本 0、稅 0 時，兩者唯一的差別應該只有「配息什麼時候、用什麼價格再投入」：
    reconcile 模式  完全照 Yahoo 公式 → 差距應只有小數捨入（驗證引擎帳務正確）
    預設模式        配息次一交易日開盤才買回 → 差距就是這個時間差的影響
    min_trade_usd   小額配息累積到門檻才投入 → 再多一點現金拖累
    cash 模式       配息完全不再投入 → 差距大約等於配息的複利貢獻

比較區間：第 1 天收盤（開始持有）到結束日，兩邊都用這段的累積報酬。

執行：.venv\\Scripts\\python -m src.backtest.reconcile SPY --years 10
"""

from __future__ import annotations

import argparse

import pandas as pd

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData, load_market
from src.backtest.strategy import BuyAndHold
from src.data.prices import get_prices

SCENARIOS = [
    ("reconcile（Yahoo 公式）", dict(dividends="reconcile", min_trade_usd=0.0)),
    ("預設：次日開盤再投入", dict(dividends="reinvest", min_trade_usd=0.0)),
    ("次日收盤再投入", dict(dividends="reinvest", min_trade_usd=0.0, execution="next_close")),
    ("次日開盤＋門檻 100 美元", dict(dividends="reinvest", min_trade_usd=100.0)),
    ("配息留現金", dict(dividends="cash", min_trade_usd=0.0)),
]


def reconcile(ticker: str, years: int, market: MarketData | None = None, adj_close: pd.Series | None = None) -> pd.DataFrame:
    ticker = ticker.upper()
    market = market or load_market([ticker])
    adj = adj_close if adj_close is not None else get_prices(ticker)["adj_close"]
    end = market.dates[-1]
    start = end - pd.DateOffset(years=years)

    rows = []
    for label, overrides in SCENARIOS:
        config = BacktestConfig(start=str(start.date()), **{**ZERO_COSTS, **overrides})
        result = run_backtest(BuyAndHold(ticker), market, config)
        nav = result.daily["nav_usd"].iloc[1:]  # 第 1 天收盤起持有
        base = adj.reindex(nav.index)
        engine_ret = nav.iloc[-1] / nav.iloc[0] - 1
        adj_ret = base.iloc[-1] / base.iloc[0] - 1
        path_gap = (nav / nav.iloc[0] - base / base.iloc[0]).abs().max()
        rows.append(
            {
                "模式": label,
                "引擎報酬": engine_ret,
                "adj_close 報酬": adj_ret,
                "差距（百分點）": (engine_ret - adj_ret) * 100,
                "途中最大差距（百分點）": path_gap * 100,
                "期末現金（美元）": result.daily["cash_usd"].iloc[-1],
                "配息次數": len(result.dividends),
            }
        )
    out = pd.DataFrame(rows).set_index("模式")
    out.attrs["period"] = (nav.index[0].date(), nav.index[-1].date())
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="買進持有 vs adj_close 對帳（成本 0、稅 0）")
    parser.add_argument("ticker", nargs="?", default="SPY")
    parser.add_argument("--years", type=int, default=10)
    args = parser.parse_args()

    table = reconcile(args.ticker, args.years)
    start, end = table.attrs["period"]
    print(f"{args.ticker.upper()} 買進持有對帳，期間 {start} ~ {end}（本金 NT$1,000,000，成本與稅皆為 0）\n")
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(
            table.to_string(
                formatters={
                    "引擎報酬": "{:.4%}".format,
                    "adj_close 報酬": "{:.4%}".format,
                    "差距（百分點）": "{:+.4f}".format,
                    "途中最大差距（百分點）": "{:.4f}".format,
                    "期末現金（美元）": "{:,.2f}".format,
                }
            )
        )


if __name__ == "__main__":
    main()
