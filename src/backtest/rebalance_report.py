"""固定比例再平衡報告（2-4）：SPY 60%＋IEF 40%，單筆投入與定期定額，近 10 年與近 20 年。

再平衡的主要代價是交易成本，所以報告同時列出報酬、風險、換手率、交易次數與各項成本。
另跑一組「IEF 預扣稅率 0%」對照，量化債券 ETF 稅率假設的影響。

假設（報告開頭也會印出）：
    - 再平衡賣出不計資本利得稅：美國不對非居民課；台灣端屬海外所得，適用最低稅負制，超過門檻才需申報。
    - IEF 配息多屬「利息相關配息」，美國對非居民可免扣，但實際依券商而定；預設保守 30%，另列 0% 對照。
    - 入金再平衡只在入金日檢查偏離，兩次入金之間不檢查（月中大跌要等下次入金才處理）。
    - 換手率 = min(買進, 賣出) ÷ 平均淨值 ÷ 年數；入金帶來的買進不算換手。
    - 在 2-6 加入 Sharpe 等風險調整指標前，不下「哪個策略比較好」的結論，只呈現報酬、風險、成本的取捨。

執行：.venv\\Scripts\\python -m src.backtest.rebalance_report
"""

from __future__ import annotations

import argparse

import pandas as pd

from src.backtest.config import COST_PRESETS, DCA_DEFAULTS, BacktestConfig
from src.backtest.engine import compare
from src.backtest.market import MarketData, load_market
from src.backtest.result import BacktestResult
from src.backtest.strategy import BuyAndHold, DollarCostAveraging, Rebalance

MIX = {"SPY": 0.6, "IEF": 0.4}
BOND = "IEF"

NOTES = """假設與注意事項：
  - 再平衡賣出不計資本利得稅（美國不對非居民課；台灣端屬海外所得、最低稅負制，超過門檻才需申報）。
  - IEF 配息多屬「利息相關配息」可免扣，但依券商而定；主表用保守 30%，下方另列 0% 對照。
  - 入金再平衡只在入金日檢查偏離；兩次入金之間不檢查，月中大跌要等下次入金才處理。
  - 換手率 = min(買進, 賣出) ÷ 平均淨值 ÷ 年數（入金帶來的買進不算換手）。
  - 近 10 年是美股大多頭，且 2022 年股債同跌；近 20 年涵蓋 2008 金融海嘯。
    在 2-6 加入 Sharpe 等風險調整指標前，不下「哪個策略比較好」的結論，只呈現報酬、風險、成本的取捨。"""


def lump_strategies() -> list:
    return [
        Rebalance(MIX, every="Q"),
        Rebalance(MIX, band=0.05),
        BuyAndHold(MIX),
        BuyAndHold("SPY"),
    ]


def dca_strategies() -> list:
    return [
        Rebalance(MIX, every="Q"),
        Rebalance(MIX, band=0.05),
        Rebalance(MIX, band=0.05, cash_flow=True),
        DollarCostAveraging(MIX),
        DollarCostAveraging("SPY"),
    ]


def rebalance_count(result: BacktestResult) -> int:
    """完整再平衡的次數：有「目標權重」交易的天數，扣掉第一次建倉。"""
    t = result.trades
    days = sorted(set(t.loc[t["reason"] == "target", "date"]))
    if days and days[0] == t["date"].min():
        days = days[1:]
    return len(days)


def summarize(result: BacktestResult, dca: bool) -> dict:
    m = result.metrics("TWD")
    turnover = result.turnover()
    costs = result.cost_summary()
    t = result.trades
    row = {
        "期末淨值": float(result.daily["nav_twd"].iloc[-1]),
        "TWR 年化": m["twr_annualized"],
    }
    if dca:
        row["XIRR 帳面"] = result.xirr("TWD")
        row["XIRR 變現後"] = result.xirr("TWD", liquidate=True)
    row.update(
        {
            "年化波動": m["volatility"],
            "最大回撤": m["max_drawdown"],
            "年化換手率": turnover["turnover"],
            "再平衡次數": rebalance_count(result),
            "買進筆數": int((t["side"] == "buy").sum()),
            "賣出筆數": int((t["side"] == "sell").sum()),
            "手續費": costs["commission_twd"],
            "滑價": costs["slippage_twd"],
            "換匯價差": costs["fx_spread_twd"],
            "預扣稅": costs["withholding_tax_twd"],
        }
    )
    row["成本合計"] = row["手續費"] + row["滑價"] + row["換匯價差"] + row["預扣稅"]
    return row


def run_group(
    market: MarketData, years: int, dca: bool, preset: str, ief_tax: float | None = None
) -> dict[str, BacktestResult]:
    start = str((market.dates[-1] - pd.DateOffset(years=years)).date())
    kwargs = dict(COST_PRESETS[preset], start=start)
    kwargs.update(DCA_DEFAULTS if dca else {"initial_capital_twd": 1_000_000.0})
    if ief_tax is not None:
        kwargs["withholding_tax_by_ticker"] = {BOND: ief_tax}
    config = BacktestConfig(**kwargs)
    return compare(dca_strategies() if dca else lump_strategies(), market, config)


def report_tables(
    market: MarketData, years: int, dca: bool, preset: str
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, BacktestResult]]:
    """回傳 (主表：IEF 稅率依情境預設, 稅率對照表, 主表的回測結果)。"""
    base = run_group(market, years, dca, preset)
    no_tax = run_group(market, years, dca, preset, ief_tax=0.0)
    main = pd.DataFrame({name: summarize(r, dca) for name, r in base.items()}).T
    key = "XIRR 帳面" if dca else "TWR 年化"
    rows = {}
    for name in base:
        a, b = summarize(base[name], dca), summarize(no_tax[name], dca)
        rows[name] = {
            f"{key}（IEF 稅 30%）": a[key],
            f"{key}（IEF 稅 0%）": b[key],
            "差（百分點）": (b[key] - a[key]) * 100,
            "期末淨值差": b["期末淨值"] - a["期末淨值"],
            "預扣稅（30%）": a["預扣稅"],
            "預扣稅（0%）": b["預扣稅"],
        }
    return main, pd.DataFrame(rows).T, base


FORMATS = {
    "期末淨值": "{:,.0f}",
    "TWR 年化": "{:.2%}",
    "XIRR 帳面": "{:.2%}",
    "XIRR 變現後": "{:.2%}",
    "年化波動": "{:.2%}",
    "最大回撤": "{:.2%}",
    "年化換手率": "{:.1%}",
    "再平衡次數": "{:.0f}",
    "買進筆數": "{:.0f}",
    "賣出筆數": "{:.0f}",
    "手續費": "{:,.0f}",
    "滑價": "{:,.0f}",
    "換匯價差": "{:,.0f}",
    "預扣稅": "{:,.0f}",
    "成本合計": "{:,.0f}",
}


def _fmt(df: pd.DataFrame) -> str:
    formatters = {}
    for col in df.columns:
        if col in FORMATS:
            formatters[col] = FORMATS[col].format
        elif "XIRR" in col or "TWR" in col:
            formatters[col] = "{:.2%}".format
        elif "百分點" in col:
            formatters[col] = "{:+.2f}".format
        else:
            formatters[col] = "{:,.0f}".format
    return df.to_string(formatters=formatters)


def main() -> None:
    parser = argparse.ArgumentParser(description="固定比例再平衡：SPY 60%＋IEF 40%")
    parser.add_argument("--years", type=int, nargs="+", default=[10, 20])
    parser.add_argument("--preset", choices=sorted(COST_PRESETS), default="mainstream")
    args = parser.parse_args()

    market = load_market(["SPY", BOND])
    print(f"SPY 60%＋IEF 40%，成本情境：{args.preset}，新台幣計（成本欄位單位：新台幣元）\n")
    print(NOTES, "\n")
    for years in args.years:
        for dca in (False, True):
            main_table, tax_table, results = report_tables(market, years, dca, args.preset)
            first = next(iter(results.values()))
            start, end = first.metrics()["start"].date(), first.daily.index[-1].date()
            mode = "定期定額每月 NT$10,000（基準：SPY 定期定額）" if dca else "單筆投入 NT$1,000,000（基準：SPY 買進持有）"
            print(f"=== 近 {years} 年 {start} ~ {end}｜{mode} ===")
            print(_fmt(main_table))
            print(f"\n  IEF 預扣稅率 30% vs 0%：")
            print(_fmt(tax_table), "\n")


if __name__ == "__main__":
    main()
