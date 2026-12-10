"""3-2 引擎擴充：新台幣帳戶、賣出交易稅、每次入金費用、依交易所決定匯率是否當天已知。全部手算。

手算用的小市場（TWX，新台幣計價；匯率在美元帳戶的測試才用到）：
    日期   01-30  01-31  02-01  02-02  03-01  03-04
    開盤     10     10     10     12      8      9
    收盤     10     10     11     12      8      9
"""

from dataclasses import replace

import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS, BacktestConfig, CommissionSchedule
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.backtest.strategy import BuyAndHold, DollarCostAveraging
from tests.test_backtest_dca import D
from tests.test_backtest_engine import frame

TWD_ACCOUNT = dict(ZERO_COSTS, account_currency="TWD")


def market(fx=None, fx_same_day=True, opens=(10, 10, 10, 12, 8, 9), closes=(10, 10, 11, 12, 8, 9)):
    df = frame(list(opens), list(closes), dates=D)
    values = fx or [30.0, 31.0, 32.0, 33.0, 34.0, 35.0]
    # 前一天（1/29）也有匯率，固定 30，讓「只能用前一天以前的匯率」在第 0 天也找得到；
    # 它和第 0 天的匯率分開，改第 0 天的匯率時 1/29 不跟著變
    days = pd.date_range(D[0] - pd.Timedelta(days=1), D[-1])
    fx = pd.Series([30.0] + values, index=D.insert(0, days[0])).reindex(days).ffill()
    return MarketData({"TWX": df}, fx, calendar_ticker="TWX", fx_same_day=fx_same_day)


def cfg(**kwargs):
    return BacktestConfig(**{**TWD_ACCOUNT, "initial_capital_twd": 100_000.0, **kwargs})


# ---------- 新台幣帳戶 ----------

def test_twd_account_buys_without_fx():
    """新台幣帳戶：入金不換匯、匯率不影響任何數字；手續費、最低收費都以新台幣計。"""
    c = cfg(execution="next_close", commission=CommissionSchedule(rate=0.001, min_fee=20.0), min_trade=0.0)
    r = run_backtest(BuyAndHold("TWX"), market(), c)
    assert r.deposits["amount_acct"].tolist() == [100_000.0]  # 1:1 入帳
    assert r.deposits["fx_twd"].tolist() == [1.0]
    buy = r.trades.iloc[0]
    # 1/31 收盤 10 元成交：股數 s 使 s×10 + max(s×10×0.1%, 20) = 100,000 → s = 100,000 / 10.01
    assert buy["shares"] == pytest.approx(100_000 / 10.01)
    assert buy["commission"] == pytest.approx(100_000 / 10.01 * 10 * 0.001)
    assert (r.daily["fx_twd"] == 1.0).all()
    assert r.daily["nav_twd"].tolist() == r.daily["nav"].tolist()
    # 匯率完全不同也不影響結果
    other = run_backtest(BuyAndHold("TWX"), market(fx=[20.0] * 6), c)
    pd.testing.assert_series_equal(r.nav("TWD"), other.nav("TWD"))


def test_twd_account_minimum_fee_in_twd():
    """最低收費 20 元（新台幣）：小額買進時手續費是 20 元，不是 20 美元。"""
    c = cfg(initial_capital_twd=5_000.0, execution="next_close",
            commission=CommissionSchedule(rate=0.001, min_fee=20.0), min_trade=0.0)
    r = run_backtest(BuyAndHold("TWX"), market(), c)
    buy = r.trades.iloc[0]
    assert buy["commission"] == pytest.approx(20.0)  # 5,000 × 0.1% = 5 < 20
    assert buy["shares"] == pytest.approx((5_000 - 20) / 10)


def test_twd_account_rejects_fx_spread_and_usd_view():
    with pytest.raises(ValueError, match="不換匯"):
        BacktestConfig(**{**TWD_ACCOUNT, "fx_spread_buy": 0.002})
    with pytest.raises(ValueError, match="account_currency"):
        BacktestConfig(**{**TWD_ACCOUNT, "account_currency": "JPY"})
    r = run_backtest(BuyAndHold("TWX"), market(), cfg())
    with pytest.raises(ValueError, match="只提供新台幣"):
        r.nav("USD")


# ---------- 賣出交易稅 ----------

class BuyThenSellAll:
    """第 0 天收盤買進全部，第 2 天收盤全部賣出（用來手算交易稅）。"""

    name = "buy then sell"

    def __init__(self) -> None:
        self.day = 0

    def on_day(self, view, portfolio):
        self.day += 1
        if self.day == 1:
            return {"TWX": 1.0}
        if self.day == 3:
            return {"TWX": 0.0}
        return None


def test_sell_tax_hand_example():
    """賣出 0.1% 交易稅（台股證交稅）：依成交金額計，從賣出所得扣，另記在 trades["tax"]。"""
    c = cfg(execution="next_close", sell_tax_rate=0.001, commission=CommissionSchedule(rate=0.001), min_trade=0.0)
    r = run_backtest(BuyThenSellAll(), market(), c)
    buy, sell = r.trades.iloc[0], r.trades.iloc[1]
    shares = 100_000 / 10.01  # 1/31 收盤 10 元，含 0.1% 手續費
    assert buy["tax"] == 0.0  # 買進不課交易稅
    assert sell["shares"] == pytest.approx(shares)
    value = shares * 12  # 2/2 收盤 12 元賣出
    assert sell["tax"] == pytest.approx(value * 0.001)
    assert sell["commission"] == pytest.approx(value * 0.001)
    assert r.daily["cash"].iloc[3] == pytest.approx(value * (1 - 0.001 - 0.001))
    costs = r.cost_summary()
    assert costs["transaction_tax_twd"] == pytest.approx(value * 0.001)


def test_liquidation_value_includes_sell_tax():
    """期末變現：和引擎的賣出用同一套規則（滑價 → 交易稅 → 手續費）。"""
    c = cfg(execution="next_close", sell_tax_rate=0.001, slippage_bps=10.0,
            commission=CommissionSchedule(rate=0.001, min_fee=20.0), min_trade=0.0)
    r = run_backtest(BuyAndHold("TWX"), market(), c)
    shares = r.positions.iloc[-1]["TWX"]
    value = shares * 9 * (1 - 0.001)  # 期末收盤 9 元，賣出滑價 10 bps
    expected = r.daily["cash"].iloc[-1] + value - value * 0.001 - max(value * 0.001, 20.0)
    assert r.liquidation_value("TWD") == pytest.approx(expected)


def test_us_account_cost_summary_has_no_new_rows():
    """美元帳戶沒有交易稅、入金費用時，成本明細維持原本 4 項（回測工具的表格不變）。"""
    c = BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 100_000.0})
    r = run_backtest(BuyAndHold("TWX"), market(), c)
    assert list(r.cost_summary()) == ["commission_twd", "slippage_twd", "fx_spread_twd", "withholding_tax_twd"]


# ---------- 每次入金費用（國際匯款費） ----------

def test_deposit_fee_is_paid_before_conversion():
    """美元帳戶、每次入金 NT$10,000、匯款費 NT$800：先扣費用再換匯；報酬以付出的 10,000 計。"""
    c = BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 0.0, "monthly_contribution_twd": 10_000.0,
                          "deposit_fee_twd": 800.0, "fx_spread_buy": 0.002, "execution": "next_close"})
    r = run_backtest(DollarCostAveraging("TWX"), market(), c)
    dep = r.deposits
    assert dep["date"].tolist() == [D[2], D[4]]  # 2/1、3/1（收盤成交 → 用當天的匯率 32、34）
    assert dep["amount_twd"].tolist() == [10_000.0, 10_000.0]
    assert dep["amount_acct"].tolist() == pytest.approx([9_200 / (32 * 1.002), 9_200 / (34 * 1.002)])
    assert dep["deposit_fee_twd"].tolist() == [800.0, 800.0]
    assert dep["fx_cost_twd"].tolist() == pytest.approx([9_200 - 9_200 / 1.002] * 2)
    costs = r.cost_summary()
    assert costs["deposit_fee_twd"] == 1_600.0
    # 新台幣報酬以「付出的 10,000」為現金流，所以匯款費會降低報酬
    assert r.flows("TWD").tolist() == [10_000.0, 10_000.0]
    no_fee = run_backtest(DollarCostAveraging("TWX"), market(), replace(c, deposit_fee_twd=0.0))
    assert r.xirr("TWD") < no_fee.xirr("TWD")


def test_deposit_must_exceed_fee():
    c = cfg(initial_capital_twd=500.0, deposit_fee_twd=800.0)
    with pytest.raises(ValueError, match="不足以支付入金費用"):
        run_backtest(BuyAndHold("TWX"), market(), c)


# ---------- 匯率是否當天已知（依交易所） ----------

@pytest.mark.parametrize("execution", ["next_open", "next_close"])
def test_non_us_exchange_never_uses_same_day_fx(execution):
    """倫敦、台灣收盤時，紐約中午的匯率還沒公布：入金換匯、成交只能用前一天以前的匯率。
    把 t 日的匯率改掉，t 日（含）以前的入金、成交、帳戶幣別淨值都不可改變；
    新台幣估值是事後量測，t 日用 t 日匯率，所以只檢查 t 日之前。"""
    c = BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 30_000.0, "monthly_contribution_twd": 30_000.0,
                          "execution": execution})
    base = run_backtest(DollarCostAveraging("TWX"), market(fx_same_day=False), c)
    assert base.deposits["fx_twd"].tolist() == [30.0, 31.0, 33.0]  # 1/30 用 1/29（沿用 30）、2/1 用 1/31、3/1 用 2/2…
    for k in range(len(D)):
        fx = [30.0, 31.0, 32.0, 33.0, 34.0, 35.0]
        fx[k] = 99.0
        moved = run_backtest(DollarCostAveraging("TWX"), market(fx=fx, fx_same_day=False), c)
        day = D[k]
        before = base.deposits[base.deposits["date"] <= day]
        after = moved.deposits[moved.deposits["date"] <= day]
        pd.testing.assert_frame_equal(before, after)
        pd.testing.assert_frame_equal(base.trades[base.trades["date"] <= day], moved.trades[moved.trades["date"] <= day])
        pd.testing.assert_series_equal(base.daily["nav"].loc[:day], moved.daily["nav"].loc[:day])
        pd.testing.assert_series_equal(base.daily["nav_twd"].loc[:day].iloc[:-1], moved.daily["nav_twd"].loc[:day].iloc[:-1])


def test_valuation_uses_same_day_fx_on_every_exchange():
    """估值（新台幣淨值）在所有交易所都用當天匯率：同一天的兩條美元途徑用同一個匯率，期末比較才公平。
    入金換匯仍用前一天以前的匯率。"""
    c = BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 30_000.0, "execution": "next_close"})
    london = run_backtest(BuyAndHold("TWX"), market(fx_same_day=False), c)
    new_york = run_backtest(BuyAndHold("TWX"), market(fx_same_day=True), c)
    assert london.daily["fx_twd"].tolist() == new_york.daily["fx_twd"].tolist() == [30.0, 31.0, 32.0, 33.0, 34.0, 35.0]
    assert london.deposits["fx_twd"].tolist() == [30.0]  # 1/30 入金：用 1/29 的匯率（30）
    assert london.trades["fx_twd"].tolist() == [30.0]  # 1/31 收盤成交：用 1/30 的匯率（30，不是當天的 31）


def test_us_exchange_close_uses_same_day_fx():
    """美國收盤（紐約 16:00）時當天中午的匯率已知：原本的規則不變。"""
    c = BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 30_000.0, "execution": "next_close"})
    r = run_backtest(BuyAndHold("TWX"), market(fx_same_day=True), c)
    assert r.deposits["fx_twd"].tolist() == [30.0]
    assert r.daily["fx_twd"].tolist() == [30.0, 31.0, 32.0, 33.0, 34.0, 35.0]


def test_fx_perturbation_test_can_detect_same_day_use():
    """反向確認上面的擾動測試有效：美國收盤（當天匯率已知）時，改 t 日匯率會改變 t 日的入金金額。"""
    c = BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 30_000.0, "monthly_contribution_twd": 30_000.0,
                          "execution": "next_close"})
    base = run_backtest(DollarCostAveraging("TWX"), market(fx_same_day=True), c)
    fx = [30.0, 31.0, 99.0, 33.0, 34.0, 35.0]  # 2/1 是入金日
    moved = run_backtest(DollarCostAveraging("TWX"), market(fx=fx, fx_same_day=True), c)
    assert base.deposits["amount_acct"].iloc[1] != moved.deposits["amount_acct"].iloc[1]


# ---------- 買進交易稅（英國印花稅，只做敏感度） ----------

def test_buy_tax_hand_example():
    """買進 0.5% 稅：股數 s 使 s×10×(1 + 0.5%) + s×10×0.1% = 100,000 → s = 100,000 / 10.06。"""
    c = cfg(execution="next_close", buy_tax_rate=0.005, commission=CommissionSchedule(rate=0.001), min_trade=0.0)
    r = run_backtest(BuyAndHold("TWX"), market(), c)
    buy = r.trades.iloc[0]
    shares = 100_000 / 10.06
    assert buy["shares"] == pytest.approx(shares)
    assert buy["tax"] == pytest.approx(shares * 10 * 0.005)
    assert r.daily["cash"].iloc[1] == pytest.approx(0.0, abs=1e-6)
    assert r.cost_summary()["transaction_tax_twd"] == pytest.approx(shares * 10 * 0.005)
    # 期末變現不再扣買進稅
    assert r.liquidation_value("TWD") == pytest.approx(shares * 9 - max(shares * 9 * 0.001, 0.0))
