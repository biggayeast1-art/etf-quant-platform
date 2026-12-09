"""成本拆解：買進持有在「無成本」與「保守成本」下的新台幣報酬差多少，各項成本各佔多少。

方法：「單獨加一項」。
    無成本 → 基準
    只開手續費／只開滑價／只開換匯價差／只開預扣稅 → 各自與基準的差距 = 該項成本的影響
    全部打開 → 保守成本下的實際結果
成本之間會互相影響（例如預扣稅讓配息變少，再投入次數與手續費也跟著變），
所以四項影響加總不會剛好等於全部成本的影響，差額列為「交互作用」。

影響包含複利：例如預扣稅不只少拿那筆稅，被扣掉的錢之後也沒有機會再長大。
手續費那一項包含「最低交易門檻」的效果（門檻由最低手續費推算，小額配息會累積成現金）；
另外列一列「手續費（不設門檻）」，兩列相減就是門檻造成的現金閒置影響（不列入四項加總）。

執行：.venv\\Scripts\\python -m src.backtest.cost_report SPY QQQ --years 10
"""

from __future__ import annotations

import argparse

import pandas as pd

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData, load_market
from src.backtest.strategy import BuyAndHold
from src.metrics.returns import annualize

DEFAULTS = BacktestConfig()

# (名稱, 打開哪些參數, cost_summary 裡對應的欄位)
SINGLE_COSTS = [
    (
        "手續費",
        dict(commission_rate=DEFAULTS.commission_rate, commission_min_usd=DEFAULTS.commission_min_usd, min_trade_usd=None),
        "commission_twd",
    ),
    ("滑價", dict(slippage_bps=DEFAULTS.slippage_bps), "slippage_twd"),
    ("換匯價差", dict(fx_spread=DEFAULTS.fx_spread), "fx_spread_twd"),
    ("股息預扣稅", dict(withholding_tax=DEFAULTS.withholding_tax), "withholding_tax_twd"),
]


def cost_breakdown(ticker: str, years: int, market: MarketData | None = None, capital_twd: float = 1_000_000) -> pd.DataFrame:
    ticker = ticker.upper()
    market = market or load_market([ticker])
    start = str((market.dates[-1] - pd.DateOffset(years=years)).date())

    def run(**overrides):
        config = BacktestConfig(start=start, initial_capital_twd=capital_twd, **{**ZERO_COSTS, **overrides})
        return run_backtest(BuyAndHold(ticker), market, config)

    def row(label, result, paid):
        total = result.total_return("TWD")
        nav = result.daily["nav_twd"].dropna()
        return {
            "情境": label,
            "新台幣報酬": total,
            "年化": annualize(total, nav.index[0], nav.index[-1]),
            "期末淨值（新台幣）": nav.iloc[-1],
            "實付成本（新台幣）": paid,
        }

    base = run()
    rows = [row("無成本", base, 0.0)]
    for label, overrides, key in SINGLE_COSTS:
        result = run(**overrides)
        rows.append(row(f"只有{label}", result, result.cost_summary()[key]))
    no_threshold = run(commission_rate=DEFAULTS.commission_rate, commission_min_usd=DEFAULTS.commission_min_usd)
    rows.append(row("（參考）手續費不設門檻", no_threshold, no_threshold.cost_summary()["commission_twd"]))
    # 全部成本 = 預設的保守設定（門檻由成本推算）
    full = run(**{k: getattr(DEFAULTS, k) for k in ZERO_COSTS})
    rows.append(row("全部成本", full, sum(full.cost_summary().values())))

    table = pd.DataFrame(rows).set_index("情境")
    table["影響（百分點）"] = (table["新台幣報酬"] - table.loc["無成本", "新台幣報酬"]) * 100
    singles = table["影響（百分點）"].loc[[f"只有{label}" for label, _, _ in SINGLE_COSTS]].sum()
    table.attrs.update(
        period=(base.daily.index[0].date(), base.daily.index[-1].date()),
        interaction=table.loc["全部成本", "影響（百分點）"] - singles,
        full_costs=full.cost_summary(),
        n_dividends=len(full.dividends),
        n_trades=len(full.trades),
    )
    return table


def main() -> None:
    parser = argparse.ArgumentParser(description="買進持有的成本拆解（新台幣）")
    parser.add_argument("tickers", nargs="*", default=["SPY"])
    parser.add_argument("--years", type=int, default=10)
    parser.add_argument("--capital", type=float, default=1_000_000, help="新台幣本金，預設 1,000,000")
    args = parser.parse_args()

    for ticker in args.tickers:
        table = cost_breakdown(ticker, args.years, capital_twd=args.capital)
        start, end = table.attrs["period"]
        print(f"\n{ticker.upper()} 買進持有 {start} ~ {end}，本金 NT${args.capital:,.0f}")
        print(
            table.to_string(
                formatters={
                    "新台幣報酬": "{:.2%}".format,
                    "年化": "{:.2%}".format,
                    "期末淨值（新台幣）": "{:,.0f}".format,
                    "實付成本（新台幣）": "{:,.0f}".format,
                    "影響（百分點）": "{:+.2f}".format,
                }
            )
        )
        print(
            f"交互作用（全部成本 − 四項加總）：{table.attrs['interaction']:+.2f} 個百分點；"
            f"全部成本下共 {table.attrs['n_trades']} 筆交易、{table.attrs['n_dividends']} 次配息"
        )


if __name__ == "__main__":
    main()
