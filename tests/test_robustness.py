"""2-7 穩健性檢查的計算核心：多核心結果與單核心逐位元相同、子期間指標、排名工具的手算。"""

import math

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import COST_PRESETS, BacktestConfig
from src.backtest.momentum import MomentumRotation
from src.backtest.robustness import (
    Job, identical, median_member, memmel_z, percentile_rank, period_stats, run_jobs, slice_units, spearman,
)
from src.backtest.strategy import BuyAndHold, Rebalance
from tests.test_backtest_engine import random_market

UNIVERSE = ["AAA", "BBB", "CCC", "DDD"]


def dtb3_for(dates):
    return pd.Series(4.0, index=pd.date_range(dates[0] - pd.Timedelta(days=10), dates[-1]))


def small_jobs():
    cfg = BacktestConfig(**COST_PRESETS["mainstream"])
    return [
        Job(("mom", 2), MomentumRotation(UNIVERSE, top_n=2), cfg),
        Job(("mom", 2, "keep"), MomentumRotation(UNIVERSE, top_n=2, reset=False), cfg),
        Job(("mom", 2, "shy"), MomentumRotation(UNIVERSE, top_n=2, safe="SHY"), cfg),
        Job(("eq",), Rebalance({t: 0.25 for t in UNIVERSE}, every="M"), cfg),
        Job(("bh",), BuyAndHold("AAA"), cfg),
    ]


def test_parallel_results_identical_to_single_core():
    market, _ = random_market(n=700, tickers=tuple(UNIVERSE + ["SHY"]))
    single = run_jobs(small_jobs(), market, workers=1)
    multi = run_jobs(small_jobs(), market, workers=2)
    assert list(single) == list(multi)  # 順序相同
    for key in single:
        assert identical(single[key], multi[key]), key  # 逐位元相同，不設誤差容許


def test_duplicate_keys_rejected():
    market, _ = random_market(n=50)
    cfg = BacktestConfig()
    with pytest.raises(ValueError, match="重複"):
        run_jobs([Job(("x",), BuyAndHold("AAA"), cfg), Job(("x",), BuyAndHold("BBB"), cfg)], market)


def test_period_stats_full_period_matches_risk_metrics():
    from src.backtest.engine import run_backtest

    market, _ = random_market(n=700, tickers=tuple(UNIVERSE + ["SHY"]))
    dtb3 = dtb3_for(market.dates)
    r = run_backtest(MomentumRotation(UNIVERSE, top_n=2), market, BacktestConfig())
    out = run_jobs([Job(("m",), MomentumRotation(UNIVERSE, top_n=2), BacktestConfig())], market)[("m",)]
    full = period_stats(out.units_usd, dtb3)
    ref = r.risk_metrics("USD", dtb3=dtb3)
    assert full["sharpe"] == pytest.approx(ref["sharpe"], rel=1e-12)
    assert full["max_drawdown"] == pytest.approx(ref["max_drawdown"], rel=1e-12)
    # 子期間：起點那天的值當作 1
    cut = market.dates[300]
    later = slice_units(out.units_usd, start=cut)
    assert later.index[0] == cut
    sub = period_stats(out.units_usd, dtb3, start=cut)
    years = (later.index[-1] - cut).days / 365.25
    assert sub["cagr"] == pytest.approx((later.iloc[-1] / later.iloc[0]) ** (1 / years) - 1)


def test_memmel_z_on_slices_matches_direct_test():
    market, _ = random_market(n=700, tickers=tuple(UNIVERSE + ["SHY"]))
    dtb3 = dtb3_for(market.dates)
    out = run_jobs(small_jobs(), market)
    a, b = out[("mom", 2)].units_usd, out[("eq",)].units_usd
    assert memmel_z(a, a, dtb3, market.dates) == 0.0
    z = memmel_z(a, b, dtb3, market.dates)
    assert math.isfinite(z)
    assert memmel_z(b, a, dtb3, market.dates) == pytest.approx(-z)  # 對稱


def test_spearman_hand():
    # 名次 a = 1,2,3,4；b = 2,1,4,3 → d² 總和 = 4 → 1 − 6×4 / (4×15) = 0.6
    a = pd.Series([10.0, 20.0, 30.0, 40.0])
    b = pd.Series([2.0, 1.0, 4.0, 3.0])
    assert spearman(a, b) == pytest.approx(0.6)
    assert spearman(a, -a) == pytest.approx(-1.0)


def test_percentile_and_median_member():
    v = pd.Series({"a": 0.1, "b": 0.5, "c": 0.3, "d": 0.2, "e": 0.4})
    assert percentile_rank(v, "b") == 1.0
    assert percentile_rank(v, "a") == 0.0
    assert percentile_rank(v, "c") == 0.5
    assert median_member(v) == "c"
    v4 = pd.Series({"a": 1.0, "b": 2.0, "c": 3.0, "d": 4.0})
    assert median_member(v4) == "b"  # 偶數組取較低的中間那組
    assert np.isclose(percentile_rank(pd.Series({"x": 1.0, "y": 1.0}), "x"), 0.5)  # 同分取平均名次
