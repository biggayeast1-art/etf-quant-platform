"""動能輪動報告（2-5）：9 檔標的池、12-1 總報酬動能前 3 名，近 10 年與近 20 年。

兩個事先宣告的版本（參數在看結果前固定，不依結果調整）：
    動能 12-1 前 3             每月持有動能前 3 名、等權重
    動能 12-1 前 3＋絕對動能    入選標的動能低於 SHY 時，該位置改持有 SHY
基準：SPY 買進持有、SPY 60%＋IEF 40% 每季再平衡、標的池 9 檔等權重每月再平衡（區分「動能」與「分散」的貢獻）。
所有策略從同一個「暖機結束日」開始：名義起始日之前最後一個月底交易日（第 0 天入金、動能策略當天收盤第一次決策，
隔天月初所有策略同時建倉）。

執行：.venv\\Scripts\\python -m src.backtest.momentum_report
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.backtest.config import COST_PRESETS, BacktestConfig
from src.backtest.engine import compare
from src.backtest.market import MarketData, MarketView, load_market
from src.backtest.momentum import MomentumRotation, Selection
from src.backtest.result import BacktestResult
from src.backtest.strategy import BuyAndHold, Rebalance

POOL = ["SPY", "QQQ", "VTV", "IWM", "EFA", "EEM", "IEF", "GLD", "VNQ"]
SAFE = "SHY"
TOP_N = 3
REPORT_DIR = Path("data/reports")

NOTES = f"""假設與注意事項：
  - 「12-1 動能」實際是 11 個月的總報酬窗口：12 個月前的月底 → 上個月底（最近一個月不用）；SHY 用同一窗口。
  - 總報酬含配息（策略自己用收盤價＋配息計算）；資料不足 13 個月的標的不可入選。
  - 參數（12-1、前 {TOP_N} 名、每月）在看結果前固定；其他參數留給 2-7 穩健性檢查。
  - 選樣偏誤：標的池是「今天」挑的熱門 ETF（已知它們存活、規模大），這個後見之明無法完全消除。
  - 再平衡／換股賣出不計資本利得稅；股息預扣稅全部 30%（含 IEF、SHY 的利息相關配息，偏保守）。
  - 換手率 = min(買進, 賣出) ÷ 平均淨值 ÷ 年數。
  - 近 10 年是美股大多頭，且 2022 年股債同跌；近 20 年涵蓋 2008 金融海嘯。
    在 2-6 加入 Sharpe 等風險調整指標前，不下「哪個策略比較好」的結論，只呈現報酬、風險、成本的取捨。"""


def momentum_strategies() -> list[MomentumRotation]:
    return [MomentumRotation(POOL, top_n=TOP_N), MomentumRotation(POOL, top_n=TOP_N, safe=SAFE)]


EQUAL_WEIGHT = Rebalance({t: 1 / len(POOL) for t in POOL}, every="M")
LABELS = {EQUAL_WEIGHT.name: f"標的池 {len(POOL)} 檔等權重 每月再平衡"}


def all_strategies() -> list:
    return [
        *momentum_strategies(),
        BuyAndHold("SPY"),
        Rebalance({"SPY": 0.6, "IEF": 0.4}, every="Q"),
        Rebalance({t: 1 / len(POOL) for t in POOL}, every="M"),
    ]


def label(name: str) -> str:
    return LABELS.get(name, name)


def warmup_end(market: MarketData, years: int) -> pd.Timestamp:
    """名義起始日之前最後一個月底交易日；若當時可入選的標的不足 TOP_N 檔，往後找第一個足夠的月底。"""
    nominal = market.dates[-1] - pd.DateOffset(years=years)
    probe = MomentumRotation(POOL, top_n=TOP_N)
    month_ends = [i for i in range(len(market.dates) - 1) if MomentumRotation.is_month_end(MarketView(market, i, 0))]
    candidates = [i for i in month_ends if market.dates[i] <= nominal]
    start = candidates[-1] if candidates else month_ends[0]
    for i in [i for i in month_ends if i >= start]:
        if len(probe.select(MarketView(market, i, 0)).scores) >= TOP_N:
            return market.dates[i]
    raise ValueError("沒有任何月底有足夠的可入選標的")


def selections(strategy: MomentumRotation, market: MarketData, start: pd.Timestamp) -> list[Selection]:
    """期間內每個月底的選股（與策略 on_day 用同一個 select，結果完全相同）。"""
    i0 = market.dates.get_loc(start)
    out = []
    for i in range(i0, len(market.dates) - 1):  # 最後一天的決策不會成交
        view = MarketView(market, i, i0)
        if strategy.is_month_end(view):
            out.append(strategy.select(view))
    return out


def selection_stats(sel: list[Selection]) -> tuple[pd.Series, float, list[str]]:
    """(各檔被持有的月份比例, 平均每月換掉幾檔, SHY 啟動的期間)。"""
    held = [{t for t, w in s.weights.items() if w > 0} for s in sel]
    names = POOL + [SAFE]
    share = pd.Series({t: sum(t in h for h in held) / len(held) for t in names})
    changes = [len(h - prev) for prev, h in zip(held, held[1:])]
    avg_changes = sum(changes) / len(changes) if changes else 0.0

    periods, run = [], []
    for s in sel:
        w = s.weights.get(SAFE, 0.0)
        if w > 0:
            run.append((s.date, w))
        elif run:
            periods.append(run)
            run = []
    if run:
        periods.append(run)
    # 決策月 → 持有月（下個月）
    text = [
        f"{(r[0][0] + pd.offsets.MonthBegin(1)).strftime('%Y-%m')}～{(r[-1][0] + pd.offsets.MonthBegin(1)).strftime('%Y-%m')}"
        f"（{len(r)} 個月，SHY 最高 {max(w for _, w in r):.0%}）"
        for r in periods
    ]
    return share, avg_changes, text


def save_selections(sel: list[Selection], path: Path) -> None:
    rows = []
    for s in sel:
        rows.append(
            {
                "決策日": s.date.date(),
                "持有月": (s.date + pd.offsets.MonthBegin(1)).strftime("%Y-%m"),
                "前3名": " ".join(s.picks),
                "換成SHY": " ".join(s.replaced),
                "目標權重": " ".join(f"{t}:{w:.3f}" for t, w in sorted(s.weights.items())),
                "SHY動能": s.safe_score,
                **{f"動能_{t}": s.scores.get(t) for t in POOL},
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def summarize(result: BacktestResult) -> dict:
    m = result.metrics("TWD")
    costs = result.cost_summary()
    t = result.trades
    row = {
        "期末淨值": float(result.daily["nav_twd"].iloc[-1]),
        "TWR 年化": m["twr_annualized"],
        "年化波動": m["volatility"],
        "最大回撤": m["max_drawdown"],
        "回撤谷底": m["mdd_trough"].strftime("%Y-%m"),
        "年化換手率": result.turnover()["turnover"],
        "交易筆數": len(t),
        "手續費": costs["commission_twd"],
        "滑價": costs["slippage_twd"],
        "換匯價差": costs["fx_spread_twd"],
        "預扣稅": costs["withholding_tax_twd"],
    }
    row["成本合計"] = row["手續費"] + row["滑價"] + row["換匯價差"] + row["預扣稅"]
    return row


FORMATS = {
    "期末淨值": "{:,.0f}",
    "TWR 年化": "{:.2%}",
    "年化波動": "{:.2%}",
    "最大回撤": "{:.2%}",
    "回撤谷底": "{}",
    "年化換手率": "{:.0%}",
    "交易筆數": "{:.0f}",
    "手續費": "{:,.0f}",
    "滑價": "{:,.0f}",
    "換匯價差": "{:,.0f}",
    "預扣稅": "{:,.0f}",
    "成本合計": "{:,.0f}",
}


def run_period(market: MarketData, years: int, preset: str) -> dict:
    start = warmup_end(market, years)
    config = BacktestConfig(**COST_PRESETS[preset], start=str(start.date()), initial_capital_twd=1_000_000.0)
    results = compare(all_strategies(), market, config)
    sels = {s.name: selections(s, market, start) for s in momentum_strategies()}
    return {"start": start, "results": results, "selections": sels}


def main() -> None:
    parser = argparse.ArgumentParser(description="動能輪動：12-1 總報酬動能前 3 名")
    parser.add_argument("--years", type=int, nargs="+", default=[10, 20])
    parser.add_argument("--preset", choices=sorted(COST_PRESETS), default="mainstream")
    args = parser.parse_args()

    market = load_market(POOL + [SAFE])
    print(f"標的池：{'、'.join(POOL)}；避險資產：{SAFE}；成本情境：{args.preset}；單筆 NT$1,000,000（新台幣計）\n")
    print(NOTES, "\n")
    for years in args.years:
        out = run_period(market, years, args.preset)
        results = out["results"]
        end = next(iter(results.values())).daily.index[-1].date()
        print(f"=== 近 {years} 年：暖機結束日 {out['start'].date()} ~ {end} ===")
        table = pd.DataFrame({label(name): summarize(r) for name, r in results.items()}).T
        print(table.to_string(formatters={c: FORMATS[c].format for c in table.columns}))

        shares = {}
        for name, sel in out["selections"].items():
            share, avg_changes, shy_periods = selection_stats(sel)
            shares[name] = share
            path = REPORT_DIR / f"momentum_selections_{years}y_{'shy' if SAFE in name else 'plain'}.csv"
            save_selections(sel, path)
            print(f"\n  {name}：{len(sel)} 次決策，平均每月換掉 {avg_changes:.2f} 檔；逐月明細 {path}")
            if SAFE in name:
                print("  絕對動能過濾啟動期間（持有月）：")
                for line in shy_periods or ["（從未啟動）"]:
                    print("    " + line)
        print("\n  各檔被持有的月份比例：")
        print(pd.DataFrame(shares).T.to_string(float_format="{:.0%}".format), "\n")


if __name__ == "__main__":
    main()
