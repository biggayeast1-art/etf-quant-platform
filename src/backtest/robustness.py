"""2-7 穩健性檢查的計算核心：大量回測的執行器（可多核心）與子期間指標。

效能設計：
    - 每個工作程序只載入（接收）一次市場資料：用 ProcessPoolExecutor 的 initializer 把 MarketData 放進程序的全域變數，
      之後每個工作只傳「策略＋設定」進去，只傳「單位淨值、換手率、成本」回來（不傳整份回測結果）。
    - 回測本身是決定性的（同樣輸入 → 同樣輸出，沒有亂數），所以多核心與單核心的結果逐位元相同；
      報告執行時會抽樣比對，測試也會檢查。
    - 只用 Python 內建的 concurrent.futures，不加新套件。

子期間（樣本內／樣本外）：直接切同一條單位淨值曲線，等於投資人一路持有、在切點「重新開始計分」；
    樣本外第一天的持股來自樣本內最後一次（當時已知資料的）選股，沒有前視偏誤。
"""

from __future__ import annotations

import math
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field

import pandas as pd

from src.backtest.config import BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.data.rates import usd_rf
from src.metrics.cashflow import _with_base
from src.metrics.performance import max_drawdown
from src.metrics.risk import excess_returns, monthly_excess, sharpe_difference_test, sharpe_ratio


@dataclass(frozen=True)
class Job:
    key: tuple  # 識別用，例如 ("grid", "mainstream", 12, 1, 3, "IEF", True)
    strategy: object
    config: BacktestConfig


@dataclass
class Outcome:
    key: tuple
    units_usd: pd.Series  # 單位淨值（含「入金前一刻 = 1.0」基準點）
    units_twd: pd.Series
    turnover: float
    costs_twd: dict[str, float] = field(default_factory=dict)  # 手續費、滑價、換匯價差、預扣稅（新台幣）
    n_trades: int = 0


_MARKET: MarketData | None = None


def _init(market: MarketData) -> None:
    global _MARKET
    _MARKET = market


def _run(job: Job) -> Outcome:
    r = run_backtest(job.strategy, _MARKET, job.config)
    return Outcome(
        key=job.key,
        units_usd=_with_base(r.unit_values("USD")),
        units_twd=_with_base(r.unit_values("TWD")),
        turnover=r.turnover()["turnover"],
        costs_twd=r.cost_summary(),
        n_trades=len(r.trades),
    )


def default_workers() -> int:
    return max(1, min(8, (os.cpu_count() or 1) - 1))


def run_jobs(jobs: list[Job], market: MarketData, workers: int = 1) -> dict[tuple, Outcome]:
    """執行所有回測；workers=1 在本程序依序執行，> 1 用多個程序（結果相同、順序相同）。"""
    keys = [j.key for j in jobs]
    if len(set(keys)) != len(keys):
        raise ValueError("Job.key 重複")
    if workers <= 1:
        _init(market)
        outcomes = [_run(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(market,)) as pool:
            outcomes = list(pool.map(_run, jobs, chunksize=1))
    return {o.key: o for o in outcomes}


def identical(a: Outcome, b: Outcome) -> bool:
    """兩次執行的結果是否逐位元相同（不設誤差容許）。"""
    return (
        a.key == b.key
        and a.units_usd.equals(b.units_usd)
        and a.units_twd.equals(b.units_twd)
        and a.turnover == b.turnover
        and a.costs_twd == b.costs_twd
        and a.n_trades == b.n_trades
    )


# ---------- 子期間指標 ----------

def slice_units(units: pd.Series, start: pd.Timestamp | None = None, end: pd.Timestamp | None = None) -> pd.Series:
    """切出 [start, end] 的單位淨值（start 當天的值當作起點）。"""
    v = units.dropna()
    if start is not None:
        v = v[v.index >= start]
    if end is not None:
        v = v[v.index <= end]
    if len(v) < 2:
        raise ValueError("子期間資料不足")
    return v


def period_stats(units: pd.Series, dtb3: pd.Series, start=None, end=None) -> dict[str, float]:
    """子期間的 CAGR、美元 Sharpe（DTB3）、最大回撤。"""
    v = slice_units(units, start, end)
    years = (v.index[-1] - v.index[0]).days / 365.25
    excess = excess_returns(v, usd_rf(v.index, dtb3))
    return {
        "cagr": (v.iloc[-1] / v.iloc[0]) ** (1 / years) - 1,
        "sharpe": sharpe_ratio(excess),
        "max_drawdown": max_drawdown(v).max_drawdown,
        "years": years,
    }


def memmel_z(units_1: pd.Series, units_2: pd.Series, dtb3: pd.Series, calendar: pd.DatetimeIndex,
             start=None, end=None) -> float:
    """兩條單位淨值在同一子期間的 Sharpe 差異檢定（月超額報酬，2-6 的 Memmel z）。"""
    a, b = slice_units(units_1, start, end), slice_units(units_2, start, end)
    cal = calendar[(calendar >= max(a.index[0], b.index[0])) & (calendar <= min(a.index[-1], b.index[-1]))]
    ea = monthly_excess(a, usd_rf(a.index, dtb3), cal)
    eb = monthly_excess(b, usd_rf(b.index, dtb3), cal)
    return sharpe_difference_test(ea, eb)


def spearman(a: pd.Series, b: pd.Series) -> float:
    """排名相關係數 = 兩者「名次」的 Pearson 相關（pandas 內建的 spearman 需要 scipy，這裡不加依賴）。"""
    df = pd.concat([a, b], axis=1).dropna()
    r = df.iloc[:, 0].rank().corr(df.iloc[:, 1].rank())
    return float(r) if not math.isnan(r) else math.nan


def percentile_rank(values: pd.Series, key) -> float:
    """key 在 values 中的百分位（0 = 最差、1 = 最好；同分取平均名次）。"""
    ranks = values.rank(method="average")
    n = len(values)
    return float((ranks[key] - 1) / (n - 1)) if n > 1 else 1.0


def median_member(values: pd.Series):
    """數值是中位數的那一組（偶數組時取較低的中間那組；同分依 key 排序，結果可重現）。"""
    ordered = sorted(values.index, key=lambda k: (values[k], str(k)))
    return ordered[(len(ordered) - 1) // 2]
