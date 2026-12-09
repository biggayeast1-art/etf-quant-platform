"""2-5 動能輪動：總報酬動能手算、13 個月資格、月底決策、絕對動能過濾、未來資料擾動。

手算用的市場（營業日 2020-01-01 ~ 2021-03-31；決策日 2021-02-26 = 2 月最後一個交易日）：
    12-1 窗口 = 2020-02-28（12 個月前的月底）→ 2021-01-29（上個月底），共 11 個月
    AAA：收盤 100；2020-06-15 除息 2 元、收盤 98（總報酬不變）；2020-12-01 起 107.8；2021-02 漲到 200（當月，不可使用）
         總報酬動能 = (100/100 × 1.1) − 1 = 10%；只用收盤價會算成 107.8/100 − 1 = 7.8%（低估）
    BBB：收盤 100；2020-10-01 起 105 → 5%
    CCC：收盤 100；只有 2021-02 漲到 120（當月）→ 0%
    DDD：2020-03-02 才有資料，動能極高，但 2020-03-02 + 13 個月 = 2021-04-02 > 決策日 → 不可入選
    SHY：收盤 100；2020-07-01 除息 2 元、價格不變 → 總報酬 2%
"""

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData, MarketView
from src.backtest.momentum import MomentumRotation, momentum_score, total_return_index
from tests.test_backtest_engine import random_market

DATES = pd.bdate_range("2020-01-01", "2021-03-31")
DECISION = pd.Timestamp("2021-02-26")


def series(default, changes=()):
    s = pd.Series(float(default), index=DATES)
    for start, value in changes:
        s[s.index >= pd.Timestamp(start)] = value
    return s


def make_frame(close, dividends=None):
    df = pd.DataFrame({"open": close, "close": close, "dividends": 0.0, "stock_splits": 0.0, "adj_close": close})
    for d, amount in (dividends or {}).items():
        df.loc[pd.Timestamp(d), "dividends"] = amount
    return df


def hand_market(shy_dividend=2.0):
    aaa = series(100, [("2020-06-15", 98), ("2020-12-01", 107.8), ("2021-02-01", 200)])
    bbb = series(100, [("2020-10-01", 105)])
    ccc = series(100, [("2021-02-01", 120)])
    ddd = series(100, [("2020-06-01", 300)])
    ddd[ddd.index < pd.Timestamp("2020-03-02")] = np.nan
    shy = series(100)
    prices = {
        "AAA": make_frame(aaa, {"2020-06-15": 2.0}),
        "BBB": make_frame(bbb),
        "CCC": make_frame(ccc),
        "DDD": make_frame(ddd),
        "SHY": make_frame(shy, {"2020-07-01": shy_dividend}),
    }
    fx = pd.Series(30.0, index=pd.date_range(DATES[0], DATES[-1]))
    return MarketData(prices, fx, calendar_ticker="AAA")


def view_at(market, date):
    return MarketView(market, market.dates.get_loc(pd.Timestamp(date)), 0)


UNIVERSE = ["AAA", "BBB", "CCC", "DDD"]


# ---------- 動能計算 ----------

def test_total_return_index_includes_dividends():
    m = hand_market()
    tr = total_return_index(view_at(m, DECISION).history("AAA"))
    assert tr[pd.Timestamp("2020-06-15")] == pytest.approx(1.0)  # (98 + 2) / 100
    assert tr[pd.Timestamp("2021-01-29")] == pytest.approx(1.1)


def test_momentum_12_1_hand():
    m = hand_market()
    v = view_at(m, DECISION)
    score = {t: momentum_score(v.history(t), DECISION) for t in ["AAA", "BBB", "CCC", "DDD", "SHY"]}
    assert score["AAA"] == pytest.approx(0.10)  # 不是只用收盤價的 7.8%
    assert score["BBB"] == pytest.approx(0.05)
    assert score["CCC"] == pytest.approx(0.0)  # 2 月（決策當月）的上漲不可使用
    assert np.isnan(score["DDD"])  # 資料不足 13 個月
    assert score["SHY"] == pytest.approx(0.02)
    # 對照：只用收盤價會低估配息標的
    close = v.history("AAA")["close"]
    assert close[pd.Timestamp("2021-01-29")] / close[pd.Timestamp("2020-02-28")] - 1 == pytest.approx(0.078)


def test_window_is_11_months_month_end_to_month_end():
    # 把 2020-02-28（窗口起點）與 2021-01-29（窗口終點）之外的價格亂改，動能不變
    m = hand_market()
    base = momentum_score(view_at(m, DECISION).history("BBB"), DECISION)
    h = view_at(m, DECISION).history("BBB").copy()
    outside = (h.index < pd.Timestamp("2020-02-28")) | (h.index > pd.Timestamp("2021-01-29"))
    h.loc[outside, "close"] *= 3.0
    assert momentum_score(h, DECISION) == pytest.approx(base)


def test_eligibility_needs_13_months_of_history():
    m = hand_market()
    # 資料從 2020-01-01 開始：2021-01-29（12 個月又 28 天）不可入選，2021-02-26 才可以
    assert np.isnan(momentum_score(view_at(m, "2021-01-29").history("BBB"), pd.Timestamp("2021-01-29")))
    assert not np.isnan(momentum_score(view_at(m, DECISION).history("BBB"), DECISION))


# ---------- 選股與絕對動能過濾 ----------

def test_select_top_n_equal_weight():
    s = MomentumRotation(UNIVERSE, top_n=2).select(view_at(hand_market(), DECISION))
    assert s.picks == ("AAA", "BBB")
    assert s.weights == pytest.approx({"AAA": 0.5, "BBB": 0.5})
    assert "DDD" not in s.scores


def test_absolute_momentum_replaces_weak_picks_with_shy():
    s = MomentumRotation(UNIVERSE, top_n=3, safe="SHY").select(view_at(hand_market(), DECISION))
    # 前 3 名 AAA 10%、BBB 5%、CCC 0%；SHY 2% → CCC 換成 SHY
    assert s.picks == ("AAA", "BBB", "CCC")
    assert s.replaced == ("CCC",)
    assert s.weights == pytest.approx({"AAA": 1 / 3, "BBB": 1 / 3, "SHY": 1 / 3})


def test_all_picks_below_shy():
    s = MomentumRotation(UNIVERSE, top_n=3, safe="SHY").select(view_at(hand_market(shy_dividend=20.0), DECISION))
    assert s.safe_score == pytest.approx(0.20)
    assert s.weights == pytest.approx({"SHY": 1.0})


def test_not_enough_eligible_fills_cash_or_shy():
    m = hand_market()
    plain = MomentumRotation(UNIVERSE, top_n=4).select(view_at(m, DECISION))
    assert plain.weights == pytest.approx({"AAA": 0.25, "BBB": 0.25, "CCC": 0.25})  # DDD 沒資格 → 1/4 留現金
    filtered = MomentumRotation(UNIVERSE, top_n=4, safe="SHY").select(view_at(m, DECISION))
    assert filtered.weights == pytest.approx({"AAA": 0.25, "BBB": 0.25, "SHY": 0.5})  # CCC 換掉＋空位


def test_ties_broken_by_ticker():
    m = hand_market()
    s = MomentumRotation(["CCC", "AAA", "BBB"], top_n=1).select(view_at(m, DECISION))
    assert s.picks == ("AAA",)
    # CCC 與一檔完全相同的標的同分 → 依代號排序
    prices = {t: m.frames[t].assign(stock_splits=0.0, adj_close=m.frames[t]["close"]) for t in ["AAA", "CCC"]}
    prices["BCC"] = prices["CCC"].copy()
    m2 = MarketData(prices, pd.Series(30.0, index=DATES), calendar_ticker="AAA")
    s2 = MomentumRotation(["CCC", "BCC"], top_n=1).select(view_at(m2, DECISION))
    assert s2.picks == ("BCC",)


def test_validation():
    with pytest.raises(ValueError):
        MomentumRotation(["AAA", "SHY"], safe="SHY")
    with pytest.raises(ValueError):
        MomentumRotation(["AAA"], top_n=2)
    with pytest.raises(ValueError):
        MomentumRotation(["AAA", "BBB"], lookback=1, skip=1)
    assert MomentumRotation(UNIVERSE, safe="SHY").name == "動能 12-1 前 3＋絕對動能（SHY）"
    with pytest.raises(ValueError, match="沒有價格資料"):
        MomentumRotation(["AAA", "XXX"], top_n=1).select(view_at(hand_market(), DECISION))


# ---------- 時點 ----------

def test_orders_only_on_month_end_and_fills_next_month():
    m = hand_market()
    strategy = MomentumRotation(UNIVERSE, top_n=2)
    seen = []
    original = strategy.on_day
    strategy.on_day = lambda v, p: seen.append((v.today, original(v, p))) or seen[-1][1]
    r = run_backtest(strategy, m, BacktestConfig(**ZERO_COSTS, start="2021-01-04", initial_capital_twd=30_000))
    order_days = [d for d, o in seen if o is not None]
    assert order_days == [pd.Timestamp("2021-01-29"), DECISION]  # 只有月底（3/31 是最後一天，沒有下一天）
    orders = dict(seen)
    assert orders[pd.Timestamp("2021-01-29")] == {}  # 沒有任何標的滿 13 個月 → 空目標（維持現金）
    assert orders[DECISION] == {"AAA": 0.5, "BBB": 0.5}
    # 2/26 決定 → 3/1 開盤成交
    assert r.trades["date"].unique().tolist() == [pd.Timestamp("2021-03-01")]
    assert sorted(r.trades["ticker"]) == ["AAA", "BBB"]


# ---------- 未來資料擾動 ----------

RANDOM_UNIVERSE = ["AAA", "BBB", "CCC", "DDD"]


def perturbed_copy(prices, cut):
    out = {t: df.copy() for t, df in prices.items()}
    for df in out.values():
        after = df.index > cut
        df.loc[after, ["open", "close"]] *= np.linspace(0.3, 3.0, after.sum())[:, None]
        df.loc[after, "dividends"] *= 5.0
    return out


@pytest.mark.parametrize("cut_index", [330, 450, 600])
def test_future_data_does_not_change_past_selections(cut_index):
    _, prices = random_market(n=700, tickers=tuple(RANDOM_UNIVERSE + ["SHY"]))
    cut = prices["AAA"].index[cut_index]
    fx = pd.Series(30.0, index=prices["AAA"].index)
    a = MarketData(prices, fx, "AAA")
    b = MarketData(perturbed_copy(prices, cut), fx, "AAA")
    strategy = MomentumRotation(RANDOM_UNIVERSE, top_n=2, safe="SHY")
    checked = 0
    for i, d in enumerate(a.dates):
        if d > cut:
            break
        va, vb = MarketView(a, i, 0), MarketView(b, i, 0)
        if not strategy.is_month_end(va):
            continue
        sa, sb = strategy.select(va), strategy.select(vb)
        assert sa.scores == sb.scores  # 動能數值完全相同（不只是名次）
        assert (sa.picks, sa.replaced, sa.weights) == (sb.picks, sb.replaced, sb.weights)
        assert sa.safe_score == sb.safe_score or (np.isnan(sa.safe_score) and np.isnan(sb.safe_score))
        checked += bool(sa.scores)
    assert checked >= 2  # 確實有比較到有選股的月份


@pytest.mark.parametrize("execution", ["next_open", "next_close"])
def test_future_data_does_not_change_past_trades(execution):
    _, prices = random_market(n=700, tickers=tuple(RANDOM_UNIVERSE + ["SHY"]))
    cut = prices["AAA"].index[500]
    fx = pd.Series(30.0, index=prices["AAA"].index)
    config = BacktestConfig(execution=execution)
    a = run_backtest(MomentumRotation(RANDOM_UNIVERSE, top_n=2, safe="SHY"), MarketData(prices, fx, "AAA"), config)
    b = run_backtest(MomentumRotation(RANDOM_UNIVERSE, top_n=2, safe="SHY"), MarketData(perturbed_copy(prices, cut), fx, "AAA"), config)
    assert len(a.trades[a.trades["date"] <= cut]) > 0
    pd.testing.assert_frame_equal(a.trades[a.trades["date"] <= cut], b.trades[b.trades["date"] <= cut])
    pd.testing.assert_frame_equal(a.daily.loc[:cut], b.daily.loc[:cut])


# ---------- 不變量 ----------

@pytest.mark.parametrize("safe", [None, "SHY"])
@pytest.mark.parametrize("fractional", [True, False])
def test_momentum_invariants(safe, fractional):
    market, prices = random_market(n=700, tickers=tuple(RANDOM_UNIVERSE + ["SHY"]))
    strategy = MomentumRotation(RANDOM_UNIVERSE, top_n=2, safe=safe)
    r = run_backtest(strategy, market, BacktestConfig(fractional=fractional, execution="next_close"))
    t = r.trades
    buys = t["side"] == "buy"
    cash = (
        r.deposits["amount_usd"].sum() - t.loc[buys, "value_usd"].sum() + t.loc[~buys, "value_usd"].sum()
        - t["commission_usd"].sum() + r.dividends["net_usd"].sum()
    )
    assert cash == pytest.approx(r.daily["cash_usd"].iloc[-1], abs=1e-6)
    assert (r.daily["cash_usd"] >= -1e-9).all()
    # 每次調整後：持有的就是當月選股結果，未入選的出清；零股時權重各 1/2
    for d in sorted(set(t.loc[t["reason"] == "target", "date"])):  # 配息再投入的日子不是調整日
        i = market.dates.get_loc(d)
        target = strategy.select(MarketView(market, i - 1, 0)).weights
        pos = r.positions.loc[d]
        held = {k for k, v in pos.items() if v > 0}
        assert held == {k for k, w in target.items() if w > 0}
        if fractional:
            values = {k: pos[k] * prices[k].loc[d, "close"] for k in held}
            total = r.daily.loc[d, "nav_usd"]
            for k in held:
                # 權重依成交前淨值計算，扣掉手續費與滑價後略低於 1/2（主流成本約 0.1%）
                assert values[k] / total == pytest.approx(target[k], rel=3e-3)


def test_selection_stats_shares_changes_and_shy_periods():
    from src.backtest.momentum import Selection
    from src.backtest.momentum_report import selection_stats

    def sel(date, weights):
        return Selection(pd.Timestamp(date), {}, tuple(weights), (), np.nan, weights)

    s = [
        sel("2020-01-31", {"SPY": 0.5, "QQQ": 0.5}),
        sel("2020-02-28", {"SPY": 0.5, "SHY": 0.5}),  # 換掉 QQQ → 1 檔
        sel("2020-03-31", {"SHY": 1.0}),  # 換掉 SPY → 0 檔新進（SHY 已持有）
        sel("2020-04-30", {"SPY": 0.5, "GLD": 0.5}),  # 新進 SPY、GLD → 2 檔
    ]
    share, avg_changes, periods = selection_stats(s)
    assert share["SPY"] == 0.75 and share["SHY"] == 0.5 and share["QQQ"] == 0.25
    assert avg_changes == pytest.approx((1 + 0 + 2) / 3)
    # 2 月底、3 月底決策 → 持有月 2020-03～2020-04
    assert periods == ["2020-03～2020-04（2 個月，SHY 最高 100%）"]
