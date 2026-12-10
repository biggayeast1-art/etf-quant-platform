"""總表（2-6）：2-1 到 2-5 的所有策略與基準，近 10／20 年、美元與新台幣，含風險調整指標與顯著性。

起始日：全部用 2-5 的「暖機結束日」（名義起始日之前最後一個月底交易日），同一個起點才能比較。
    定期定額的單位淨值從隔天第一筆入金開始（前面補「入金前一刻 = 1.0」），與單筆投入差 1 天。
基準（延續相同現金流原則）：單筆投入策略對「SPY 買進持有」，定期定額策略對「SPY 定期定額」；同幣別、同成本與稅。
動能策略另外對「9 檔等權重每月再平衡」回歸，判斷動能本身（不只是分散）有沒有貢獻。

執行：.venv\\Scripts\\python -m src.backtest.summary_report
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.backtest.config import COST_PRESETS, DCA_DEFAULTS, BacktestConfig
from src.backtest.engine import compare
from src.backtest.market import MarketData, load_market
from src.backtest.momentum import MomentumRotation
from src.backtest.momentum_report import POOL, SAFE, TOP_N, warmup_end
from src.backtest.strategy import BuyAndHold, DollarCostAveraging, Rebalance
from src.data.rates import get_cp, get_dtb3

MIX = {"SPY": 0.6, "IEF": 0.4}
EQUAL = {t: 1 / len(POOL) for t in POOL}
REPORT_DIR = Path("data/reports")

NOTES = """說明與解讀規則：
  - 所有指標都用單位淨值（TWR）計算；年化報酬為幾何平均（CAGR），Sharpe／Sortino 用日超額報酬的算術平均。
  - 美元無風險利率 = DTB3（3 個月國庫券，依日曆天累計）；新台幣無風險利率 = {rf_twd}。兩種 Sharpe 不可直接比較。
    商業本票含少量信用風險、利率略高於真正的無風險利率，新台幣 Sharpe／alpha 略為保守；月平均延後一個月使用。
  - Sharpe 95% 區間用 Lo (2002) 標準誤（假設報酬獨立同分配，日報酬估計）。
  - 「Sharpe 差 z」：與基準 Sharpe 的差異檢定（Jobson-Korkie／Memmel，月超額報酬）。
  - alpha／beta：月超額報酬對基準回歸，「相對 SPY 的單因子 alpha」，年化 = 月 × 12，t 值用傳統 OLS 標準誤。
    多資產策略（60/40、等權重、動能）的 alpha 包含債券、黃金等資產本身的報酬，不等於選股能力。
  - 單筆投入的基準是 SPY 買進持有；定期定額的基準是 SPY 定期定額（相同現金流）。
  - 若用 --rf-twd 0：beta < 1 的策略 alpha 會被高估約 (1 − beta) × 實際利率
    （回歸式 r − rf = α + β(r_SPY − rf)：真正的 α = 表上 α − (1 − β) × rf）。預設使用商業本票利率，沒有這個偏誤。
  - 解讀：|t| 或 |z| < 2 視為統計上無法區分。同時比較 14 個策略，即使沒有任何真實差異，也大約會有一個碰巧顯著，要更保守。
  - 最長回本：日曆天；* = 期末仍未回到高點（算到期末）。閒置現金不計利息（持有現金多的策略 Sharpe 略被低估）。
  - Calmar 用全期間（傳統定義是最近 36 個月）。不計資本利得稅；預扣稅全部 30%。"""


def lump_strategies() -> list:
    return [
        BuyAndHold("SPY"),
        BuyAndHold("QQQ"),
        BuyAndHold(MIX),
        Rebalance(MIX, every="Q"),
        Rebalance(MIX, band=0.05),
        Rebalance(EQUAL, every="M"),
        MomentumRotation(POOL, top_n=TOP_N),
        MomentumRotation(POOL, top_n=TOP_N, safe=SAFE),
    ]


def dca_strategies() -> list:
    return [
        DollarCostAveraging("SPY"),
        DollarCostAveraging("QQQ"),
        DollarCostAveraging(MIX),
        Rebalance(MIX, every="Q"),
        Rebalance(MIX, band=0.05),
        Rebalance(MIX, band=0.05, cash_flow=True),
    ]


EQUAL_NAME = Rebalance(EQUAL, every="M").name


def label(name: str, dca: bool) -> str:
    name = name.replace(EQUAL_NAME, "9 檔等權重 每月再平衡")
    if dca and not name.startswith("定期定額"):
        name = "定期定額＋" + name
    return name


def run_all(market: MarketData, years: int, preset: str) -> dict:
    start = warmup_end(market, years)
    base = dict(COST_PRESETS[preset], start=str(start.date()))
    lump = compare(lump_strategies(), market, BacktestConfig(**base, initial_capital_twd=1_000_000.0))
    dca = compare(dca_strategies(), market, BacktestConfig(**base, **DCA_DEFAULTS))
    return {"start": start, "lump": lump, "dca": dca}


def summary_rows(runs: dict, currency: str, rf_twd: float | None, dtb3: pd.Series, cp: pd.Series | None = None) -> pd.DataFrame:
    rows = {}
    groups = [
        (False, runs["lump"], runs["lump"][BuyAndHold("SPY").name]),
        (True, runs["dca"], runs["dca"][DollarCostAveraging("SPY").name]),
    ]
    for dca, results, bench in groups:
        for name, r in results.items():
            m = r.risk_metrics(currency, bench, rf_twd=rf_twd, dtb3=dtb3, cp=cp)
            lo, hi = m["sharpe_ci"]
            rows[label(name, dca)] = {
                "年化報酬": m["cagr"],
                "波動": m["volatility"],
                "最大回撤": m["max_drawdown"],
                "最長回本": f"{m['recovery_days']}{'' if m['recovered'] else '*'}",
                "Sharpe": m["sharpe"],
                "95% 區間": f"{lo:.2f}～{hi:.2f}",
                "Sharpe 差 z": m["sharpe_diff_z"],
                "Sortino": m["sortino"],
                "Calmar": m["calmar"],
                "alpha": m["alpha"],
                "alpha t": m["alpha_t"],
                "beta": m["beta"],
                "R²": m["r2"],
                "換手率": r.turnover()["turnover"],
            }
    return pd.DataFrame(rows).T


def momentum_vs_equal(runs: dict, currency: str, rf_twd: float | None, dtb3: pd.Series, cp: pd.Series | None = None) -> pd.DataFrame:
    lump = runs["lump"]
    equal = lump[EQUAL_NAME]
    rows = {}
    for s in lump_strategies():
        if isinstance(s, MomentumRotation):
            m = lump[s.name].risk_metrics(currency, equal, rf_twd=rf_twd, dtb3=dtb3, cp=cp)
            rows[s.name] = {"alpha": m["alpha"], "alpha 標準誤": m["alpha_se"], "alpha t": m["alpha_t"],
                            "beta": m["beta"], "R²": m["r2"], "Sharpe 差 z": m["sharpe_diff_z"], "月數": m["months"]}
    return pd.DataFrame(rows).T


FORMATS = {
    "年化報酬": "{:.2%}", "波動": "{:.2%}", "最大回撤": "{:.2%}", "Sharpe": "{:.2f}", "Sharpe 差 z": "{:+.2f}",
    "Sortino": "{:.2f}", "Calmar": "{:.2f}", "alpha": "{:+.2%}", "alpha 標準誤": "{:.2%}", "alpha t": "{:+.2f}",
    "beta": "{:.2f}", "R²": "{:.2f}", "換手率": "{:.0%}", "月數": "{:.0f}", "最長回本": "{}", "95% 區間": "{}",
}


def fmt(df: pd.DataFrame) -> str:
    return df.to_string(formatters={c: FORMATS[c].format for c in df.columns})


def significant(df: pd.DataFrame) -> list[str]:
    out = []
    for name, row in df.iterrows():
        if abs(row["alpha t"]) >= 2 and abs(row["beta"] - 1) + abs(row["alpha"]) > 1e-9:
            out.append(f"{name}：alpha {row['alpha']:+.2%}（t = {row['alpha t']:+.2f}）")
        if abs(row["Sharpe 差 z"]) >= 2:
            out.append(f"{name}：Sharpe 與基準差異 z = {row['Sharpe 差 z']:+.2f}")
    return out


def monthly_curves(runs: dict, currency: str) -> pd.DataFrame:
    """單筆投入各策略的單位淨值，取每月最後一個交易日（研究頁畫圖用，檔案小）。"""
    from src.metrics.cashflow import _with_base

    cols = {label(name, False): _with_base(r.unit_values(currency)) for name, r in runs["lump"].items()}
    df = pd.DataFrame(cols)
    return df.groupby(df.index.to_period("M")).tail(1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="2-1～2-5 所有策略的風險調整總表")
    parser.add_argument("--years", type=int, nargs="+", default=[10, 20])
    parser.add_argument("--preset", choices=sorted(COST_PRESETS), default="mainstream")
    parser.add_argument("--rf-twd", type=float, default=None,
                        help="改用固定的新台幣無風險利率（年化，小數，例如 0）；預設用央行商業本票 31～90 天")
    args = parser.parse_args(argv)

    market = load_market(POOL + [SAFE])
    dtb3 = get_dtb3()
    print(f"成本情境：{args.preset}；單筆 NT$1,000,000、定期定額每月 NT$10,000\n")
    cp = get_cp()
    twd_text = "商業本票 31～90 天（央行）" if args.rf_twd is None else f"固定 {args.rf_twd:.2%}"
    print(NOTES.format(rf_twd=twd_text), "\n")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    for years in args.years:
        runs = run_all(market, years, args.preset)
        end = runs["lump"][BuyAndHold("SPY").name].daily.index[-1].date()
        for currency in ("USD", "TWD"):
            rf_text = "DTB3" if currency == "USD" else twd_text
            table = summary_rows(runs, currency, args.rf_twd, dtb3, cp)
            print(f"=== 近 {years} 年 {runs['start'].date()} ~ {end}｜{'美元' if currency == 'USD' else '新台幣'}（無風險利率 {rf_text}）===")
            print(fmt(table))
            table.to_csv(REPORT_DIR / f"summary_{years}y_{currency}.csv", encoding="utf-8-sig")
            spy = table.loc["買進持有 SPY 100%"]
            print(f"\n  檢查：SPY 買進持有對自己回歸 alpha = {spy['alpha']:.2e}、beta = {spy['beta']:.6f}、R² = {spy['R²']:.6f}")
            print("\n  動能 vs 9 檔等權重每月再平衡（判斷動能本身的貢獻）：")
            mve = momentum_vs_equal(runs, currency, args.rf_twd, dtb3, cp)
            print(fmt(mve))
            mve.to_csv(REPORT_DIR / f"summary_momentum_vs_equal_{years}y_{currency}.csv", encoding="utf-8-sig")
            monthly_curves(runs, currency).to_csv(REPORT_DIR / f"summary_curves_{years}y_{currency}.csv", encoding="utf-8-sig")
            sig = significant(table)
            print("\n  統計上顯著（|t| 或 |z| >= 2）：" + ("；".join(sig) if sig else "沒有任何一項"), "\n")


if __name__ == "__main__":
    main()
