"""定期定額報告：每月第一個交易日投入固定新台幣，比較 TWR、XIRR（帳面與變現後）。

所有策略用同一份設定（compare），現金流完全相同；基準是「SPY 定期定額」。
期間從第一筆入金日開始。成本情境預設主流與保守兩種並列。

欄位說明：
    TWR        時間加權報酬：只看策略本身，不受入金時點與金額影響（單位淨值）
    XIRR       金額加權年報酬：投資人實際經驗，錢多的時期權重大
    變現後      期末假設全部賣出：扣賣出手續費、滑價、換回新台幣的匯差
    買進次數    定期定額實際成交的次數（保守情境下門檻會讓小額入金累積，幾個月才買一次）
    平均閒置現金 第一筆入金日起，每日帳上現金的平均（新台幣）與佔淨值的平均比例

執行：.venv\\Scripts\\python -m src.backtest.dca_report SPY QQQ --years 10
"""

from __future__ import annotations

import argparse

import pandas as pd

from src.backtest.config import COST_PRESETS, DCA_DEFAULTS, BacktestConfig
from src.backtest.engine import compare
from src.backtest.market import MarketData, load_market
from src.backtest.result import BacktestResult
from src.backtest.strategy import DollarCostAveraging

PRESET_LABELS = {"mainstream": "主流", "conservative": "保守"}
BENCHMARK = "SPY"


def summarize_dca(result: BacktestResult) -> dict:
    m = result.metrics("TWD")
    daily = result.daily.loc[m["start"]:]
    cash_twd = daily["cash_usd"] * daily["usd_twd"]
    return {
        "總投入": result.total_invested_twd,
        "期末淨值（帳面）": float(daily["nav_twd"].iloc[-1]),
        "期末淨值（變現後）": result.liquidation_value("TWD"),
        "TWR 總報酬": m["twr"],
        "TWR 年化": m["twr_annualized"],
        "XIRR（帳面）": result.xirr("TWD"),
        "XIRR（變現後）": result.xirr("TWD", liquidate=True),
        "年化波動": m["volatility"],
        "最大回撤": m["max_drawdown"],
        "入金次數": len(result.deposits),
        "買進次數": int((result.trades["reason"] == "dca").sum()),
        "平均閒置現金": float(cash_twd.mean()),
        "平均閒置比例": float((daily["cash_usd"] / daily["nav_usd"]).mean()),
        "期間": (m["start"].date(), m["end"].date()),
    }


def dca_table(
    tickers: list[str],
    years: int,
    market: MarketData | None = None,
    presets: tuple[str, ...] = ("mainstream", "conservative"),
    monthly_twd: float = DCA_DEFAULTS["monthly_contribution_twd"],
    benchmark: str = BENCHMARK,
) -> pd.DataFrame:
    tickers = [t.upper() for t in tickers]
    names = list(dict.fromkeys([benchmark, *tickers]))  # 基準一定在
    market = market or load_market(names)
    start = str((market.dates[-1] - pd.DateOffset(years=years)).date())

    rows = []
    for preset in presets:
        config = BacktestConfig(
            **COST_PRESETS[preset], start=start, initial_capital_twd=0.0, monthly_contribution_twd=monthly_twd
        )
        results = compare([DollarCostAveraging(t) for t in names], market, config)
        bench = summarize_dca(results[f"定期定額 {benchmark} 100%"])
        for ticker in names:
            row = summarize_dca(results[f"定期定額 {ticker} 100%"])
            row["XIRR 相對基準（百分點）"] = (row["XIRR（帳面）"] - bench["XIRR（帳面）"]) * 100
            rows.append({"ETF": ticker, "情境": PRESET_LABELS.get(preset, preset), **row})
    return pd.DataFrame(rows).set_index(["ETF", "情境"]).sort_index(level=0, sort_remaining=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="定期定額：TWR 與 XIRR（新台幣）")
    parser.add_argument("tickers", nargs="*", default=["SPY", "QQQ"])
    parser.add_argument("--years", type=int, default=10)
    parser.add_argument("--monthly", type=float, default=DCA_DEFAULTS["monthly_contribution_twd"], help="每月投入新台幣")
    args = parser.parse_args()

    table = dca_table(args.tickers, args.years, monthly_twd=args.monthly)
    start, end = table["期間"].iloc[0]
    print(f"定期定額每月 NT${args.monthly:,.0f}（每月第一個交易日），期間 {start} ~ {end}，基準：SPY 定期定額\n")
    pct = "{:.2%}".format
    money = "{:,.0f}".format
    print(
        table.drop(columns="期間").to_string(
            formatters={
                "總投入": money,
                "期末淨值（帳面）": money,
                "期末淨值（變現後）": money,
                "TWR 總報酬": pct,
                "TWR 年化": pct,
                "XIRR（帳面）": pct,
                "XIRR（變現後）": pct,
                "年化波動": pct,
                "最大回撤": pct,
                "平均閒置現金": money,
                "平均閒置比例": pct,
                "XIRR 相對基準（百分點）": "{:+.2f}".format,
            }
        )
    )


if __name__ == "__main__":
    main()
