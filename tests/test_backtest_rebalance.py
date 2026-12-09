"""2-4 固定比例再平衡：定期、偏離門檻、入金再平衡，以及換手率。全部手算。"""

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.backtest.strategy import BuyAndHold, CashBuy, Rebalance
from tests.test_backtest_engine import Scheduled, frame, random_market

W = {"AAA": 0.6, "BBB": 0.4}


def two_asset_market(dates, aaa_close, aaa_open=None, bbb_close=None, bbb_open=None):
    """開盤價預設等於收盤價；匯率固定 30，每個日曆天都有（沿用），避免過期匯率檢查。"""
    n = len(dates)
    bbb_close = bbb_close or [10.0] * n
    aaa = frame(aaa_open or list(aaa_close), list(aaa_close), dates=dates)
    bbb = frame(bbb_open or list(bbb_close), list(bbb_close), dates=dates)
    fx = pd.Series(30.0, index=pd.date_range(dates[0], dates[-1]))
    return MarketData({"AAA": aaa, "BBB": bbb}, fx, calendar_ticker="AAA")


def cfg(**kwargs):
    base = {**ZERO_COSTS, "initial_capital_twd": 30_000.0}  # 1,000 美元
    base.update(kwargs)
    return BacktestConfig(**base)


def record_orders(strategy):
    """包一層，記下策略每天回傳的指令。"""
    log = []
    original = strategy.on_day

    def on_day(view, portfolio):
        order = original(view, portfolio)
        log.append((view.today, order))
        return order

    strategy.on_day = on_day
    return log


# ---------- (b) 偏離門檻：手算 ----------
# 1/2 收盤決定建倉 → 1/3 開盤 10 元：AAA 60 股、BBB 40 股（BBB 一直 10 元）
# AAA 收盤 10, 10, 10, 12, 13, 13：
#   1/5 權重 720 / 1120 = 64.29%（偏離 4.29，未超過 5）
#   1/8 權重 780 / 1180 = 66.10%（偏離 6.10 → 收盤觸發）→ 1/9 開盤 13 元再平衡
BAND_DATES = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08", "2024-01-09"])
BAND_AAA = [10, 10, 10, 12, 13, 13]


def test_band_triggers_exactly_when_drift_exceeds():
    strategy = Rebalance(W, band=0.05)
    log = record_orders(strategy)
    r = run_backtest(strategy, two_asset_market(BAND_DATES, BAND_AAA), cfg())
    orders = [(d, o) for d, o in log if o is not None]
    assert [d for d, _ in orders] == [BAND_DATES[0], BAND_DATES[4]]  # 建倉、1/8 觸發；1/5 偏離 4.29 不觸發
    reb = r.trades[r.trades["date"] == BAND_DATES[5]]
    # 1/9 總值 1,180 → AAA 目標 708 = 54.4615 股：賣 72 美元；BBB 目標 472：買 72 美元
    sell = reb[reb["side"] == "sell"].iloc[0]
    buy = reb[reb["side"] == "buy"].iloc[0]
    assert (sell["ticker"], sell["value_usd"]) == ("AAA", pytest.approx(72))
    assert (buy["ticker"], buy["value_usd"]) == ("BBB", pytest.approx(72))
    pos = r.positions.iloc[-1]
    assert pos["AAA"] * 13 / 1180 == pytest.approx(0.6)


def test_band_not_triggered_when_trade_below_min_trade():
    # 需要調整的金額 = 6.10% × 1,180 = 72 美元 < 門檻 100 → 引擎反正不會成交，策略不觸發
    strategy = Rebalance(W, band=0.05)
    log = record_orders(strategy)
    r = run_backtest(strategy, two_asset_market(BAND_DATES, BAND_AAA), cfg(min_trade_usd=100.0))
    assert [d for d, o in log if o is not None] == [BAND_DATES[0]]
    assert (r.trades["side"] == "buy").all()


def test_turnover_hand_example():
    r = run_backtest(Rebalance(W, band=0.05), two_asset_market(BAND_DATES, BAND_AAA), cfg())
    t = r.turnover()
    # 買進 1,000（建倉）+ 72，賣出 72 → min = 72
    # 每日淨值 1000, 1000, 1000, 1120, 1180, 1180 → 平均 1,080；期間 1/2 ~ 1/9 = 7 天
    assert (t["buys_usd"], t["sells_usd"]) == (pytest.approx(1072), pytest.approx(72))
    assert t["avg_nav_usd"] == pytest.approx(1080)
    assert t["turnover"] == pytest.approx(72 / 1080 / (7 / 365.25))


def test_huge_band_equals_buy_and_hold():
    market, _ = random_market()
    a = run_backtest(Rebalance(W, band=0.99), market, BacktestConfig())
    b = run_backtest(BuyAndHold(W), market, BacktestConfig())
    pd.testing.assert_frame_equal(a.daily, b.daily)
    pd.testing.assert_frame_equal(a.trades, b.trades)
    assert a.turnover()["turnover"] == 0


# ---------- (a) 定期 ----------

def test_quarterly_orders_only_before_quarter_start():
    market, _ = random_market()  # 2020-01-01 起約 14 個月
    strategy = Rebalance(W, every="Q")
    log = record_orders(strategy)
    r = run_backtest(strategy, market, cfg())
    dates = market.dates
    order_days = [d for d, o in log if o is not None]
    # 第一天建倉；之後只有「明天是新一季第一個交易日」的那天
    expected = [dates[0]] + [dates[k] for k in range(1, len(dates) - 1) if dates[k].quarter != dates[k + 1].quarter]
    assert order_days == expected
    reb_days = sorted(set(r.trades.loc[r.trades["side"] == "sell", "date"]))
    assert [d.strftime("%m-%d") for d in reb_days] == ["04-01", "07-01", "10-01", "01-01"]


def test_quarterly_dca_full_rebalance_on_contribution_day():
    # 定期定額＋每季再平衡：每季第一個交易日同時是入金日 → 以完整再平衡為準，新現金一併納入目標權重
    market, prices = random_market()
    config = cfg(initial_capital_twd=0.0, monthly_contribution_twd=30_000.0)
    r = run_backtest(Rebalance(W, every="Q"), market, config)
    for d in r.deposits["date"]:
        day = r.trades[r.trades["date"] == d]
        if d.month in (1, 4, 7, 10):
            assert (day["reason"] == "target").all()
            pos = r.positions.loc[d]
            values = {t: pos[t] * prices[t].loc[d, "open"] for t in W}  # 開盤成交後的市值
            total = sum(values.values())
            assert values["AAA"] / total == pytest.approx(0.6)
            assert r.daily.loc[d, "cash_usd"] == pytest.approx(0, abs=1e-6)  # 新現金全部投入
        else:
            assert (day["reason"] == "dca").all()  # 其他月份：照 60/40 買新現金，不賣
            values = day.set_index("ticker")["value_usd"]
            assert values["AAA"] / values.sum() == pytest.approx(0.6)
            assert r.daily.loc[d, "cash_usd"] == pytest.approx(0, abs=1e-6)


# ---------- (c) 入金再平衡：手算 ----------
# 期初 1,000 美元、每月入金 1,000 美元；BBB 一直 10 元
#           1/30  1/31  2/1  2/2  3/1  3/4
# AAA 開盤   10    10    12   50   50   50
# AAA 收盤   10    12    12   50   50   50
CF_DATES = pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02", "2024-03-01", "2024-03-04"])


def cf_market():
    return two_asset_market(CF_DATES, [10, 12, 12, 50, 50, 50], aaa_open=[10, 10, 12, 50, 50, 50])


def test_cash_flow_rebalance_hand_example():
    strategy = Rebalance(W, band=0.05, cash_flow=True)
    log = record_orders(strategy)
    r = run_backtest(strategy, cf_market(), cfg(monthly_contribution_twd=30_000.0))
    orders = dict((d, o) for d, o in log if o is not None)
    # 1/31 收盤：AAA 720、BBB 400、預計入金 1,000 → 總值 2,120，目標 1,272／848，缺口 552／448
    # 新現金剛好補滿 → 偏離 0 → 只用現金補（不賣）
    assert orders[CF_DATES[1]] == CashBuy(W, to_target=True)
    feb = r.trades[r.trades["date"] == CF_DATES[2]].set_index("ticker")
    assert (feb["reason"] == "cashflow").all()
    assert feb.loc["AAA", "shares"] == pytest.approx(552 / 12)  # 46 股
    assert feb.loc["BBB", "shares"] == pytest.approx(44.8)
    # 2/2 收盤 AAA 漲到 50：AAA 106 × 50 = 5,300、BBB 848、預計入金 1,000 → 總值 7,148
    # BBB 目標 2,859.2，缺口 2,011.2 > 現金 → 全給 BBB 後 BBB 1,848 / 7,148 = 25.9%，仍偏離 14 → 完整再平衡
    assert orders[CF_DATES[3]] == W
    mar = r.trades[r.trades["date"] == CF_DATES[4]].set_index("ticker")
    assert mar.loc["AAA", "side"] == "sell"
    assert mar.loc["AAA", "value_usd"] == pytest.approx(5300 - 0.6 * 7148)
    assert mar.loc["BBB", "value_usd"] == pytest.approx(0.4 * 7148 - 848)
    # 兩次入金之間（2/1、3/1 收盤後非入金前一天）不檢查
    assert set(orders) == {CF_DATES[0], CF_DATES[1], CF_DATES[3]}


def test_gap_allocation_engine_hand():
    # 直接測引擎：權重總和 0.8，現金多於缺口
    # 1/30 收盤目標 AAA 50%、BBB 10% → 1/31 買 500／100，現金 400
    # 1/31 收盤 CashBuy({AAA .5, BBB .3}, to_target) → 2/1 開盤（都是 10 元）：
    #   總值 1,000，目標 500／300，缺口 0／200；剩 200 照權重 → AAA +100、BBB +60，留 40 現金
    dates = CF_DATES
    market = two_asset_market(dates, [10] * 6)
    strategy = Scheduled({dates[0]: {"AAA": 0.5, "BBB": 0.1}, dates[1]: CashBuy({"AAA": 0.5, "BBB": 0.3}, to_target=True)})
    r = run_backtest(strategy, market, cfg())
    day = r.trades[r.trades["date"] == dates[2]].set_index("ticker")
    assert day.loc["AAA", "value_usd"] == pytest.approx(100)
    assert day.loc["BBB", "value_usd"] == pytest.approx(260)
    assert r.daily.loc[dates[2], "cash_usd"] == pytest.approx(40)


def test_gap_allocation_cash_less_than_gaps():
    # 持股 700／200、現金 100，目標 60/40 → 總值 1,000，缺口 0／200 > 現金 → 100 全給 BBB
    dates = CF_DATES
    strategy = Scheduled({dates[0]: {"AAA": 0.7, "BBB": 0.2}, dates[1]: CashBuy(W, to_target=True)})
    r = run_backtest(strategy, two_asset_market(dates, [10] * 6), cfg())
    day = r.trades[r.trades["date"] == dates[2]]
    assert day["ticker"].tolist() == ["BBB"]
    assert day["value_usd"].iloc[0] == pytest.approx(100)


def test_cash_flow_uses_regular_commission():
    from src.backtest.config import CommissionSchedule

    config = cfg(
        monthly_contribution_twd=30_000.0,
        commission=CommissionSchedule(rate=0.01),
        dca_commission=CommissionSchedule(rate=0.001),
    )
    r = run_backtest(Rebalance(W, band=0.05, cash_flow=True), cf_market(), config)
    cf = r.trades[r.trades["reason"] == "cashflow"]
    assert (cf["commission_usd"] / cf["value_usd"]).tolist() == pytest.approx([0.01] * len(cf))


# ---------- 其他規則 ----------

def test_drift_ignores_idle_cash():
    # 持股 60/40、帳上另有 500 美元現金（佔總值 50%）：偏離的分母只算持股 → 偏離 0，不觸發
    from src.backtest.market import MarketView
    from src.backtest.portfolio import Portfolio

    market = two_asset_market(BAND_DATES, [10] * 6)
    pf = Portfolio(cash_usd=500, shares={"AAA": 30, "BBB": 20})
    assert Rebalance(W, band=0.05).on_day(MarketView(market, 3, 0), pf) is None
    # 對照：持股本身偏離（AAA 40 股 = 66.7%）才觸發
    pf = Portfolio(cash_usd=500, shares={"AAA": 40, "BBB": 20})
    assert Rebalance(W, band=0.05).on_day(MarketView(market, 3, 0), pf) == W


def test_validation():
    with pytest.raises(ValueError):
        Rebalance({"AAA": 0.6, "BBB": 0.3}, every="Q")  # 總和不是 1
    with pytest.raises(ValueError):
        Rebalance(W, every="W")
    with pytest.raises(ValueError):
        Rebalance(W, every="Q", band=0.05, cash_flow=True)
    with pytest.raises(ValueError):
        Rebalance(W, cash_flow=True)  # 缺 band
    with pytest.raises(ValueError):
        Rebalance(W)  # 沒有觸發方式
    assert Rebalance(W, every="Q").name == "每季再平衡 AAA 60%＋BBB 40%"


def test_market_view_next_date_and_last_close():
    from src.backtest.market import MarketView

    market = two_asset_market(BAND_DATES, BAND_AAA)
    assert MarketView(market, 2, 0).next_date == BAND_DATES[3]
    assert MarketView(market, 5, 0).next_date is None
    assert MarketView(market, 3, 0).last_close("AAA") == 12


# ---------- 不變量 ----------

STRATEGIES = [
    lambda: Rebalance(W, every="M"),
    lambda: Rebalance(W, every="Q"),
    lambda: Rebalance(W, band=0.05),
    lambda: Rebalance(W, every="Y", band=0.03),
    lambda: Rebalance(W, band=0.03, cash_flow=True),
]


@pytest.mark.parametrize("make", STRATEGIES)
@pytest.mark.parametrize("execution", ["next_open", "next_close"])
@pytest.mark.parametrize("fractional", [True, False])
@pytest.mark.parametrize("dca", [False, True])
def test_rebalance_invariants(make, execution, fractional, dca):
    market, _ = random_market(n=500)
    extra = dict(initial_capital_twd=0.0, monthly_contribution_twd=30_000.0) if dca else {}
    r = run_backtest(make(), market, BacktestConfig(execution=execution, fractional=fractional, **extra))
    t = r.trades
    buys = t["side"] == "buy"
    cash = (
        r.deposits["amount_usd"].sum() - t.loc[buys, "value_usd"].sum() + t.loc[~buys, "value_usd"].sum()
        - t["commission_usd"].sum() + r.dividends["net_usd"].sum()
    )
    assert cash == pytest.approx(r.daily["cash_usd"].iloc[-1], abs=1e-6)
    assert (r.daily["cash_usd"] >= -1e-9).all()
    assert (r.positions >= 0).all().all()
    assert np.isfinite(r.metrics()["twr"])


def test_future_prices_do_not_change_past_rebalance():
    _, prices = random_market(n=400)
    k = 200
    cut = prices["AAA"].index[k]
    perturbed = {t: df.copy() for t, df in prices.items()}
    for df in perturbed.values():
        df.loc[df.index > cut, ["open", "close"]] *= 1.7
    fx = pd.Series(30.0, index=prices["AAA"].index)
    config = BacktestConfig(initial_capital_twd=100_000, monthly_contribution_twd=10_000)
    for make in STRATEGIES:
        a = run_backtest(make(), MarketData(prices, fx, "AAA"), config)
        b = run_backtest(make(), MarketData(perturbed, fx, "AAA"), config)
        pd.testing.assert_frame_equal(a.trades[a.trades["date"] <= cut], b.trades[b.trades["date"] <= cut])


def test_band_dca_mode_contribution_days():
    # 門檻再平衡＋定期定額：沒觸發的入金日照 60/40 買新現金；觸發日剛好是入金前一天 → 完整再平衡含新現金
    strategy = Rebalance(W, band=0.05)
    log = record_orders(strategy)
    r = run_backtest(strategy, cf_market(), cfg(monthly_contribution_twd=30_000.0))
    orders = dict((d, o) for d, o in log if o is not None)
    assert orders[CF_DATES[1]] == CashBuy(W)  # 1/31 偏離 4.29 → 一般定期定額
    assert orders[CF_DATES[3]] == W  # 2/2 AAA 漲到 50 → 偏離超過 → 3/1 完整再平衡
    feb = r.trades[r.trades["date"] == CF_DATES[2]].set_index("ticker")
    assert (feb["reason"] == "dca").all() and feb["value_usd"].tolist() == pytest.approx([600, 400])
    pos = r.positions.loc[CF_DATES[4]]
    assert pos["AAA"] * 50 / (pos["AAA"] * 50 + pos["BBB"] * 10) == pytest.approx(0.6)
    assert r.daily.loc[CF_DATES[4], "cash_usd"] == pytest.approx(0, abs=1e-9)


def test_multi_ticker_dca_with_threshold_buys_every_ticker():
    # 保守門檻 1,000 美元、每月約 1,000 美元、60/40：
    # 若各檔獨立判斷門檻，60% 那檔總是先達門檻把現金花掉，40% 那檔永遠買不到 → 改成全有或全無
    from src.backtest.config import CommissionSchedule
    from src.backtest.strategy import DollarCostAveraging

    market, _ = random_market(n=500)
    config = BacktestConfig(
        **{**ZERO_COSTS, "dca_commission": CommissionSchedule(rate=0.0025, min_usd=10), "min_trade_usd": None},
        initial_capital_twd=0.0, monthly_contribution_twd=30_000.0,
    )
    r = run_backtest(DollarCostAveraging(W), market, config)
    dca = r.trades[r.trades["reason"] == "dca"]
    assert set(dca["ticker"]) == {"AAA", "BBB"}
    per_day = dca.groupby("date")["ticker"].nunique()
    assert (per_day == 2).all()  # 每次都兩檔一起買
    assert (dca["value_usd"] >= 1000 - 1e-9).all()
