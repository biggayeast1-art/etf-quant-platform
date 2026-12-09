"""2-3 定期定額、TWR、XIRR（帳面與變現後）的單元測試，全部手算。

手算用的小市場（AAA，匯率固定 30，每月入金 30,000 台幣 = 1,000 美元，期初 0）：
    日期   01-30  01-31  02-01  02-02  03-01  03-04
    開盤     10     10     10     12      8      9
    收盤     10     10     11     12      8      9
    入金                  ✓（2 月第一個交易日）    ✓（3 月第一個交易日）
"""

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import DCA_DEFAULTS, ZERO_COSTS, BacktestConfig, CommissionSchedule
from src.backtest.engine import compare, run_backtest
from src.backtest.market import MarketData
from src.backtest.strategy import BuyAndHold, CashBuy, DollarCostAveraging
from src.metrics.cashflow import twr_metrics, unit_values, xirr
from tests.test_backtest_engine import Momentum3, frame, random_market

D = pd.to_datetime(["2024-01-30", "2024-01-31", "2024-02-01", "2024-02-02", "2024-03-01", "2024-03-04"])


def dca_market(fx=None, opens=(10, 10, 10, 12, 8, 9), closes=(10, 10, 11, 12, 8, 9)):
    aaa = frame(list(opens), list(closes), dates=D)
    # 匯率每個日曆天都有（沿用最近交易日的值），模擬 FRED 每個營業日都有報價；
    # 否則 2/2 → 3/1 之間超過 7 天沒有匯率，引擎會正確地拒絕使用過期匯率
    fx = pd.Series(fx or [30.0] * 6, index=D).reindex(pd.date_range(D[0], D[-1])).ffill()
    return MarketData({"AAA": aaa}, fx, calendar_ticker="AAA")


def cfg(**kwargs):
    base = dict(**ZERO_COSTS, initial_capital_twd=0.0, monthly_contribution_twd=30_000.0)
    base.update(kwargs)
    return BacktestConfig(**base)


# ---------- 入金與定期定額 ----------

def test_dca_hand_example():
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg())
    # 入金：2/1、3/1 各 1,000 美元（每月第一個交易日）
    assert r.deposits["date"].tolist() == [D[2], D[4]]
    assert r.deposits["amount_usd"].tolist() == pytest.approx([1000, 1000])
    # 入金當天開盤就買：2/1 以 10 元買 100 股，3/1 以 8 元買 125 股
    dca = r.trades[r.trades["reason"] == "dca"]
    assert dca["date"].tolist() == [D[2], D[4]]
    assert dca["shares"].tolist() == pytest.approx([100, 125])
    # 帳戶淨值：入金前 0；2/1 100×11、2/2 100×12、3/1 225×8、3/4 225×9
    assert r.daily["nav_usd"].tolist() == pytest.approx([0, 0, 1100, 1200, 1800, 2025])
    assert r.total_invested_twd == 60_000


def test_twr_hand_example():
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg())
    # 入金日把當天切成「入金前」與「入金後」兩段，入金那一刻用開盤價估值（P）：
    # 2/1：第一筆入金，昨日淨值 0 → 只有後段：1100 / (0 + 1000) = 1.1（開盤 10 買、收盤 11）
    # 2/2：1200 / 1100
    # 3/1：前段 P = 100 股 × 開盤 8 = 800 → 800 / 1200；後段 1800 / (800 + 1000) = 1
    # 3/4：2025 / 1800
    # 一直滿倉、零成本時，TWR 必須等於 AAA 自己的漲跌：開盤 10 → 收盤 9 = −10%
    expected = 1.1 * (1200 / 1100) * (800 / 1200) * (1800 / 1800) * (2025 / 1800)
    assert expected == pytest.approx(9 / 10)
    units = r.unit_values("USD")
    assert units.index[0] == D[2]  # 從第一筆入金日開始
    assert units.iloc[-1] == pytest.approx(expected)
    m = r.metrics("USD")
    assert m["twr"] == pytest.approx(-0.10)
    # 回撤：單位淨值 1.2（2/2）→ 0.8（3/1）= −33.3%，就是 AAA 收盤 12 → 8 的跌幅；
    # 帳戶淨值同期 1200 → 1800 看起來是漲，回撤被入金掩蓋 → 所以一定要用單位淨值
    assert m["max_drawdown"] == pytest.approx(8 / 12 - 1)
    assert (m["mdd_peak"], m["mdd_trough"]) == (D[3], D[4])


def test_twr_approximation_without_pre_flow_is_diluted():
    # 對照：若把入金當成「一早就進來」（不切段），3/1 的報酬 = 1800 / 2200 − 1 = −18.2%，
    # 被還沒投入的 1,000 現金稀釋，低估了真正的 −33.3%（這是提交前檢查發現並修正的問題）
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg())
    approx = unit_values(r.nav("USD"), r.flows("USD"))  # 不給 pre_flow
    assert approx.iloc[-1] == pytest.approx(1.1 * (1200 / 1100) * (1800 / 2200) * (2025 / 1800))
    assert approx.iloc[-1] != pytest.approx(r.unit_values("USD").iloc[-1])


def test_twr_equals_adj_close_path_when_fully_invested():
    # 獨立驗證：零成本、Yahoo 對帳配息、收盤成交 → 帳戶永遠滿倉，
    # 單位淨值必須完全等於 adj_close 的路徑（與入金時點、金額無關）
    market, prices = random_market()
    config = BacktestConfig(
        **{**ZERO_COSTS, "dividends": "reconcile", "execution": "next_close"},
        initial_capital_twd=0.0, monthly_contribution_twd=30_000.0,
    )
    r = run_backtest(DollarCostAveraging("AAA"), market, config)
    units = r.unit_values("USD")
    adj = prices["AAA"]["adj_close"].reindex(units.index)
    np.testing.assert_allclose(units, adj / adj.iloc[0], rtol=1e-9)


def test_twr_metrics_in_twd_include_fx_spread():
    # 換匯價差 0.2%：新台幣入金 30,000 只換到 30,000 / 30.06 美元 → 新台幣 TWR 第一天就 −0.2%
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg(fx_spread_buy=0.002))
    usd = r.metrics("USD")["twr"]
    twd = r.metrics("TWD")["twr"]
    # 匯率固定時：新台幣報酬 = 美元報酬，只差兩次入金各 1/1.002 的損失（落在不同時點，所以不是簡單相乘）
    assert twd < usd
    no_spread = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg())
    assert usd == pytest.approx(no_spread.metrics("USD")["twr"])  # 美元報酬不受換匯價差影響


def test_contribution_fx_follows_execution_time():
    fx = [30.0, 30.5, 31.0, 31.5, 32.0, 32.5]
    r_open = run_backtest(DollarCostAveraging("AAA"), dca_market(fx=fx), cfg())
    r_close = run_backtest(DollarCostAveraging("AAA"), dca_market(fx=fx), cfg(execution="next_close"))
    # 開盤成交：入金在開盤前，當天中午的匯率還沒出來 → 用前一天的；收盤成交可用當天的
    assert r_open.deposits["usd_twd"].tolist() == [30.5, 31.5]
    assert r_close.deposits["usd_twd"].tolist() == [31.0, 32.0]


def test_dca_uses_dca_commission():
    config = cfg(
        commission=CommissionSchedule(rate=0.01),  # 一般下單 1%
        dca_commission=CommissionSchedule(rate=0.001, max_usd=1.0),  # 定期定額 0.1%、最高 1 美元
    )
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), config)
    dca = r.trades[r.trades["reason"] == "dca"]
    # 1,000 美元：v + 0.1% × v = 1,000 → v = 999.0010，手續費 0.999（未到上限 1）
    assert dca["value_usd"].iloc[0] == pytest.approx(1000 / 1.001)
    assert dca["commission_usd"].iloc[0] == pytest.approx(1000 / 1.001 * 0.001)


def test_dca_commission_cap():
    # 每月 300,000 台幣 = 10,000 美元：0.1% = 10 → 封頂 1 美元，v = 9,999
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg(
        monthly_contribution_twd=300_000, dca_commission=CommissionSchedule(rate=0.001, max_usd=1.0)
    ))
    dca = r.trades[r.trades["reason"] == "dca"]
    assert dca["commission_usd"].tolist() == pytest.approx([1.0, 1.0])
    assert dca["value_usd"].iloc[0] == pytest.approx(9_999)


def test_strategy_returns_none_except_order_days():
    seen = []

    class Spy(DollarCostAveraging):
        def on_day(self, view, portfolio):
            order = super().on_day(view, portfolio)
            seen.append((view.today, view.contribution_tomorrow, order))
            return order

    run_backtest(Spy("AAA"), dca_market(), cfg())
    orders = [(d, o) for d, _, o in seen if o is not None]
    # 只有入金前一天（1/31、3/1 前一交易日 2/2）下單，其他天回傳 None
    assert [d for d, _ in orders] == [D[1], D[3]]
    assert all(isinstance(o, CashBuy) for _, o in orders)
    assert [d for d, tomorrow, _ in seen if tomorrow] == [D[1], D[3]]


def test_initial_capital_plus_monthly():
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg(initial_capital_twd=60_000))
    assert r.deposits["date"].tolist() == [D[0], D[2], D[4]]
    # 第 0 天收盤入金 2,000 美元 → 1/31 開盤買 200 股；2/1 入金 1,000 開盤買 100 股
    assert r.trades["shares"].tolist()[:2] == pytest.approx([200, 100])


def test_conservative_threshold_buys_every_few_months():
    # 保守情境定期定額最低 10 美元 → 門檻 1,000 美元；每月 10,000 台幣 ≈ 333 美元
    # 累積 3 個月 = 1,000，扣 10 美元手續費只能買 990 < 門檻 → 第 4 個月（1,333 − 10）才買
    market, _ = random_market(n=300)  # 約 14 個月
    config = BacktestConfig(
        **{**ZERO_COSTS, "dca_commission": CommissionSchedule(rate=0.0025, min_usd=10), "min_trade_usd": None},
        initial_capital_twd=0.0, monthly_contribution_twd=10_000.0,
    )
    r = run_backtest(DollarCostAveraging("AAA"), market, config)
    dca = r.trades[r.trades["reason"] == "dca"]
    n_deposits = len(r.deposits)
    assert len(dca) == n_deposits // 4
    assert (dca["value_usd"] >= 1000).all()
    assert (dca["commission_usd"] / dca["value_usd"] <= 0.01 + 1e-12).all()


# ---------- TWR／XIRR 的性質 ----------

def test_twr_does_not_depend_on_contribution_size():
    # 零成本、零股：每月投 1 萬或 5 萬，單位淨值完全相同（TWR 只衡量策略本身）
    market, _ = random_market()
    small = run_backtest(DollarCostAveraging("AAA"), market, cfg(monthly_contribution_twd=10_000))
    large = run_backtest(DollarCostAveraging("AAA"), market, cfg(monthly_contribution_twd=50_000))
    pd.testing.assert_series_equal(small.unit_values("TWD"), large.unit_values("TWD"), rtol=1e-9)
    assert small.xirr("TWD") == pytest.approx(large.xirr("TWD"), rel=1e-9)


def test_lump_sum_twr_equals_total_return_and_xirr_equals_annualized():
    market, _ = random_market()
    r = run_backtest(BuyAndHold("AAA"), market, BacktestConfig(initial_capital_twd=3_000_000))
    nav = r.daily["nav_twd"]
    assert r.metrics("TWD")["twr"] == pytest.approx(nav.iloc[-1] / 3_000_000 - 1)
    # 單筆投入：XIRR = 年化報酬（兩者都用 365.25 天）
    assert r.xirr("TWD") == pytest.approx(r.metrics("TWD")["twr_annualized"], rel=1e-9)


def test_xirr_hand_examples():
    t0 = pd.Timestamp("2020-01-01")
    year = pd.Timedelta(days=365.25)
    # 投入 1,000，一年後 1,100 → 10%
    assert xirr([t0, t0 + year], [-1000, 1100]) == pytest.approx(0.10)
    # 期初、一年後各投 1,000，兩年後 2,310：1000 × 1.1² + 1000 × 1.1 = 2,310 → 10%
    assert xirr([t0, t0 + year, t0 + 2 * year], [-1000, -1000, 2310]) == pytest.approx(0.10)
    # 虧損：投入 1,000，一年後剩 800 → −20%
    assert xirr([t0, t0 + year], [-1000, 800]) == pytest.approx(-0.20)
    with pytest.raises(ValueError):
        xirr([t0, t0 + year], [-1000, -100])  # 沒有取回


def test_dca_hand_example_xirr_npv_zero():
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg())
    x = r.xirr("USD")
    years = np.array([(d - D[2]).days for d in (D[2], D[4], D[5])]) / 365.25
    npv = -1000 / (1 + x) ** years[0] - 1000 / (1 + x) ** years[1] + 2025 / (1 + x) ** years[2]
    assert npv == pytest.approx(0, abs=1e-6)
    assert x > 0  # 投入 2,000、期末 2,025


# ---------- 變現後 XIRR ----------

def test_liquidation_value_hand_example():
    config = cfg(slippage_bps=5, fx_spread_sell=0.002, commission=CommissionSchedule(rate=0.001))
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), config)
    shares = r.positions.iloc[-1]["AAA"]
    gross = shares * 9 * (1 - 0.0005)  # 期末收盤 9，賣出滑價 5 bps
    usd = r.daily["cash_usd"].iloc[-1] + gross - gross * 0.001  # 一般下單手續費 0.1%
    assert r.liquidation_value("USD") == pytest.approx(usd)
    assert r.liquidation_value("TWD") == pytest.approx(usd * 30 * (1 - 0.002))  # 換回新台幣扣 0.2%
    assert r.xirr("TWD", liquidate=True) < r.xirr("TWD")


def test_liquidation_with_zero_costs_equals_book():
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(), cfg())
    assert r.liquidation_value("TWD") == pytest.approx(r.daily["nav_twd"].iloc[-1])
    assert r.xirr("TWD", liquidate=True) == pytest.approx(r.xirr("TWD"))


def test_xirr_liquidation_hand():
    # 單筆 1 年：期末帳面 1,100，變現扣 1% → 1,089 → XIRR 8.9%
    t0 = pd.Timestamp("2020-01-01")
    assert xirr([t0, t0 + pd.Timedelta(days=365.25)], [-1000, 1100 * 0.99]) == pytest.approx(0.089)


# ---------- 比較：相同現金流 ----------

def test_compare_uses_identical_cash_flows():
    market, _ = random_market()
    config = BacktestConfig(**DCA_DEFAULTS)
    results = compare([DollarCostAveraging("AAA"), DollarCostAveraging("BBB")], market, config)
    a, b = results.values()
    pd.testing.assert_frame_equal(a.deposits, b.deposits)
    assert a.metrics()["start"] == b.metrics()["start"] == a.deposits["date"].iloc[0]



def test_dca_defaults_preset():
    c = BacktestConfig(**DCA_DEFAULTS)
    assert (c.initial_capital_twd, c.monthly_contribution_twd) == (0.0, 10_000.0)
    assert BacktestConfig().monthly_contribution_twd == 0  # 一般設定仍是單筆投入
    with pytest.raises(ValueError):
        BacktestConfig(initial_capital_twd=0.0)  # 兩者皆 0


# ---------- 有入金時的不變量 ----------

@pytest.mark.parametrize("execution", ["next_open", "next_close"])
@pytest.mark.parametrize("fractional", [True, False])
def test_dca_cash_identity(execution, fractional):
    market, _ = random_market()
    r = run_backtest(
        DollarCostAveraging({"AAA": 0.6, "BBB": 0.4}), market,
        BacktestConfig(initial_capital_twd=100_000, monthly_contribution_twd=10_000, execution=execution, fractional=fractional),
    )
    t = r.trades
    buys = t["side"] == "buy"
    cash = (
        r.deposits["amount_usd"].sum() - t.loc[buys, "value_usd"].sum() + t.loc[~buys, "value_usd"].sum()
        - t["commission_usd"].sum() + r.dividends["net_usd"].sum()
    )
    assert cash == pytest.approx(r.daily["cash_usd"].iloc[-1], abs=1e-6)
    assert (r.daily["cash_usd"] >= 0).all()
    assert (t["side"] == "buy").all()  # 定期定額從不賣出
    assert (t.loc[t["reason"] == "dca", "commission_usd"] <= 1.0 + 1e-12).all()  # 主流定期定額最高 1 美元


def test_future_prices_do_not_change_past_with_contributions():
    _, prices = random_market()
    k = 150
    cut = prices["AAA"].index[k]
    perturbed = {t: df.copy() for t, df in prices.items()}
    for df in perturbed.values():
        df.loc[df.index > cut, ["open", "close"]] *= 1.7
    fx = pd.Series(30.0, index=prices["AAA"].index)
    config = BacktestConfig(initial_capital_twd=100_000, monthly_contribution_twd=10_000)
    a = run_backtest(Momentum3(), MarketData(prices, fx, "AAA"), config)
    b = run_backtest(Momentum3(), MarketData(perturbed, fx, "AAA"), config)
    pd.testing.assert_frame_equal(a.trades[a.trades["date"] <= cut], b.trades[b.trades["date"] <= cut])
    pd.testing.assert_frame_equal(a.deposits, b.deposits)


def test_twr_metrics_function_directly():
    # 淨值 [0, 100, 110, 220]、第 1 天入金 100、第 3 天入金 100 → r = [0%, 10%, 220/210−1]
    idx = pd.date_range("2024-01-01", periods=4)
    nav = pd.Series([0.0, 100.0, 110.0, 220.0], index=idx)
    flows = pd.Series([100.0, 100.0], index=[idx[1], idx[3]])
    units = unit_values(nav, flows)
    assert units.tolist() == pytest.approx([1.0, 1.1, 1.1 * 220 / 210])
    m = twr_metrics(nav, flows)
    assert m["twr"] == pytest.approx(1.1 * 220 / 210 - 1)
    assert m["start"] == idx[1]


def test_dca_report_table():
    from src.backtest.dca_report import dca_table

    market, _ = random_market(n=600)
    table = dca_table(["BBB"], years=2, market=market, benchmark="AAA")
    assert set(table.index.get_level_values("ETF")) == {"AAA", "BBB"}
    main, cons = table.loc[("AAA", "主流")], table.loc[("AAA", "保守")]
    assert main["XIRR 相對基準（百分點）"] == 0
    assert main["總投入"] == cons["總投入"] == 10_000 * main["入金次數"]
    # 主流：每月都買；保守：門檻讓小額入金累積，買進次數較少、閒置現金較多
    assert main["買進次數"] == main["入金次數"]
    assert cons["買進次數"] < cons["入金次數"]
    assert cons["平均閒置現金"] > main["平均閒置現金"]
    assert main["XIRR（變現後）"] < main["XIRR（帳面）"]


def test_start_on_month_first_day_keeps_that_months_contribution():
    # 起始日剛好是月初（2/3 是 2 月第一個交易日）：2 月的入金在第 0 天收盤入帳，不可跳過
    market, _ = random_market()
    first_feb = next(d for d in market.dates if d.month == 2)
    r = run_backtest(DollarCostAveraging("AAA"), market, cfg(start=str(first_feb.date())))
    assert r.deposits["date"].iloc[0] == first_feb
    assert r.deposits["date"].dt.to_period("M").is_unique  # 每個月剛好一筆
    # 第 0 天入帳、隔天開盤買
    assert r.trades["date"].iloc[0] == market.dates[market.dates.get_loc(first_feb) + 1]


def test_cash_buy_weights_apply_to_all_current_cash():
    # CashBuy 的比例是對「當下全部現金」：保留的一半下個月會被再花掉一部分（文件說明的行為）
    class Half:
        name = "half"

        def on_day(self, view, portfolio):
            return CashBuy({"AAA": 0.5}) if view.contribution_tomorrow else None

    r = run_backtest(Half(), dca_market(), cfg())
    # 2/1 現金 1,000 → 買 500；3/1 現金 500 + 1,000 = 1,500 → 買 750
    assert r.trades["value_usd"].tolist() == pytest.approx([500, 750])
