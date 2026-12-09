"""成本拆解：買進持有在「無成本」與各成本情境（主流、保守）下的新台幣報酬差多少，各項成本各佔多少。

方法：「單獨加一項」。
    無成本 → 基準
    只開手續費／只開滑價／只開換匯價差／只開預扣稅 → 各自與基準的差距 = 該項成本的影響
    全部打開 → 該情境下的實際結果
成本之間會互相影響（例如預扣稅讓配息變少，再投入次數與手續費也跟著變），
所以四項影響加總不會剛好等於全部成本的影響，差額列為「交互作用」。

影響包含複利：例如預扣稅不只少拿那筆稅，被扣掉的錢之後也沒有機會再長大。
手續費那一項包含「最低交易門檻」的效果（門檻由最低收費推算，小額配息會累積成現金）；
另外列一列「手續費不設門檻」，兩列相減就是門檻造成的現金閒置影響（不列入四項加總）。
單筆買進持有只用到「一般下單」的手續費；定期定額的手續費見 dca_report。

執行：.venv\\Scripts\\python -m src.backtest.cost_report SPY QQQ --years 10
      （預設主流與保守兩種情境並列；--preset mainstream 或 conservative 只看一種）
"""

from __future__ import annotations

import argparse

import pandas as pd

from src.backtest.config import COST_PRESETS, ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData, load_market
from src.backtest.strategy import BuyAndHold
from src.metrics.returns import annualize

PRESET_LABELS = {"mainstream": "主流", "conservative": "保守"}
SINGLE_ROWS = ["只有手續費", "只有滑價", "只有換匯價差", "只有股息預扣稅"]


def single_costs(costs: dict) -> list[tuple[str, dict, str]]:
    """(列名, 打開哪些參數, cost_summary 裡對應的欄位)。"""
    return [
        ("只有手續費", dict(commission=costs["commission"], min_trade_usd=None), "commission_twd"),
        ("只有滑價", dict(slippage_bps=costs["slippage_bps"]), "slippage_twd"),
        ("只有換匯價差", dict(fx_spread_buy=costs["fx_spread_buy"]), "fx_spread_twd"),
        ("只有股息預扣稅", dict(withholding_tax=costs["withholding_tax"]), "withholding_tax_twd"),
    ]


def cost_breakdown(
    ticker: str,
    years: int,
    market: MarketData | None = None,
    capital_twd: float = 1_000_000,
    preset: str = "mainstream",
) -> pd.DataFrame:
    costs = COST_PRESETS[preset]
    ticker = ticker.upper()
    market = market or load_market([ticker])
    start = str((market.dates[-1] - pd.DateOffset(years=years)).date())

    def run(**overrides):
        config = BacktestConfig(**{**ZERO_COSTS, "start": start, "initial_capital_twd": capital_twd, **overrides})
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
    for label, overrides, key in single_costs(costs):
        result = run(**overrides)
        rows.append(row(label, result, result.cost_summary()[key]))
    no_threshold = run(commission=costs["commission"])
    rows.append(row("（參考）手續費不設門檻", no_threshold, no_threshold.cost_summary()["commission_twd"]))
    full = run(**costs)  # 該情境的完整設定（門檻由成本推算）
    rows.append(row("全部成本", full, sum(full.cost_summary().values())))

    table = pd.DataFrame(rows).set_index("情境")
    table["影響（百分點）"] = (table["新台幣報酬"] - table.loc["無成本", "新台幣報酬"]) * 100
    singles = table.loc[SINGLE_ROWS, "影響（百分點）"].sum()
    table.attrs.update(
        period=(base.daily.index[0].date(), base.daily.index[-1].date()),
        interaction=table.loc["全部成本", "影響（百分點）"] - singles,
        n_dividends=len(full.dividends),
        n_trades=len(full.trades),
        preset=preset,
    )
    return table


def print_table(ticker: str, table: pd.DataFrame, capital: float) -> None:
    start, end = table.attrs["period"]
    label = PRESET_LABELS[table.attrs["preset"]]
    print(f"\n{ticker.upper()} 買進持有 {start} ~ {end}，本金 NT${capital:,.0f}，{label}情境")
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


def side_by_side(tables: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = SINGLE_ROWS + ["全部成本"]
    out = {}
    for preset, t in tables.items():
        out[f"{PRESET_LABELS[preset]}：影響（百分點）"] = t.loc[rows, "影響（百分點）"]
    for preset, t in tables.items():
        out[f"{PRESET_LABELS[preset]}：實付（新台幣）"] = t.loc[rows, "實付成本（新台幣）"]
    return pd.DataFrame(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="買進持有的成本拆解（新台幣）")
    parser.add_argument("tickers", nargs="*", default=["SPY"])
    parser.add_argument("--years", type=int, default=10)
    parser.add_argument("--capital", type=float, default=1_000_000, help="新台幣本金，預設 1,000,000")
    parser.add_argument("--preset", choices=["both", *PRESET_LABELS], default="both", help="成本情境，預設兩種並列")
    args = parser.parse_args()
    presets = list(PRESET_LABELS) if args.preset == "both" else [args.preset]

    for ticker in args.tickers:
        market = load_market([ticker])
        tables = {p: cost_breakdown(ticker, args.years, market, args.capital, p) for p in presets}
        for table in tables.values():
            print_table(ticker, table, args.capital)
        if len(tables) > 1:
            base = next(iter(tables.values())).loc["無成本", "新台幣報酬"]
            print(f"\n{ticker.upper()} 兩種情境並列（無成本新台幣報酬 {base:.2%}）")
            print(side_by_side(tables).to_string(float_format=lambda x: f"{x:,.2f}"))


if __name__ == "__main__":
    main()
