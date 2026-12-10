"""回測工具每一種可選組合（策略 × 投入方式 × 成交時點）都要通過的測試（2-8）。

組合清單來自 src/web/strategies.COMBINATIONS：網頁多開放一個選項，這裡自動多測一組。
每組在合成資料上檢查：
  1. 現金恆等式：入金 − 買進 + 賣出 − 手續費 + 稅後股息 = 期末現金；現金與股數不為負；淨值 = 現金 + 持股市值
  2. 只持有策略允許的代號；定期定額每個月入金一次、新入金不會長期閒置
  3. 前視偏誤：把某天之後的價格與股息大幅改掉，那天（含）之前的交易、入金完全不變
"""

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import CONSERVATIVE_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.web.strategies import COMBINATIONS, EXECUTIONS, StrategySpec, build, validate
from tests.test_backtest_engine import random_market

POOL = ["AAA", "BBB", "CCC", "IEF"]  # 合成資料的標的池；IEF 可換成 TLT
TICKERS = ("AAA", "BBB", "CCC", "IEF", "TLT", "SHY")
WEIGHTS = (("AAA", 0.5), ("BBB", 0.3), ("IEF", 0.2))
N_DAYS = 760  # 約 3 年：動能要先有 13 個月資料
CUT = 500


def spec_for(kind: str, variant: str, **extra) -> StrategySpec:
    if kind == "single":
        return StrategySpec("single", weights=(("AAA", 1.0),))
    if kind == "weights":
        return StrategySpec("weights", weights=WEIGHTS, rebalance=variant, band=0.03)
    return StrategySpec("momentum", lookback=6, skip=1, top_n=2, reset=(variant == "reset"), **extra)


def config(mode: str, execution: str, **extra) -> BacktestConfig:
    flows = dict(initial_capital_twd=0.0, monthly_contribution_twd=30_000.0) if mode == "dca" else dict(initial_capital_twd=1_000_000.0)
    return BacktestConfig(execution=execution, **flows, **extra)


def market_and_prices():
    return random_market(n=N_DAYS, seed=3, tickers=TICKERS)


def perturbed(prices, cut):
    out = {t: df.copy() for t, df in prices.items()}
    for df in out.values():
        after = df.index > cut
        df.loc[after, ["open", "close"]] *= np.linspace(0.3, 3.0, after.sum())[:, None]
        df.loc[after, "dividends"] *= 5.0
    return out


CASES = [
    pytest.param(kind, variant, mode, execution, absolute, id=f"{kind}-{variant}-{mode}-{execution}{'-abs' if absolute else ''}")
    for kind, variant, mode in COMBINATIONS
    for execution in EXECUTIONS
    for absolute in ((False, True) if kind == "momentum" else (False,))
]


def run(kind, variant, mode, execution, absolute, market, bond="IEF", **cfg):
    spec = spec_for(kind, variant, absolute=absolute, bond=bond) if kind == "momentum" else spec_for(kind, variant)
    strategy = build(spec, mode, pool=POOL, safe="SHY")
    return spec, run_backtest(strategy, market, config(mode, execution, **cfg))


@pytest.mark.parametrize("kind, variant, mode, execution, absolute", CASES)
def test_invariants(kind, variant, mode, execution, absolute):
    market, _ = market_and_prices()
    spec, r = run(kind, variant, mode, execution, absolute, market)
    t, d = r.trades, r.daily
    buys = t["side"] == "buy"
    cash = (r.deposits["amount_usd"].sum() - t.loc[buys, "value_usd"].sum() + t.loc[~buys, "value_usd"].sum()
            - t["commission_usd"].sum() + r.dividends["net_usd"].sum())
    assert cash == pytest.approx(d["cash_usd"].iloc[-1], abs=1e-6)
    assert (d["cash_usd"] >= -1e-9).all()
    assert (r.positions >= -1e-12).all().all()
    assert np.allclose(d["nav_usd"], d["cash_usd"] + d["holdings_usd"])
    assert len(t) > 0

    held = set(r.positions.columns[(r.positions > 0).any()])
    allowed = {w for w, _ in spec.weights} if kind != "momentum" else set(POOL) | ({"SHY"} if absolute else set())
    assert held <= allowed

    if mode == "dca":
        dep = pd.to_datetime(r.deposits["date"]).dt.to_period("M")
        expected = pd.period_range(dep.iloc[0], d.index[-1].to_period("M"), freq="M")
        assert dep.tolist() == list(expected)  # 第一次入金之後每個月恰好一次（第一次入金的規則見 test_backtest_dca）
        share = (d["cash_usd"] / d["nav_usd"]).iloc[-250:]
        assert share.median() < 0.05  # 新入金在入金當天（或該月第一個交易日）就投入，不會閒置
    if kind == "momentum":  # 動能只在每月第一個交易日調整持股（配息再投入除外）
        first_days = set(d.index.to_series().groupby(d.index.to_period("M")).first())
        assert set(t.loc[t["reason"] != "reinvest", "date"]) <= first_days


@pytest.mark.parametrize("kind, variant, mode, execution, absolute", CASES)
def test_future_data_does_not_change_past(kind, variant, mode, execution, absolute):
    _, prices = market_and_prices()
    fx = pd.Series(30.0, index=prices["AAA"].index) * np.linspace(1.0, 1.1, len(prices["AAA"]))
    cut = prices["AAA"].index[CUT]
    market = MarketData(prices, fx, calendar_ticker="AAA")
    other = MarketData(perturbed(prices, cut), fx, calendar_ticker="AAA")
    _, a = run(kind, variant, mode, execution, absolute, market)
    _, b = run(kind, variant, mode, execution, absolute, other)
    pd.testing.assert_frame_equal(a.trades[a.trades["date"] <= cut], b.trades[b.trades["date"] <= cut])
    pd.testing.assert_frame_equal(a.deposits, b.deposits)
    pd.testing.assert_frame_equal(a.daily.loc[:cut], b.daily.loc[:cut])


@pytest.mark.parametrize("kind, variant, mode", [c for c in COMBINATIONS])
def test_conservative_costs_and_tlt(kind, variant, mode):
    """保守成本（最低手續費 10 美元 → 最低交易金額 1,000 美元）、整數股、TLT 版本也守住恆等式。"""
    market, _ = market_and_prices()
    _, r = run(kind, variant, mode, "next_open", False, market, bond="TLT", fractional=False, **CONSERVATIVE_COSTS)
    t = r.trades
    buys = t["side"] == "buy"
    cash = (r.deposits["amount_usd"].sum() - t.loc[buys, "value_usd"].sum() + t.loc[~buys, "value_usd"].sum()
            - t["commission_usd"].sum() + r.dividends["net_usd"].sum())
    assert cash == pytest.approx(r.daily["cash_usd"].iloc[-1], abs=1e-6)
    assert (r.daily["cash_usd"] >= -1e-9).all()
    assert (t["commission_usd"] <= t["value_usd"] * 0.01 + 1e-9).all()


def test_keep_mode_with_dca_is_not_offered_and_why():
    with pytest.raises(ValueError, match="不重設"):
        validate(StrategySpec("momentum", reset=False), "dca")
    # 不開放的原因：不重設模式選股沒變就不下單，新入金一直閒置
    market, _ = market_and_prices()
    from src.backtest.momentum import MomentumRotation

    r = run_backtest(MomentumRotation(POOL, top_n=2, lookback=6, reset=False), market, config("dca", "next_open"))
    assert (r.daily["cash_usd"] / r.daily["nav_usd"]).iloc[-1] > 0.1  # 可選的組合都要求中位數 < 5%


def test_combination_list_is_explicit():
    assert len(COMBINATIONS) == 15
    assert ("momentum", "keep", "dca") not in COMBINATIONS
