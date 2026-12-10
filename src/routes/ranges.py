"""3-3 功能二：結果範圍。2000 年起每個月初當作一個起點，投資 N 年，看結果分布有多寬。

設計（docs/PLAN.md 3-3）：
    - 方案：定期定額每月 NT$1 萬、單筆 NT$100 萬；以新台幣計，含 3-2 的成本與稅（每日引擎、投資人層級 XIRR）。
    - 價格：三條途徑都用代理序列（src/routes/proxy.py），2000～2026 用同一套資料，起點之間才可比較。
      途徑 3 定期定額每季匯一次（匯款費 NT$800）：② 的結果顯示每月 1 萬時每月匯款被匯款費吃掉，每季是合理的做法。
    - 期間：起點 = 某個月的第一個交易日，終點 = 第 12N 個月的最後一個交易日（不含下一個月初）。
      → 每個起點剛好 12N 次付款；每季匯款在最後一次付款匯完，期末沒有待匯現金。
      可用月份：2000-02～2026-10（資料第一個月無法確認是完整月份；END 2026-11-27 所在的 11 月還沒結束）。
    - 獨立期間數 ≈ 可用月份數 ÷ (12N)：起點互相重疊，起點數不是樣本數。
    - 獨立期間約 5 段以上（1、3、5 年）才顯示第 10／50／90 百分位數（壞／中／好）；
      10、15、20 年只列實際的最差／中間／最好結果與起點日期，避免被當成機率。
"""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd

from src.routes.compare import END, MODES, check_same_cash_flows, default_routes, run_route
from src.routes.investor import investor_view

HORIZONS = (1, 3, 5, 10, 15, 20)
AMOUNTS = {"dca": 10_000.0, "lump": 1_000_000.0}
ROUTE3_INTERVAL = 3
MIN_INDEPENDENT_FOR_PERCENTILES = 5.0
PERCENTILES = (10, 50, 90)


def range_routes():
    """三條途徑；途徑 3 定期定額每季匯一次（單筆不受影響）。"""
    out = []
    for r in default_routes():
        if r.key == "route3":
            r = replace(r, costs={**r.costs, "contribution_interval": ROUTE3_INTERVAL})
        out.append(r)
    return out


# ---------- 期間 ----------
def month_bounds(dates: pd.DatetimeIndex, last_end: str = END) -> pd.DataFrame:
    """每個完整月份的第一個、最後一個交易日。

    完整 = 該月最後一個交易日 <= last_end（END 所在的 11 月最後一個交易日是 11-30，晚於 11-27，自然排除）。
    資料第一天、最後一天所在的月份可能不完整，一律不用：最後一個月之後可能還有交易日；
    第一天之前沒有交易日可比，引擎無法確認它是月初（保守視為不是，會少一次付款）。
    """
    dates = pd.DatetimeIndex(dates).sort_values()
    g = pd.Series(dates, index=dates).groupby(dates.to_period("M"))
    out = pd.DataFrame({"first": g.min(), "last": g.max()})
    out = out[out["last"] <= pd.Timestamp(last_end)]
    return out[(out.index != dates[-1].to_period("M")) & (out.index != dates[0].to_period("M"))]


def windows(dates: pd.DatetimeIndex, years: int, last_end: str = END) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """投資 years 年的所有起點：(起始月第一個交易日, 第 12N 個月最後一個交易日)。"""
    mb = month_bounds(dates, last_end)
    n = 12 * years
    firsts, lasts = mb["first"].to_list(), mb["last"].to_list()
    months = list(mb.index)
    out = []
    for i in range(len(months) - n + 1):
        if (months[i + n - 1] - months[i]).n != n - 1:  # 中間缺月份（資料缺口）就不用
            continue
        out.append((firsts[i], lasts[i + n - 1]))
    return out


def independent_periods(dates: pd.DatetimeIndex, years: int, last_end: str = END) -> float:
    """可用月份數 ÷ (12N)：起點雖多，但不重疊的期間只有這麼多段。"""
    return len(month_bounds(dates, last_end)) / (12 * years)


# ---------- 執行 ----------
@dataclass(frozen=True)
class Job:
    years: int
    mode: str
    start: pd.Timestamp
    end: pd.Timestamp


_STATE: dict = {}


def _init(prices: dict[str, pd.DataFrame], fx: pd.Series) -> None:
    _STATE["prices"], _STATE["fx"] = prices, fx


def run_window(job: Job, prices: dict[str, pd.DataFrame] | None = None, fx: pd.Series | None = None) -> list[dict]:
    """一個起點、一種方案：三條途徑各跑一次。投資人付款的次數與總額必須相同。"""
    prices = prices if prices is not None else _STATE["prices"]
    fx = fx if fx is not None else _STATE["fx"]
    start, end = str(job.start.date()), str(job.end.date())
    views, rows = {}, []
    for route in range_routes():
        result = run_route(route, job.mode, prices, fx, start, end, AMOUNTS[job.mode])
        view = investor_view(result, route.pending_rate)
        views[route.key] = view
        invested = float(view.flows.sum())
        rows.append({
            "years": job.years, "mode": job.mode, "route": route.key, "start": job.start, "end": job.end,
            "payments": len(view.flows), "invested": invested, "wealth": view.liquidation,
            "multiple": view.liquidation / invested, "xirr": view.xirr(),
            "pending_end": float(view.pending.iloc[-1]),
        })
    check_same_cash_flows(views)
    return rows


def run_all(prices: dict[str, pd.DataFrame], fx: pd.Series, horizons=HORIZONS, modes=tuple(MODES),
            last_end: str = END, workers: int = 1) -> pd.DataFrame:
    """所有年數 × 起點 × 方案 × 途徑。workers > 1 用多個程序（結果與順序相同）。"""
    dates = prices["VOO"].dropna(subset=["close"]).index
    jobs = [Job(y, m, s, e) for y in horizons for m in modes for s, e in windows(dates, y, last_end)]
    if workers <= 1:
        out = [run_window(j, prices, fx) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(prices, fx)) as pool:
            out = list(pool.map(run_window, jobs, chunksize=8))
    return pd.DataFrame([row for rows in out for row in rows])


def default_workers() -> int:
    return max(1, min(8, (os.cpu_count() or 1) - 1))


# ---------- 摘要 ----------
def middle_index(values: np.ndarray) -> int:
    """排序後中間那一個「實際」結果的位置（個數為偶數時取較低的那個，不做內插）。"""
    order = np.argsort(values, kind="stable")
    return int(order[(len(values) - 1) // 2])


def summarize(runs: pd.DataFrame, dates: pd.DatetimeIndex, last_end: str = END) -> pd.DataFrame:
    """每個 (年數, 方案, 途徑) 一列。

    獨立期間 >= 5：第 10／50／90 百分位數（線性內插，不一定對應到某個起點）＋ 最差／最好的實際起點。
    獨立期間 < 5：只列實際的最差／中間／最好（依 XIRR 排序）與起點日期，百分位數欄位留空。
    """
    rows = []
    for (years, mode, route), g in runs.groupby(["years", "mode", "route"], sort=False):
        g = g.reset_index(drop=True)
        x = g["xirr"].to_numpy(float)
        indep = independent_periods(dates, years, last_end)
        row = {"years": years, "mode": mode, "route": route, "starts": len(g), "independent": indep,
               "invested": float(g["invested"].iloc[0]), "percentiles_shown": indep >= MIN_INDEPENDENT_FOR_PERCENTILES}
        picks = {"worst": int(np.argmin(x)), "middle": middle_index(x), "best": int(np.argmax(x))}
        for name, i in picks.items():
            row[f"{name}_start"] = g.loc[i, "start"]
            row[f"{name}_xirr"] = g.loc[i, "xirr"]
            row[f"{name}_wealth"] = g.loc[i, "wealth"]
        for p in PERCENTILES:
            if row["percentiles_shown"]:
                row[f"p{p}_xirr"] = float(np.percentile(x, p))
                row[f"p{p}_wealth"] = float(np.percentile(g["wealth"], p))
            else:
                row[f"p{p}_xirr"] = np.nan
                row[f"p{p}_wealth"] = np.nan
        row["share_loss"] = float((g["wealth"] < g["invested"]).mean())  # 期末變現低於投入的起點比例
        rows.append(row)
    return pd.DataFrame(rows)


def route_gaps(runs: pd.DataFrame) -> pd.DataFrame:
    """同一起點、同一方案：途徑 2、3 減途徑 1 的 XIRR 差距（pp）的範圍，對照同一年數內起點之間的差距。"""
    wide = runs.pivot_table(index=["years", "mode", "start"], columns="route", values="xirr")
    rows = []
    for (years, mode), g in wide.groupby(level=["years", "mode"]):
        row = {"years": years, "mode": mode}
        for other in ("route2", "route3"):
            d = (g[other] - g["route1"]) * 100
            row[f"{other}_minus_route1_min"] = float(d.min())
            row[f"{other}_minus_route1_median"] = float(d.median())
            row[f"{other}_minus_route1_max"] = float(d.max())
        r1 = g["route1"] * 100
        row["route1_best_minus_worst"] = float(r1.max() - r1.min())  # 同一年數，起點之間的差距（pp）
        rows.append(row)
    return pd.DataFrame(rows)
