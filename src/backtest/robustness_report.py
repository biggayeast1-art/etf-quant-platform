"""2-7 穩健性檢查報告：動能參數網格、樣本內／外、滾動起始日、逐一移除標的、60/40 敏感度。

所有回測一次建好清單、平行執行（市場資料每個程序只載入一次），再在主程序計算指標。
指標一律用美元單位淨值；Sharpe 的無風險利率是 DTB3。單筆投入 NT$1,000,000。
所有組合都列出（含表現差的），存成 CSV；報告呈現分布，不挑最佳組合展示。

執行：.venv\\Scripts\\python -m src.backtest.robustness_report（--workers 1 = 單核心）
"""

from __future__ import annotations

import argparse
import itertools
import time
from pathlib import Path

import numpy as np
import pandas as pd

from src.backtest.config import COST_PRESETS, BacktestConfig
from src.backtest.market import MarketData, MarketView, load_market
from src.backtest.momentum import MomentumRotation
from src.backtest.momentum_report import POOL, SAFE, TOP_N, warmup_end
from src.backtest.robustness import (
    Job, Outcome, default_workers, identical, median_member, memmel_z, percentile_rank, period_stats,
    run_jobs, spearman,
)
from src.backtest.strategy import BuyAndHold, Rebalance
from src.data.rates import get_dtb3

REPORT_DIR = Path("data/reports")
PRESETS = ("mainstream", "conservative")
CAPITAL = 1_000_000.0

LOOKBACKS, SKIPS, TOPS, BONDS, RESETS = (6, 9, 12), (0, 1), (2, 3, 4), ("IEF", "TLT"), (True, False)
PREFIXED = (12, 1, TOP_N, "IEF", True)  # 2-5 事先固定的參數
IS_END_YEAR = 2014
ROLL_YEARS = 10
MIX = {"SPY": 0.6, "IEF": 0.4}
MATERIAL_DD = 0.01  # 最大回撤差距超過 1 個百分點才算「有降低／加深」，以內視為相同


def pool_for(bond: str) -> list[str]:
    return [bond if t == "IEF" else t for t in POOL]


def equal(pool: list[str]) -> Rebalance:
    return Rebalance({t: 1 / len(pool) for t in pool}, every="M")


def combo_name(combo: tuple) -> str:
    lb, sk, top, bond, reset = combo
    return f"{lb}-{sk} 前{top} {bond} {'重設' if reset else '不重設'}"


PREFIXED_NAME = combo_name(PREFIXED)


def config(preset: str, start: pd.Timestamp, end: pd.Timestamp | None = None, **extra) -> BacktestConfig:
    return BacktestConfig(
        **COST_PRESETS[preset], start=str(start.date()), end=str(end.date()) if end is not None else None,
        initial_capital_twd=CAPITAL, **extra,
    )


# ---------- 期間 ----------

def month_end_indices(market: MarketData) -> list[int]:
    return [i for i in range(len(market.dates) - 1) if MomentumRotation.is_month_end(MarketView(market, i, 0))]


def full_start(market: MarketData) -> pd.Timestamp:
    """9 檔加上 TLT 全部滿 13 個月、可入選的第一個月底（網格、樣本內、移除標的共用的起點）。"""
    every = list(dict.fromkeys(POOL + ["TLT"]))
    probe = MomentumRotation(every, top_n=1)
    for i in month_end_indices(market):
        if len(probe.select(MarketView(market, i, 0)).scores) == len(every):
            return market.dates[i]
    raise ValueError("找不到所有標的都可入選的月底")


def last_trading_day(market: MarketData, year: int) -> pd.Timestamp:
    days = market.dates[market.dates.year == year]
    if len(days) == 0:
        raise ValueError(f"{year} 年沒有交易日")
    return days[-1]


def rolling_windows(market: MarketData, first_year: int) -> list[tuple[int, pd.Timestamp, pd.Timestamp]]:
    """每年 1 月為起點的 10 年期：起點 = 前一年最後一個交易日（暖機結束日），終點 = 第 10 年最後一個交易日。
    只保留終點在資料範圍內、且該年 12 月完整的期間。"""
    out = []
    year = first_year
    last = market.dates[-1]
    while True:
        end_year = year + ROLL_YEARS - 1
        if end_year >= last.year and not (last.month == 12 and last.day >= 28):
            break
        out.append((year, last_trading_day(market, year - 1), last_trading_day(market, end_year)))
        year += 1
    return out


# ---------- 回測清單 ----------

def grid_combos() -> list[tuple]:
    return list(itertools.product(LOOKBACKS, SKIPS, TOPS, BONDS, RESETS))


def momentum_for(combo: tuple) -> MomentumRotation:
    lb, sk, top, bond, reset = combo
    return MomentumRotation(pool_for(bond), top_n=top, lookback=lb, skip=sk, reset=reset)


ROLL_STRATEGIES = {
    "動能 12-1 前 3": lambda: MomentumRotation(POOL, top_n=TOP_N),
    "動能＋絕對動能": lambda: MomentumRotation(POOL, top_n=TOP_N, safe=SAFE),
    "60/40 每季再平衡": lambda: Rebalance(MIX, every="Q"),
    "9 檔等權重": lambda: equal(POOL),
    "SPY 買進持有": lambda: BuyAndHold("SPY"),
}

SENS_STRATEGIES = {
    "買進持有": lambda: BuyAndHold(MIX),
    "每月": lambda: Rebalance(MIX, every="M"),
    "每季": lambda: Rebalance(MIX, every="Q"),
    "每年": lambda: Rebalance(MIX, every="Y"),
    "門檻 3%": lambda: Rebalance(MIX, band=0.03),
    "門檻 5%": lambda: Rebalance(MIX, band=0.05),
    "門檻 10%": lambda: Rebalance(MIX, band=0.10),
}


def build_jobs(market: MarketData, start: pd.Timestamp, windows: list) -> list[Job]:
    jobs = []
    for preset in PRESETS:
        for combo in grid_combos():
            jobs.append(Job(("grid", preset, combo), momentum_for(combo), config(preset, start)))
        for bond in BONDS:
            jobs.append(Job(("eq", preset, bond), equal(pool_for(bond)), config(preset, start)))
        for year, s, e in windows:
            for name, make in ROLL_STRATEGIES.items():
                jobs.append(Job(("roll", preset, year, name), make(), config(preset, s, e)))
        for years in (10, 20):
            s = warmup_end(market, years)
            for tax in (0.0, 0.30):
                for name, make in SENS_STRATEGIES.items():
                    extra = {"withholding_tax_by_ticker": {"IEF": tax}}
                    jobs.append(Job(("sens", preset, years, tax, name), make(), config(preset, s, **extra)))
    # 逐一移除標的（主流成本、事先固定參數）
    jobs.append(Job(("loo", None, "safe"), MomentumRotation(POOL, top_n=TOP_N, safe=SAFE), config("mainstream", start)))
    for drop in POOL:
        rest = [t for t in POOL if t != drop]
        jobs.append(Job(("loo", drop, "mom"), MomentumRotation(rest, top_n=TOP_N), config("mainstream", start)))
        jobs.append(Job(("loo", drop, "safe"), MomentumRotation(rest, top_n=TOP_N, safe=SAFE), config("mainstream", start)))
        jobs.append(Job(("loo", drop, "eq"), equal(rest), config("mainstream", start)))
    return jobs


def total_cost(o: Outcome) -> float:
    return sum(o.costs_twd.values())


# ---------- 1. 網格 ----------

def grid_table(out: dict, dtb3: pd.Series, preset: str, is_end: pd.Timestamp) -> pd.DataFrame:
    rows = []
    eq = {b: period_stats(out[("eq", preset, b)].units_usd, dtb3) for b in BONDS}
    eq_is = {b: period_stats(out[("eq", preset, b)].units_usd, dtb3, end=is_end) for b in BONDS}
    eq_oos = {b: period_stats(out[("eq", preset, b)].units_usd, dtb3, start=is_end) for b in BONDS}
    for combo in grid_combos():
        o = out[("grid", preset, combo)]
        full = period_stats(o.units_usd, dtb3)
        ins = period_stats(o.units_usd, dtb3, end=is_end)
        oos = period_stats(o.units_usd, dtb3, start=is_end)
        bond = combo[3]
        rows.append({
            "combo": combo, "組合": combo_name(combo), "回看": combo[0], "跳過": combo[1], "持有": combo[2],
            "債券": bond, "重設": combo[4],
            "年化報酬": full["cagr"], "Sharpe": full["sharpe"], "最大回撤": full["max_drawdown"],
            "換手率": o.turnover, "累計成本": total_cost(o) / CAPITAL,
            "等權重 Sharpe": eq[bond]["sharpe"], "等權重 年化": eq[bond]["cagr"],
            "Sharpe 勝": full["sharpe"] > eq[bond]["sharpe"], "年化勝": full["cagr"] > eq[bond]["cagr"],
            "樣本內 Sharpe": ins["sharpe"], "樣本外 Sharpe": oos["sharpe"],
            "樣本內 勝等權重": ins["sharpe"] > eq_is[bond]["sharpe"], "樣本外 勝等權重": oos["sharpe"] > eq_oos[bond]["sharpe"],
        })
    df = pd.DataFrame(rows).set_index("組合")  # 索引用組合名稱（字串）
    df.index.name = None
    df["樣本內排名"] = df["樣本內 Sharpe"].rank(ascending=False, method="min").astype(int)
    df["樣本外排名"] = df["樣本外 Sharpe"].rank(ascending=False, method="min").astype(int)
    df["全期排名"] = df["Sharpe"].rank(ascending=False, method="min").astype(int)
    return df


def distribution(df: pd.DataFrame, cols: list[str], prefixed) -> pd.DataFrame:
    rows = {}
    for c in cols:
        s = df[c]
        rows[c] = {
            "最差": s.min(), "25%": s.quantile(0.25), "中位數": s.median(), "75%": s.quantile(0.75), "最好": s.max(),
            "事先固定": s[prefixed], "事先固定百分位": percentile_rank(s, prefixed),
        }
    return pd.DataFrame(rows).T  # 最大回撤是負數：最差 = 最小值（跌最深）


def by_parameter(df: pd.DataFrame) -> pd.DataFrame:
    """每個參數取值下，其餘參數全部組合的 Sharpe 中位數與勝過等權重的比例。"""
    rows = []
    for col in ("回看", "跳過", "持有", "債券", "重設"):
        for value, g in df.groupby(col):
            rows.append({"參數": col, "取值": value, "組數": len(g), "Sharpe 中位數": g["Sharpe"].median(),
                         "Sharpe 勝等權重比例": g["Sharpe 勝"].mean(), "換手率中位數": g["換手率"].median()})
    return pd.DataFrame(rows).set_index(["參數", "取值"])


# ---------- 輸出格式 ----------

def pct(x: float) -> str:
    return f"{x:.2%}"


def show(df: pd.DataFrame, formats: dict[str, str]) -> str:
    fm = {c: (lambda f: (lambda v: f.format(v)))(f) for c, f in formats.items() if c in df.columns}
    return df.to_string(formatters=fm)


GRID_FMT = {"年化報酬": "{:.2%}", "Sharpe": "{:.2f}", "最大回撤": "{:.1%}", "換手率": "{:.0%}", "累計成本": "{:.1%}",
            "樣本內 Sharpe": "{:.2f}", "樣本外 Sharpe": "{:.2f}"}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="2-7 穩健性檢查")
    parser.add_argument("--workers", type=int, default=default_workers(), help="平行程序數；1 = 單核心")
    args = parser.parse_args(argv)
    tests: list[dict] = []  # 顯著性檢定結果（研究結果版本與 claims 檢查用）

    market = load_market(list(dict.fromkeys(POOL + ["TLT", SAFE])))
    dtb3 = get_dtb3()
    start = full_start(market)
    is_end = last_trading_day(market, IS_END_YEAR)
    windows = rolling_windows(market, start.year + 1)
    jobs = build_jobs(market, start, windows)
    t0 = time.perf_counter()
    out = run_jobs(jobs, market, workers=args.workers)
    elapsed = time.perf_counter() - t0
    # 抽樣比對：多核心結果必須與單核心逐位元相同
    sample = [j for j in jobs if j.key in {("grid", "mainstream", PREFIXED), ("grid", "conservative", (6, 0, 2, "TLT", False)),
                                           ("eq", "mainstream", "IEF"), ("loo", "QQQ", "safe")}]
    t1 = time.perf_counter()
    check = run_jobs(sample, market, workers=1)
    single_each = (time.perf_counter() - t1) / len(sample)
    same = all(identical(out[k], check[k]) for k in check)
    print(f"回測 {len(jobs)} 次，{args.workers} 個程序，耗時 {elapsed:.0f} 秒（單核心約每次 {single_each:.1f} 秒）")
    print(f"抽樣 {len(sample)} 次單核心重跑，與平行結果逐位元相同：{'是' if same else '否（有問題！）'}")
    if not same:
        raise SystemExit("平行與單核心結果不一致")
    print(f"網格期間 {start.date()} ~ {market.dates[-1].date()}；樣本內到 {is_end.date()}，樣本外從 {is_end.date()} 起算")
    print(f"事先固定：{combo_name(PREFIXED)}（2-5）。Sharpe 為美元、DTB3；累計成本 = 各項成本合計 ÷ 期初本金")
    print("注意：保守成本的最低交易金額是 1,000 美元（最低手續費 10 美元 ÷ 1%）。單筆 NT$100 萬（約 3 萬美元）分 9 檔時，"
          "每月再平衡的小額調整多半低於門檻而不交易，\n      等權重在保守成本下實際上變成「偏離夠大才調整」，"
          "所以保守 vs 主流的差異不只是成本，也包含交易行為的改變（動能每次都是整檔換股，幾乎不受門檻影響）。\n")
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    answers: dict[str, list[str]] = {"q1": [], "q2": [], "q3": [], "q4": []}

    # ===== 1. 網格 =====
    grids = {}
    for preset in PRESETS:
        df = grid_table(out, dtb3, preset, is_end)
        grids[preset] = df
        print(f"===== 1. 動能參數網格（72 組，{preset}）=====")
        print("分布：")
        print(show(distribution(df, ["年化報酬", "Sharpe", "最大回撤", "換手率", "累計成本"], PREFIXED_NAME),
                   {c: "{:.3f}" for c in ["最差", "25%", "中位數", "75%", "最好", "事先固定"]} | {"事先固定百分位": "{:.0%}"}))
        eq = {b: df[df["債券"] == b]["等權重 Sharpe"].iloc[0] for b in BONDS}
        print(f"贏過同標的池 9 檔等權重：Sharpe {df['Sharpe 勝'].mean():.0%}（{df['Sharpe 勝'].sum()}/72）、"
              f"年化報酬 {df['年化勝'].mean():.0%}（{df['年化勝'].sum()}/72）；"
              f"等權重 Sharpe：IEF 池 {eq['IEF']:.2f}、TLT 池 {eq['TLT']:.2f}")
        print("各參數取值（其餘參數全部組合）：")
        print(show(by_parameter(df), {"Sharpe 中位數": "{:.3f}", "Sharpe 勝等權重比例": "{:.0%}", "換手率中位數": "{:.0%}"}))
        best = df["Sharpe"].idxmax()
        med = median_member(df["Sharpe"])
        combo_of = df["combo"]
        z_best = memmel_z(out[("grid", preset, combo_of[best])].units_usd, out[("grid", preset, PREFIXED)].units_usd, dtb3, market.dates)
        z_med = memmel_z(out[("grid", preset, PREFIXED)].units_usd, out[("grid", preset, combo_of[med])].units_usd, dtb3, market.dates)
        print(f"Memmel 差異檢定（月超額報酬，全期間）：網格最佳 {best}（{df.loc[best, 'Sharpe']:.2f}）"
              f" vs 事先固定（{df.loc[PREFIXED_NAME, 'Sharpe']:.2f}）z = {z_best:+.2f}；"
              f"事先固定 vs 中位數那組 {med}（{df.loc[med, 'Sharpe']:.2f}）z = {z_med:+.2f}")
        print("全部 72 組（依全期 Sharpe 排序）：")
        cols = ["年化報酬", "Sharpe", "最大回撤", "換手率", "累計成本", "Sharpe 勝", "全期排名"]
        print(show(df.sort_values("Sharpe", ascending=False)[cols], GRID_FMT), "\n")
        answers["q1"].append(f"{preset}：事先固定 Sharpe {df.loc[PREFIXED_NAME, 'Sharpe']:.2f}，網格中位數 {df['Sharpe'].median():.2f}，"
                             f"百分位 {percentile_rank(df['Sharpe'], PREFIXED_NAME):.0%}（第 {df.loc[PREFIXED_NAME, '全期排名']} 名／72）")
        answers["q4"].append(f"{preset}：網格最佳 vs 事先固定 z = {z_best:+.2f}；事先固定 vs 中位數 z = {z_med:+.2f}")
        tests += [{"成本": preset, "檢定": "網格最佳 vs 事先固定（全期）", "A": best, "B": PREFIXED_NAME, "z": z_best},
                  {"成本": preset, "檢定": "事先固定 vs 網格中位數（全期）", "A": PREFIXED_NAME, "B": med, "z": z_med}]
        answers["q2"].append(f"{preset}：網格中贏過等權重的比例 Sharpe {df['Sharpe 勝'].mean():.0%}、年化 {df['年化勝'].mean():.0%}")

    # ===== 2. 樣本內／外 =====
    is_rows = []
    for preset in PRESETS:
        df = grids[preset]
        best_is = df["樣本內 Sharpe"].idxmax()
        top5 = df.sort_values("樣本內 Sharpe", ascending=False).head(5)
        rho = spearman(df["樣本內 Sharpe"], df["樣本外 Sharpe"])
        tests.append({"成本": preset, "檢定": "樣本內外 Sharpe 排名相關（Spearman）", "A": "72 組", "B": "", "z": rho})
        z = memmel_z(out[("grid", preset, df.loc[best_is, "combo"])].units_usd, out[("grid", preset, PREFIXED)].units_usd, dtb3,
                     market.dates, start=is_end)
        print(f"===== 2. 樣本內 {start.date()}～{is_end.date()} ／樣本外 {is_end.date()}～（{preset}）=====")
        print(f"樣本內最佳：{best_is}，樣本內 Sharpe {df.loc[best_is, '樣本內 Sharpe']:.2f}"
              f" → 樣本外 Sharpe {df.loc[best_is, '樣本外 Sharpe']:.2f}，樣本外排名 {df.loc[best_is, '樣本外排名']}／72")
        print(f"事先固定：樣本內第 {df.loc[PREFIXED_NAME, '樣本內排名']} 名（{df.loc[PREFIXED_NAME, '樣本內 Sharpe']:.2f}）、"
              f"樣本外第 {df.loc[PREFIXED_NAME, '樣本外排名']} 名（{df.loc[PREFIXED_NAME, '樣本外 Sharpe']:.2f}）")
        print(f"樣本外：樣本內最佳 vs 事先固定 Memmel z = {z:+.2f}")
        tests.append({"成本": preset, "檢定": "樣本外：樣本內最佳 vs 事先固定", "A": best_is, "B": PREFIXED_NAME, "z": z})
        print(f"72 組樣本內與樣本外 Sharpe 的排名相關（Spearman）= {rho:+.2f}；"
              f"樣本外 Sharpe 中位數 {df['樣本外 Sharpe'].median():.2f}；"
              f"贏過等權重比例 樣本內 {df['樣本內 勝等權重'].mean():.0%} → 樣本外 {df['樣本外 勝等權重'].mean():.0%}")
        print("樣本內前 5 名在樣本外的排名：")
        print(show(top5[["樣本內 Sharpe", "樣本內排名", "樣本外 Sharpe", "樣本外排名"]], GRID_FMT), "\n")
        is_rows.append(df.assign(成本=preset))
        answers["q4"].append(f"{preset}：樣本內最佳在樣本外排第 {df.loc[best_is, '樣本外排名']}／72，排名相關 {rho:+.2f}")
    pd.concat(is_rows).drop(columns=["combo"]).to_csv(REPORT_DIR / "robustness_grid.csv", encoding="utf-8-sig")

    # ===== 3. 滾動起始日 =====
    roll_rows = []
    for preset in PRESETS:
        for year, s, e in windows:
            for name in ROLL_STRATEGIES:
                o = out[("roll", preset, year, name)]
                st = period_stats(o.units_usd, dtb3)
                twd = period_stats(o.units_twd, dtb3)  # 只取年化與回撤（Sharpe 欄位用的是美元利率，不使用）
                c = o.costs_twd
                total = sum(c.values())
                roll_rows.append({
                    "成本": preset, "起點": year, "期間": f"{s.date()}～{e.date()}", "策略": name,
                    "年化報酬": st["cagr"], "Sharpe": st["sharpe"], "最大回撤": st["max_drawdown"],
                    "含 2008": year <= 2008, "換手率": o.turnover, "累計成本": total / CAPITAL,
                    "預扣稅占比": c["withholding_tax_twd"] / total if total else np.nan,
                    "交易成本占比": (c["commission_twd"] + c["slippage_twd"]) / total if total else np.nan,
                    "換匯占比": c["fx_spread_twd"] / total if total else np.nan,
                    "年化報酬（新台幣）": twd["cagr"], "最大回撤（新台幣）": twd["max_drawdown"],
                })
    roll = pd.DataFrame(roll_rows)
    roll.to_csv(REPORT_DIR / "robustness_rolling.csv", index=False, encoding="utf-8-sig")
    print(f"===== 3. 滾動起始日（每年 1 月起算 10 年，{windows[0][0]}～{windows[-1][0]} 共 {len(windows)} 個起點）=====")
    print("注意：相鄰期間共用 9 年，不是獨立的證據；只能描述，不能當統計檢定。\n")
    for preset in PRESETS:
        r = roll[roll["成本"] == preset]
        print(f"--- {preset} ---")
        dist = r.groupby("策略", sort=False)[["年化報酬", "Sharpe", "最大回撤"]].agg(["min", "median", "max"])
        dist.columns = [f"{a} {b.replace('min', '最低').replace('median', '中位').replace('max', '最高')}" for a, b in dist.columns]
        print(dist.to_string(float_format=lambda v: f"{v:.3f}"))
        wide = r.pivot(index="起點", columns="策略", values="Sharpe")
        cagr = r.pivot(index="起點", columns="策略", values="年化報酬")
        mdd = r.pivot(index="起點", columns="策略", values="最大回撤")
        win_s = (wide["動能 12-1 前 3"] > wide["9 檔等權重"])
        win_c = (cagr["動能 12-1 前 3"] > cagr["9 檔等權重"])
        diff = wide["動能 12-1 前 3"] - wide["9 檔等權重"]
        print(f"動能贏過 9 檔等權重：Sharpe {win_s.mean():.0%}（{win_s.sum()}/{len(win_s)}）、年化 {win_c.mean():.0%}（{win_c.sum()}/{len(win_c)}）；"
              f"Sharpe 差 最低 {diff.min():+.2f}、中位 {diff.median():+.2f}、最高 {diff.max():+.2f}")
        # 第 5 點：絕對動能是否每個起點都降低最大回撤
        reduce = mdd["動能＋絕對動能"] - mdd["動能 12-1 前 3"]  # 正數 = 回撤較淺
        table = pd.DataFrame({
            "動能 回撤": mdd["動能 12-1 前 3"], "＋絕對動能 回撤": mdd["動能＋絕對動能"], "改善（百分點）": reduce * 100,
            "SPY 回撤": mdd["SPY 買進持有"], "動能−等權重 Sharpe": diff, "含 2008": [y <= 2008 for y in mdd.index],
        })
        print("各起點：")
        print(table.to_string(float_format=lambda v: f"{v:.3f}"))
        with08, without08 = reduce[table["含 2008"]], reduce[~table["含 2008"]]

        def tally(x: pd.Series) -> str:
            return (f"降低 {(x > MATERIAL_DD).sum()}、幾乎相同 {(x.abs() <= MATERIAL_DD).sum()}、"
                    f"加深 {(x < -MATERIAL_DD).sum()}（共 {len(x)}，平均 {x.mean() * 100:+.1f} 百分點）")

        print(f"絕對動能對最大回撤的影響（差距 > {MATERIAL_DD:.0%} 才算）：含 2008 的起點 {tally(with08)}；不含 2008 的起點 {tally(without08)}")
        share = r.groupby("策略", sort=False)[["預扣稅占比", "交易成本占比", "換匯占比"]].agg(["min", "median", "max"])
        share.columns = [f"{a} {b.replace('min', '最低').replace('median', '中位').replace('max', '最高')}" for a, b in share.columns]
        print("成本結構（各項占總成本比例）在各起點的範圍：")
        print(share.to_string(float_format=lambda v: f"{v:.0%}"), "\n")
        answers["q2"].append(f"{preset}：滾動 {len(win_s)} 個起點中動能 Sharpe 贏等權重 {win_s.sum()} 次，"
                             f"Sharpe 差從 {diff.min():+.2f} 到 {diff.max():+.2f}")
        answers["q4"].append(f"{preset}：絕對動能對最大回撤——含 2008 的起點 {tally(with08)}；不含 2008 {tally(without08)}")

    # ===== 4. 逐一移除標的 =====
    full_mom = period_stats(out[("grid", "mainstream", PREFIXED)].units_usd, dtb3)
    full_safe = period_stats(out[("loo", None, "safe")].units_usd, dtb3)
    full_eq = period_stats(out[("eq", "mainstream", "IEF")].units_usd, dtb3)
    rows = [{"拿掉": "（全部 9 檔）", "動能 Sharpe": full_mom["sharpe"], "動能 年化": full_mom["cagr"],
             "＋絕對動能 Sharpe": full_safe["sharpe"], "等權重 Sharpe": full_eq["sharpe"],
             "動能−等權重": full_mom["sharpe"] - full_eq["sharpe"], "＋絕對−等權重": full_safe["sharpe"] - full_eq["sharpe"]}]
    for drop in POOL:
        m = period_stats(out[("loo", drop, "mom")].units_usd, dtb3)
        sf = period_stats(out[("loo", drop, "safe")].units_usd, dtb3)
        eq = period_stats(out[("loo", drop, "eq")].units_usd, dtb3)
        rows.append({"拿掉": drop, "動能 Sharpe": m["sharpe"], "動能 年化": m["cagr"], "＋絕對動能 Sharpe": sf["sharpe"],
                     "等權重 Sharpe": eq["sharpe"], "動能−等權重": m["sharpe"] - eq["sharpe"],
                     "＋絕對−等權重": sf["sharpe"] - eq["sharpe"]})
    loo = pd.DataFrame(rows).set_index("拿掉")
    loo["動能 Sharpe 變化"] = loo["動能 Sharpe"] - full_mom["sharpe"]
    loo.to_csv(REPORT_DIR / "robustness_leave_one_out.csv", encoding="utf-8-sig")
    print(f"===== 4. 逐一移除標的（mainstream，{start.date()} 起，事先固定 12-1／前 3；等權重也拿掉同一檔）=====")
    print(loo.to_string(float_format=lambda v: f"{v:+.3f}"))
    moved = loo["動能 Sharpe 變化"].drop("（全部 9 檔）")
    flip = (np.sign(loo["動能−等權重"].drop("（全部 9 檔）")) != np.sign(loo.loc["（全部 9 檔）", "動能−等權重"])).sum()
    print(f"拿掉單一標的造成的動能 Sharpe 變化：{moved.min():+.3f}（{moved.idxmin()}）～{moved.max():+.3f}（{moved.idxmax()}）；"
          f"QQQ {moved['QQQ']:+.3f}、GLD {moved['GLD']:+.3f}；「動能−等權重」正負號改變 {flip}/9 次\n")
    answers["q3"].append(f"Sharpe 變化 {moved.min():+.3f}（拿掉 {moved.idxmin()}）～{moved.max():+.3f}（拿掉 {moved.idxmax()}），"
                         f"QQQ {moved['QQQ']:+.3f}、GLD {moved['GLD']:+.3f}；相對等權重的正負號改變 {flip}/9 次")

    pd.DataFrame(tests).to_csv(REPORT_DIR / "robustness_tests.csv", index=False, encoding="utf-8-sig")

    # ===== 5. 60/40 敏感度 =====
    sens_rows = []
    for preset in PRESETS:
        for years in (10, 20):
            for tax in (0.0, 0.30):
                for name in SENS_STRATEGIES:
                    o = out[("sens", preset, years, tax, name)]
                    st = period_stats(o.units_usd, dtb3)
                    sens_rows.append({"成本": preset, "期間": f"近 {years} 年", "IEF 預扣稅": f"{tax:.0%}", "方式": name,
                                      "年化報酬": st["cagr"], "Sharpe": st["sharpe"], "最大回撤": st["max_drawdown"],
                                      "換手率": o.turnover, "累計成本": sum(o.costs_twd.values()) / CAPITAL})
    sens = pd.DataFrame(sens_rows)
    sens.to_csv(REPORT_DIR / "robustness_6040.csv", index=False, encoding="utf-8-sig")
    print("===== 5. SPY 60%＋IEF 40% 再平衡敏感度（單筆投入）=====")
    for (preset, period), g in sens.groupby(["成本", "期間"], sort=False):
        wide = g.pivot(index="方式", columns="IEF 預扣稅", values=["年化報酬", "Sharpe", "換手率", "累計成本"])
        wide = wide.reindex(list(SENS_STRATEGIES))
        print(f"--- {preset}，{period} ---")
        print(wide.to_string(float_format=lambda v: f"{v:.3f}"))
        spread = g.groupby("IEF 預扣稅")["Sharpe"].agg(lambda s: s.max() - s.min())
        print(f"7 種方式的 Sharpe 最大差距：{', '.join(f'稅 {k} {v:.3f}' for k, v in spread.items())}")
    print()

    # ===== 結論 =====
    print("===== 6. 報告要回答的問題（數字；解讀見 PLAN.md 2-7）=====")
    titles = {"q1": "事先固定的參數是否接近網格中位數？", "q2": "結論在不同起點、不同成本下是否一致？",
              "q3": "動能是否依賴特定標的？", "q4": "哪些可以確定、哪些無法和運氣區分（|z| < 2 = 無法區分）？"}
    for k, title in titles.items():
        print(title)
        for line in answers[k]:
            print("  - " + line)


if __name__ == "__main__":
    main()
