"""src/web/backtest.py 與 strategies.py 的輸入檢查、期間、拆解、回撤標記、動能網格對照（2-8）。"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.backtest.strategy import BuyAndHold
from src.research.snapshot import load as load_snapshot
from src.web import backtest as bt
from src.web import charts
from src.web.strategies import StrategySpec, build, validate
from tests.test_backtest_engine import random_market

TICKERS = ["SPY", "IEF", "QQQ"]


def spy_market(n=600, fx=None):
    market, prices = random_market(n=n, seed=5, tickers=("SPY", "IEF", "QQQ"))
    if fx is not None:
        market = MarketData(prices, pd.Series(fx, index=prices["SPY"].index), calendar_ticker="SPY")
    return market, prices


# ---------- 輸入檢查 ----------

@pytest.mark.parametrize("spec, mode, message", [
    (StrategySpec("weights", weights=(("SPY", 0.6), ("IEF", 0.3))), "lump", "100%"),
    (StrategySpec("weights", weights=(("SPY", 0.6), ("XXX", 0.4))), "lump", "清單"),
    (StrategySpec("weights", weights=(("SPY", 0.5), ("SPY", 0.5))), "lump", "重複"),
    (StrategySpec("weights", weights=(("SPY", 1.0), ("IEF", 0.0))), "lump", "大於 0"),
    (StrategySpec("weights", weights=()), "lump", "至少"),
    (StrategySpec("single", weights=(("SPY", 1.0),), rebalance="M"), "lump", "單一"),
    (StrategySpec("weights", weights=(("SPY", 1.0),), rebalance="band", band=0.5), "lump", "門檻"),
    (StrategySpec("momentum", reset=False), "dca", "不重設"),
    (StrategySpec("momentum", bond="BND"), "lump", "債券"),
    (StrategySpec("momentum", lookback=3, skip=3), "lump", "跳過"),
    (StrategySpec("momentum", top_n=9), "lump", "持有檔數"),
])
def test_validate_rejects(spec, mode, message):
    with pytest.raises(ValueError, match=message):
        validate(spec, mode, TICKERS)


def test_validate_accepts_float_rounding():
    validate(StrategySpec("weights", weights=(("SPY", 0.1), ("IEF", 0.2), ("QQQ", 0.7))), "lump", TICKERS)


def test_build_rescales_weights_within_tolerance():
    spec = StrategySpec("weights", weights=(("SPY", 0.6000004), ("IEF", 0.4)), rebalance="M")
    strategy = build(spec, "lump")  # 引擎要求總和誤差 < 1e-9，不可在這裡報錯
    assert sum(strategy.weights.values()) == pytest.approx(1.0, abs=1e-12)


def test_build_maps_to_engine_strategies():
    w = (("SPY", 0.6), ("IEF", 0.4))
    assert build(StrategySpec("weights", weights=w), "lump").name == "買進持有 SPY 60%＋IEF 40%"
    assert build(StrategySpec("weights", weights=w), "dca").name.startswith("定期定額")
    assert build(StrategySpec("weights", weights=w, rebalance="Q"), "lump").name.startswith("每季再平衡")
    m = build(StrategySpec("momentum", bond="TLT", absolute=True), "lump")
    assert "TLT" in m.universe and "IEF" not in m.universe and m.safe == "SHY"


def test_spec_is_hashable_cache_key():
    a = bt.ToolInputs(StrategySpec("single", weights=(("SPY", 1.0),)))
    b = bt.ToolInputs(StrategySpec("single", weights=(("SPY", 1.0),)))
    assert hash(a) == hash(b) and a == b


def test_cost_inputs():
    assert bt.CostInputs("conservative").config_kwargs()["commission"].min_fee == 10.0
    c = bt.CostInputs("custom", commission_rate=0.002, commission_min_usd=5, slippage_bps=10, fx_spread=0.001,
                      withholding_tax=0.15, tax_overrides=(("IEF", 0.0),))
    cfg = BacktestConfig(**c.config_kwargs())
    assert cfg.commission.rate == 0.002 and cfg.dca_commission.min_fee == 5
    assert cfg.fx_spread_buy == cfg.fx_spread_sell == 0.001
    assert cfg.tax_rate("IEF") == 0.0 and cfg.tax_rate("SPY") == 0.15


def test_make_config_flows():
    spec = StrategySpec("single", weights=(("SPY", 1.0),))
    lump = bt.make_config(bt.ToolInputs(spec, "lump", amount_twd=500_000))
    dca = bt.make_config(bt.ToolInputs(spec, "dca", amount_twd=10_000))
    assert (lump.initial_capital_twd, lump.monthly_contribution_twd) == (500_000, 0)
    assert (dca.initial_capital_twd, dca.monthly_contribution_twd) == (0, 10_000)


# ---------- 期間 ----------

def test_earliest_start_and_snap_to_month_end():
    market, prices = spy_market()
    prices["QQQ"].loc[prices["QQQ"].index < "2020-06-01", ["open", "close"]] = np.nan
    market = MarketData(prices, pd.Series(30.0, index=prices["SPY"].index), calendar_ticker="SPY")
    spec = StrategySpec("weights", weights=(("SPY", 0.5), ("QQQ", 0.5)))
    assert bt.earliest_start(market, spec) == pd.Timestamp("2020-06-01")
    with pytest.raises(ValueError, match="最早"):
        bt.resolve_start(market, spec, "2020-03-01")
    assert bt.resolve_start(market, spec, "2020-06-06") == pd.Timestamp("2020-06-08")  # 週末 → 下一個交易日


def test_momentum_start_snaps_to_previous_month_end(monkeypatch):
    market, _ = random_market(n=700, seed=2, tickers=("SPY", "AAA", "BBB"))
    monkeypatch.setattr(bt, "momentum_pool", lambda bond, pool=None: ["AAA", "BBB"])
    monkeypatch.setattr(bt, "strategy_tickers", lambda spec: ["AAA", "BBB"])
    spec = StrategySpec("momentum", top_n=1)
    earliest = bt.earliest_start(market, spec)
    assert earliest == pd.Timestamp("2021-02-26")  # 2020-01 起的資料，依 13 個月規則（test_backtest_momentum）可入選的第一個月底
    resolved = bt.resolve_start(market, spec, "2021-06-15")
    assert resolved == pd.Timestamp("2021-05-31")


# ---------- 結果 ----------

def test_twd_decomposition_spread_only():
    market, _ = spy_market(fx=30.0)
    cfg = BacktestConfig(**{**ZERO_COSTS, "fx_spread_buy": 0.002}, initial_capital_twd=1_000_000)
    r = run_backtest(BuyAndHold("SPY"), market, cfg)
    d = bt.twd_decomposition(r)
    assert d["匯率影響（含換匯價差）"] == pytest.approx(1 / 1.002 - 1)  # 匯率不變，只剩換匯價差
    assert d["期間匯率變動（參考）"] == 0
    assert 1 + d["新台幣報酬"] == pytest.approx((1 + d["美元報酬"]) * (1 + d["匯率影響（含換匯價差）"]))


def test_drawdown_marks_hand():
    idx = pd.date_range("2024-01-01", periods=6)
    marks = bt.drawdown_marks(pd.Series([1, 1.2, 0.9, 1.0, 1.3, 1.1], index=idx))
    assert marks.mdd == pytest.approx(0.9 / 1.2 - 1)
    assert (marks.mdd_peak, marks.mdd_trough) == (idx[1], idx[2])
    assert (marks.recovery_start, marks.recovery_end, marks.recovery_days) == (idx[1], idx[4], 3)
    assert marks.recovered
    under = bt.drawdown_marks(pd.Series([1, 1.2, 0.9, 1.0], index=idx[:4]))
    assert not under.recovered and under.recovery_end == idx[3]


def test_significance_label():
    assert bt.significance(1.99) == "與基準無法區分"
    assert bt.significance(-2.5).startswith("差異達統計門檻")
    assert bt.significance(float("nan")) == "—"


def test_run_tool_same_cash_flows_and_tables():
    market, _ = spy_market(n=900)
    spec = StrategySpec("weights", weights=(("SPY", 0.6), ("IEF", 0.4)), rebalance="M")
    run = bt.run_tool(bt.ToolInputs(spec, "dca", start="2020-03-01", amount_twd=10_000), market, TICKERS)
    assert run.benchmark.strategy_name == "定期定額 SPY 100%"
    pd.testing.assert_frame_equal(run.strategy.deposits, run.benchmark.deposits)
    rf = pd.Series(0.0, index=pd.date_range("2019-01-01", "2024-12-31"))
    table = bt.metrics_table(run, "USD", dtb3=rf)
    assert list(table.index) == ["策略", "基準"]
    assert "XIRR（帳面）" in table.columns
    costs = bt.cost_table(run.strategy)
    assert costs["金額（新台幣）"].iloc[-1] == pytest.approx(costs["金額（新台幣）"].iloc[:-1].sum())
    assert any("少於 5 年" in w for w in bt.warnings_for(run))


def test_run_tool_rejects_end_before_start():
    market, _ = spy_market()
    spec = StrategySpec("single", weights=(("SPY", 1.0),))
    with pytest.raises(ValueError, match="結束日"):
        bt.run_tool(bt.ToolInputs(spec, start="2021-01-01", end="2020-12-31"), market, TICKERS)


# ---------- 動能對照網格（用進 Git 的研究結果） ----------

def test_momentum_check_prefixed_and_others():
    snap = load_snapshot()
    gs, end = pd.Timestamp("2005-12-30"), pd.Timestamp(snap.manifest["data"]["prices_end"])
    prefixed = bt.momentum_check(StrategySpec("momentum"), snap, "mainstream", gs, end, gs)
    assert prefixed.tested and prefixed.warning is None
    assert "12-1 前3 IEF 重設" in prefixed.lines[0] and len(prefixed.lines) == 3
    assert "美元 Sharpe" in prefixed.lines[0] and "DTB3" in prefixed.lines[2] and "不可直接比較" not in prefixed.lines[2]
    twd = bt.momentum_check(StrategySpec("momentum"), snap, "mainstream", gs, end, gs, currency="TWD")
    assert "不可直接比較" in twd.lines[2] and "商業本票" in twd.lines[2]
    other = bt.momentum_check(StrategySpec("momentum", top_n=2, reset=False), snap, "custom", pd.Timestamp("2016-01-29"), end, gs)
    assert other.tested and "過度配適" in other.warning
    assert any("自訂成本" in x for x in other.lines) and any("期間" in x for x in other.lines)
    untested = bt.momentum_check(StrategySpec("momentum", lookback=10), snap, "mainstream", gs, end, gs)
    assert not untested.tested and "沒有預先檢驗" in untested.lines[0]
    assert not bt.momentum_check(StrategySpec("momentum", absolute=True), snap, "mainstream", gs, end, gs).tested


@pytest.mark.skipif(not Path("data/prices/SPY.csv").exists(), reason="需要本地價格資料")
def test_tool_reproduces_grid_sharpe_on_real_data():
    """同樣參數、期間、成本，網頁工具和 2-7 網格的結果必須一致（同一個引擎）。"""
    from src.backtest.market import load_market
    from src.backtest.robustness_report import full_start
    from src.screener.universe import load_etf_list

    snap = load_snapshot()
    tickers = list(load_etf_list().index)
    market = load_market(tickers)
    if str(market.dates[-1].date()) != snap.manifest["data"]["prices_end"]:
        pytest.skip("本地資料已更新，和研究結果版本的期間不同")
    gs = full_start(market)
    run = bt.run_tool(bt.ToolInputs(StrategySpec("momentum"), "lump", start=str(gs.date())), market, tickers)
    grid = snap.table("robustness_grid.csv", index_col=0)
    expected = grid[grid["成本"] == "mainstream"].loc["12-1 前3 IEF 重設", "Sharpe"]
    assert run.strategy.risk_metrics("USD")["sharpe"] == pytest.approx(expected, abs=1e-9)


def test_metrics_title_names_currency_and_risk_free_rate():
    assert "新台幣" in bt.metrics_title("TWD") and "商業本票 31～90 天" in bt.metrics_title("TWD")
    assert "美元" in bt.metrics_title("USD") and "DTB3" in bt.metrics_title("USD")


def test_benchmark_line_has_contrasting_color():
    colors = bt.chart_colors("動能 12-1 前 3", "基準：買進持有 SPY 100%")
    assert colors["基準：買進持有 SPY 100%"] == bt.BENCHMARK_COLOR != bt.STRATEGY_COLOR == colors["動能 12-1 前 3"]
    idx = pd.date_range("2020-01-31", periods=3, freq="ME")
    wide = pd.DataFrame({"動能 12-1 前 3": [0, -0.1, 0.0], "基準：買進持有 SPY 100%": [0, -0.2, -0.05]}, index=idx)
    marks = bt.drawdown_marks((1 + wide.iloc[:, 0]))
    spec = charts.drawdown_chart(wide, marks, "t", colors=colors).to_dict()
    line = next(layer for layer in spec["layer"] if layer["mark"]["type"] == "line")
    assert line["encoding"]["color"]["scale"]["range"] == [bt.STRATEGY_COLOR, bt.BENCHMARK_COLOR]


def test_hindsight_note_skips_spy():
    """自選標的或權重時提醒後見之明偏誤；選的就是 SPY 時不提醒；動能策略不提醒。"""
    from src.web.backtest import shows_hindsight_note
    from src.web.strategies import StrategySpec
    assert not shows_hindsight_note(StrategySpec("single", (("SPY", 1.0),)))
    assert shows_hindsight_note(StrategySpec("single", (("QQQ", 1.0),)))
    assert shows_hindsight_note(StrategySpec("weights", (("SPY", 0.6), ("IEF", 0.4))))
    assert not shows_hindsight_note(StrategySpec("momentum"))
