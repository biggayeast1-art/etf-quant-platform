"""回測引擎（src/backtest）的單元測試：手算小例子、配息歸屬、對帳、不變量、一致性、未來擾動。

全部用自己造的小資料，不依賴 data/（別人 clone 下來沒有 data/ 也能跑）。
"""

import itertools

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.backtest.strategy import BuyAndHold

DATES = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08"])
#                       d0（入金）    d1            d2            d3（AAA 除息） d4


def frame(opens, closes, dividends=None, splits=None, dates=DATES):
    n = len(dates)
    return pd.DataFrame(
        {
            "open": opens,
            "close": closes,
            "adj_close": closes,  # 引擎不使用
            "dividends": dividends or [0.0] * n,
            "stock_splits": splits or [0.0] * n,
        },
        index=dates,
    )


def small_market(fx_values=None, aaa_kwargs=None, bbb_kwargs=None):
    aaa = dict(opens=[10, 10, 11, 11.5, 12], closes=[10, 10.5, 11, 12, 12.5], dividends=[0, 0, 0, 0.5, 0])
    bbb = dict(opens=[20, 20, 20, 21, 22], closes=[20, 20, 20.5, 21.5, 22])
    aaa.update(aaa_kwargs or {})
    bbb.update(bbb_kwargs or {})
    fx = pd.Series(fx_values or [30.0] * 5, index=DATES)
    return MarketData({"AAA": frame(**aaa), "BBB": frame(**bbb)}, fx, calendar_ticker="AAA")


class Scheduled:
    """測試用策略：在指定日期收盤發出指定目標。"""

    name = "scheduled"

    def __init__(self, schedule):
        self.schedule = {pd.Timestamp(k): v for k, v in schedule.items()}

    def on_day(self, view, portfolio):
        return self.schedule.get(view.today)


def cfg(**kwargs):
    # 2-1 的測試全部在「成本 0、稅 0、門檻 0」下進行；成本的測試在 test_backtest_costs.py
    base = dict(initial_capital_twd=300_000, **ZERO_COSTS)  # 300,000 / 30 = 10,000 美元
    base.update(kwargs)
    return BacktestConfig(**base)


# ---------- 手算小例子 ----------

SWITCH = {"2024-01-02": {"AAA": 1.0}, "2024-01-05": {"AAA": 0.5, "BBB": 0.5}}


def test_hand_example_next_open():
    r = run_backtest(Scheduled(SWITCH), small_market(), cfg(dividends="cash"))
    nav = r.daily["nav_usd"]
    # d0：入金 300,000 / 30 = 10,000 美元，還沒成交
    assert nav.iloc[0] == pytest.approx(10_000)
    # d1 開盤 10 元買 1,000 股；收盤 10.5 → 10,500
    assert r.positions.loc[DATES[1], "AAA"] == pytest.approx(1000)
    assert nav.iloc[1] == pytest.approx(10_500)
    # d3 除息 0.5：1,000 × 0.5 = 500 進現金；收盤 1,000 × 12 + 500 = 12,500
    assert r.dividends["gross_usd"].tolist() == pytest.approx([500])
    assert nav.iloc[3] == pytest.approx(12_500)
    # d4 開盤（AAA 12、BBB 22）調成各半：成交前淨值 12,000 + 500 = 12,500，各 6,250
    aaa_shares = 6250 / 12
    bbb_shares = 6250 / 22
    assert r.positions.loc[DATES[4], "AAA"] == pytest.approx(aaa_shares)
    assert r.positions.loc[DATES[4], "BBB"] == pytest.approx(bbb_shares)
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(0, abs=1e-9)
    assert nav.iloc[4] == pytest.approx(aaa_shares * 12.5 + bbb_shares * 22)
    # 交易紀錄：d1 買 AAA、d4 先賣 AAA 再買 BBB
    assert r.trades[["ticker", "side"]].values.tolist() == [["AAA", "buy"], ["AAA", "sell"], ["BBB", "buy"]]
    assert r.trades["shares"].iloc[1] == pytest.approx(1000 - aaa_shares)


def test_hand_example_next_close():
    r = run_backtest(Scheduled(SWITCH), small_market(), cfg(dividends="cash", execution="next_close"))
    nav = r.daily["nav_usd"]
    shares = 10_000 / 10.5  # d1 收盤 10.5 買進
    assert nav.iloc[1] == pytest.approx(10_000)  # 收盤買、收盤估值 → 當天沒有損益
    div = shares * 0.5
    assert nav.iloc[3] == pytest.approx(shares * 12 + div)
    # d4 收盤調整（AAA 12.5、BBB 22），收盤估值不變
    nav_before = shares * 12.5 + div
    assert nav.iloc[4] == pytest.approx(nav_before)
    assert r.positions.loc[DATES[4], "AAA"] == pytest.approx(nav_before / 2 / 12.5)
    assert r.positions.loc[DATES[4], "BBB"] == pytest.approx(nav_before / 2 / 22)


def test_twd_nav_uses_same_day_fx():
    fx = [30.0, 31.0, 32.0, 31.5, 30.5]
    r = run_backtest(BuyAndHold("AAA"), small_market(fx_values=fx), cfg())
    assert r.daily["nav_usd"].iloc[0] == pytest.approx(300_000 / 30)
    assert (r.daily["nav_twd"] / r.daily["nav_usd"]).tolist() == pytest.approx(fx)


def test_execution_fx_rule():
    # 開盤成交只能用前一天的匯率（當天紐約中午的匯率還沒出來）；收盤成交可用當天的
    fx = [30.0, 31.0, 32.0, 31.5, 30.5]
    r_open = run_backtest(BuyAndHold("AAA"), small_market(fx_values=fx), cfg())
    r_close = run_backtest(BuyAndHold("AAA"), small_market(fx_values=fx), cfg(execution="next_close"))
    assert r_open.trades["usd_twd"].iloc[0] == 30.0  # d1 開盤成交，用 d0 的匯率
    assert r_close.trades["usd_twd"].iloc[0] == 31.0  # d1 收盤成交，用 d1 的匯率


# ---------- 配息 ----------

def test_dividend_reinvested_next_day():
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(dividends="reinvest"))
    # d3 配 500 進現金，d4 開盤 12 元買回 500 / 12 股
    assert r.daily["cash_usd"].iloc[3] == pytest.approx(500)
    assert r.positions.loc[DATES[4], "AAA"] == pytest.approx(1000 + 500 / 12)
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(0, abs=1e-9)
    assert r.trades["reason"].tolist() == ["target", "reinvest"]


def test_bought_on_ex_date_gets_no_dividend():
    # d2 收盤決定 → d3（除息日）開盤才買進：t−1 收盤時沒有持股，領不到
    r = run_backtest(Scheduled({"2024-01-04": {"AAA": 1.0}}), small_market(), cfg())
    assert r.positions.loc[DATES[3], "AAA"] > 0
    assert r.dividends.empty


def test_sold_on_ex_date_still_gets_dividend():
    # d1 買進，d2 收盤決定出清 → d3（除息日）開盤賣出：t−1 收盤仍持有 1,000 股，照領
    r = run_backtest(Scheduled({"2024-01-02": {"AAA": 1.0}, "2024-01-04": {}}), small_market(), cfg())
    assert r.positions.loc[DATES[3]].sum() == 0
    assert r.dividends["gross_usd"].tolist() == pytest.approx([500])
    # 出清後不再買回：配息留在現金
    assert (r.trades["reason"] == "reinvest").sum() == 0
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(1000 * 11.5 + 500)


def test_min_trade_usd_accumulates_small_dividends():
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(min_trade_usd=1000))
    # 500 < 1,000 門檻，不再投入，現金留著
    assert (r.trades["reason"] == "reinvest").sum() == 0
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(500)


def test_strategy_target_overrides_reinvest():
    r = run_backtest(Scheduled(SWITCH), small_market(), cfg(dividends="reinvest"))
    assert (r.trades["reason"] == "reinvest").sum() == 0
    # 目標權重的分母含配息現金：AAA 與 BBB 各 12,500 / 2
    assert r.positions.loc[DATES[4], "BBB"] == pytest.approx(6250 / 22)


def test_stock_splits_column_is_ignored():
    # yfinance 的價格與配息已做過分割調整，引擎不可再處理 stock_splits
    base = run_backtest(BuyAndHold("AAA"), small_market(), cfg())
    split = run_backtest(BuyAndHold("AAA"), small_market(aaa_kwargs={"splits": [0, 0, 2.0, 0, 0]}), cfg())
    pd.testing.assert_frame_equal(base.positions, split.positions)
    pd.testing.assert_frame_equal(base.daily, split.daily)


# ---------- 下單規則 ----------

def test_integer_shares_leave_cash():
    r = run_backtest(BuyAndHold("AAA"), small_market(aaa_kwargs={"opens": [10, 10.3, 11, 11.5, 12]}), cfg(fractional=False))
    # 10,000 / 10.3 = 970.87 → 買 970 股，剩 10,000 − 970 × 10.3 = 9 美元
    assert r.positions.loc[DATES[1], "AAA"] == 970
    assert r.daily["cash_usd"].iloc[1] == pytest.approx(9)
    assert (r.positions.to_numpy() % 1 == 0).all()


def test_missing_price_carries_order_and_scales_buys():
    # 持有 AAA；d3 收盤決定 AAA 0.5／BBB 0.5，但 d4 AAA 沒有開盤價 → AAA 不能賣
    # BBB 想買 0.5 × 淨值，但現金只有配息的 500 → 買單縮小到 500；AAA 的單保留
    market = small_market(aaa_kwargs={"opens": [10, 10, 11, 11.5, np.nan]})
    r = run_backtest(Scheduled(SWITCH), market, cfg(dividends="cash"))
    assert r.positions.loc[DATES[4], "AAA"] == pytest.approx(1000)
    assert r.positions.loc[DATES[4], "BBB"] == pytest.approx(500 / 22)
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(0, abs=1e-9)


def test_missing_close_uses_last_close_then_errors():
    # 交易日曆是 AAA，所以讓 BBB 中途缺價（d2 沒有收盤價）
    market = small_market(bbb_kwargs={"closes": [20, 20, np.nan, 21.5, 22]})
    r = run_backtest(BuyAndHold("BBB"), market, cfg(max_missing_days=1))
    assert r.daily["nav_usd"].iloc[2] == pytest.approx(500 * 20)  # d1 開盤 20 元買 500 股；d2 缺價，用 d1 收盤估值
    with pytest.raises(ValueError, match="連續缺價"):
        run_backtest(BuyAndHold("BBB"), market, cfg(max_missing_days=0))


def test_invalid_config_rejected():
    with pytest.raises(ValueError):
        BacktestConfig(execution="tomorrow")


# ---------- 對帳：Yahoo 還原價公式 ----------

def yahoo_adj_close(close: pd.Series, dividends: pd.Series) -> pd.Series:
    """照 Yahoo 的做法：除息日 t 之前的價格全部乘上 (1 − D / P_{t−1})。"""
    factor = pd.Series(1.0, index=close.index)
    for pos in np.flatnonzero(dividends.to_numpy() > 0):
        factor.iloc[:pos] *= 1 - dividends.iloc[pos] / close.iloc[pos - 1]
    return close * factor


def random_market(n=300, seed=0, tickers=("AAA", "BBB")):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n)
    prices = {}
    for k, t in enumerate(tickers):
        close = 50 * (1 + k) * np.exp(np.cumsum(rng.normal(0.0004, 0.012, n)))
        opens = close * np.exp(rng.normal(0, 0.004, n))
        divs = np.zeros(n)
        divs[np.arange(40 + 7 * k, n, 63)] = close[np.arange(40 + 7 * k, n, 63)] * 0.004  # 每季配 0.4%
        prices[t] = pd.DataFrame(
            {"open": opens, "close": close, "dividends": divs, "stock_splits": 0.0}, index=dates
        )
        prices[t]["adj_close"] = yahoo_adj_close(prices[t]["close"], prices[t]["dividends"])
    fx = pd.Series(30 * np.exp(np.cumsum(rng.normal(0, 0.003, n))), index=dates)
    return MarketData(prices, fx, calendar_ticker=tickers[0]), prices


def relative_path(s: pd.Series) -> pd.Series:
    return s / s.iloc[0]


@pytest.mark.parametrize("execution", ["next_open", "next_close"])
def test_reconcile_mode_matches_adj_close(execution):
    market, prices = random_market()
    r = run_backtest(BuyAndHold("AAA"), market, cfg(dividends="reconcile", execution=execution))
    nav = r.daily["nav_usd"].iloc[1:]  # 第 1 天收盤起持有
    adj = prices["AAA"]["adj_close"].loc[nav.index]
    assert len(r.dividends) >= 4
    np.testing.assert_allclose(relative_path(nav), relative_path(adj), rtol=1e-9)


def test_default_mode_differs_from_adj_close_but_slightly():
    market, prices = random_market()
    r = run_backtest(BuyAndHold("AAA"), market, cfg())
    nav = r.daily["nav_usd"].iloc[1:]
    adj = prices["AAA"]["adj_close"].loc[nav.index]
    gap = abs(relative_path(nav).iloc[-1] - relative_path(adj).iloc[-1])
    assert 0 < gap < 0.01  # 次日開盤才再投入 → 有差，但很小


# ---------- 不變量、一致性、未來擾動 ----------

class Momentum3:
    """測試用：每 5 天把資金放到近 3 天漲最多的那檔（只用 history，看得到的資料）。"""

    name = "momentum3"

    def on_day(self, view, portfolio):
        if view.history("AAA").shape[0] % 5:
            return None
        scores = {}
        for t in view.tickers:
            c = view.history(t)["close"].dropna()
            if len(c) > 3:
                scores[t] = c.iloc[-1] / c.iloc[-4]
        if not scores:
            return {"AAA": 0.6}
        best = max(sorted(scores), key=scores.get)
        return {best: 0.9}


@pytest.mark.parametrize(
    "execution, dividends, fractional",
    list(itertools.product(["next_open", "next_close"], ["reinvest", "cash"], [True, False])),
)
def test_invariants(execution, dividends, fractional):
    market, _ = random_market()
    r = run_backtest(Momentum3(), market, cfg(execution=execution, dividends=dividends, fractional=fractional))
    assert len(r.trades) > 20
    assert (r.daily["cash_usd"] >= 0).all()
    assert (r.positions.to_numpy() >= 0).all()
    # 淨值 = 現金 + 持股市值（用收盤價重新算一次）
    closes = pd.DataFrame({t: market.frames[t]["close"] for t in r.positions.columns}).loc[r.positions.index]
    holdings = (r.positions * closes).sum(axis=1)
    np.testing.assert_allclose(r.daily["holdings_usd"], holdings, rtol=1e-12)
    np.testing.assert_allclose(r.daily["nav_usd"], r.daily["cash_usd"] + holdings, rtol=1e-12)
    # 股數的變化完全由交易紀錄解釋
    signed = r.trades.assign(s=np.where(r.trades["side"] == "buy", 1, -1) * r.trades["shares"])
    traded = signed.pivot_table(index="date", columns="ticker", values="s", aggfunc="sum")
    replay = traded.reindex(r.positions.index).fillna(0).cumsum()
    np.testing.assert_allclose(replay[r.positions.columns], r.positions, atol=1e-9)


def test_rerun_gives_identical_result():
    market, _ = random_market()
    strategy = Momentum3()
    a = run_backtest(strategy, market, cfg())
    b = run_backtest(strategy, market, cfg())
    pd.testing.assert_frame_equal(a.daily, b.daily)
    pd.testing.assert_frame_equal(a.trades, b.trades)
    pd.testing.assert_frame_equal(a.positions, b.positions)
    pd.testing.assert_frame_equal(a.dividends, b.dividends)


def test_future_prices_do_not_change_past_decisions():
    _, prices = random_market()
    k = 150
    cut = prices["AAA"].index[k]
    perturbed = {}
    for t, df in prices.items():
        df = df.copy()
        df.loc[df.index > cut, ["open", "close"]] *= np.linspace(0.5, 2.0, (df.index > cut).sum())[:, None]
        perturbed[t] = df
    fx = pd.Series(30.0, index=prices["AAA"].index)
    a = run_backtest(Momentum3(), MarketData(prices, fx, "AAA"), cfg())
    b = run_backtest(Momentum3(), MarketData(perturbed, fx, "AAA"), cfg())
    # 第 k 天以前（含）成交的單完全相同；第 k 天收盤的決定在 k+1 成交，數量會隨新價格變，所以只比到 k
    pd.testing.assert_frame_equal(a.trades[a.trades["date"] <= cut], b.trades[b.trades["date"] <= cut])
    # 第 k 天收盤做出的「決定」（買哪一檔）也相同
    next_day = prices["AAA"].index[k + 1]
    assert a.trades[a.trades["date"] == next_day]["ticker"].tolist() == b.trades[b.trades["date"] == next_day]["ticker"].tolist()
    assert not a.daily["nav_usd"].equals(b.daily["nav_usd"])  # 擾動確實有生效


def test_reconcile_report_on_synthetic_data():
    from src.backtest.reconcile import reconcile

    market, prices = random_market()
    table = reconcile("AAA", years=1, market=market, adj_close=prices["AAA"]["adj_close"])
    assert abs(table.loc["reconcile（Yahoo 公式）", "差距（百分點）"]) < 1e-7
    # 配息留現金：有差距（正負看期間漲跌，不一定較差），且配息全部留在現金
    assert abs(table.loc["配息留現金", "差距（百分點）"]) > 0.01
    assert table.loc["配息留現金", "期末現金（美元）"] > 0
    assert table.loc["預設：次日開盤再投入", "期末現金（美元）"] == pytest.approx(0, abs=1e-6)


def test_dividends_before_calendar_start_are_dropped():
    # BBB 比日曆（AAA）早一天有資料且當天配息：不可被堆到日曆第一天
    early = pd.DatetimeIndex([pd.Timestamp("2023-12-29")]).append(DATES)
    bbb = frame([20] * 6, [20] * 6, dividends=[1.0, 0, 0, 0, 0, 0], dates=early)
    aaa = frame([10] * 5, [10] * 5)
    market = MarketData({"AAA": aaa, "BBB": bbb}, pd.Series(30.0, index=early), calendar_ticker="AAA")
    assert market.frames["BBB"]["dividends"].sum() == 0


def test_stuck_order_does_not_block_reinvest():
    # BBB 從頭到尾沒有開盤價 → BBB 的單一直保留；AAA 的配息仍要在次日照常再投入
    market = small_market(bbb_kwargs={"opens": [np.nan] * 5})
    r = run_backtest(Scheduled({"2024-01-02": {"AAA": 0.9, "BBB": 0.1}}), market, cfg())
    assert "BBB" not in r.positions.columns
    reinvest = r.trades[r.trades["reason"] == "reinvest"]
    assert reinvest["date"].tolist() == [DATES[4]]
    assert reinvest["value_usd"].iloc[0] == pytest.approx(900 * 0.5)  # 900 股 × 0.5


def test_results_bit_identical_across_hash_seeds():
    """Python 每個程序的字串雜湊不同，集合的走訪順序也不同；結果不可因此改變（平行計算要逐位元重現）。"""
    import os
    import subprocess
    import sys
    from pathlib import Path

    code = (
        "from src.backtest.config import BacktestConfig\n"
        "from src.backtest.engine import run_backtest\n"
        "from src.backtest.momentum import MomentumRotation\n"
        "from src.backtest.strategy import Rebalance\n"
        "from tests.test_backtest_engine import random_market\n"
        "m, _ = random_market(n=700, seed=4, tickers=('AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'SHY'))\n"
        "out = []\n"
        "for s, extra in [(MomentumRotation(['AAA', 'BBB', 'CCC', 'DDD', 'EEE'], top_n=3, lookback=6, safe='SHY', reset=False), {}),\n"
        "                 (Rebalance({'AAA': 0.4, 'BBB': 0.3, 'CCC': 0.3}, band=0.03, cash_flow=True),\n"
        "                  dict(initial_capital_twd=0.0, monthly_contribution_twd=30000.0))]:\n"
        "    r = run_backtest(s, m, BacktestConfig(**extra))\n"
        "    out.append(r.daily['nav_usd'].to_numpy().tobytes().hex())\n"
        "print('|'.join(out))\n"
    )
    root = Path(__file__).resolve().parents[1]
    results = set()
    for seed in ("1", "2", "3"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True, check=True)
        results.add(done.stdout.strip())
    assert len(results) == 1
