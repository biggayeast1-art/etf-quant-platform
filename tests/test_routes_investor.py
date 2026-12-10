"""每月付款、每 k 個月匯一次（引擎 contribution_interval + src/routes/investor.py）。全部手算。

手算用的小市場（AAA，美元；匯率固定 30；成本只有匯款費；收盤成交）：
    日期   01-31  02-01  02-15  03-01  03-15  04-01  04-15
    收盤     10     10     11     12     12     15     16
    付款           ✓             ✓             ✓        （每月第一個交易日，每次 NT$10,000）
k = 3：第 3 次付款（04-01）把 NT$30,000 一起匯出，扣匯款費 NT$800 → 帳戶收到 29,200 / 30 美元，當天收盤 15 元買進。
"""

import math
import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS, BacktestConfig
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.backtest.strategy import DollarCostAveraging
from src.metrics.cashflow import xirr
from src.routes.investor import investor_view
from tests.test_backtest_dca import dca_market
from tests.test_backtest_engine import frame

D = pd.to_datetime(["2024-01-31", "2024-02-01", "2024-02-15", "2024-03-01", "2024-03-15", "2024-04-01", "2024-04-15"])
PAY = [D[1], D[3], D[5]]


def market(closes=(10, 10, 11, 12, 12, 15, 16)):
    aaa = frame(list(closes), list(closes), dates=D)
    fx = pd.Series(30.0, index=pd.date_range(D[0] - pd.Timedelta(days=3), D[-1]))
    return MarketData({"AAA": aaa}, fx, calendar_ticker="AAA")


def cfg(**kwargs):
    base = dict(ZERO_COSTS, initial_capital_twd=0.0, monthly_contribution_twd=10_000.0, execution="next_close",
                deposit_fee_twd=800.0, contribution_interval=3)
    return BacktestConfig(**{**base, **kwargs})


def run(c, m=None):
    return run_backtest(DollarCostAveraging("AAA"), m or market(), c)


# ---------- 引擎：付款與匯款 ----------

def test_engine_transfers_every_k_payments():
    r = run(cfg())
    assert r.payments["date"].tolist() == PAY
    assert r.payments["amount_twd"].tolist() == [10_000.0] * 3
    assert r.payments["transferred"].tolist() == [False, False, True]
    assert r.deposits["date"].tolist() == [D[5]]
    assert r.deposits["amount_twd"].tolist() == [30_000.0]  # 累積 3 筆一起匯
    assert r.deposits["deposit_fee_twd"].tolist() == [800.0]  # 一次匯款只扣一次
    assert r.deposits["amount_acct"].tolist() == pytest.approx([29_200 / 30])
    buy = r.trades.iloc[0]
    assert buy["date"] == D[5] and buy["shares"] == pytest.approx(29_200 / 30 / 15)


def test_engine_interval_one_matches_monthly_and_rejects_bad_values():
    r = run(cfg(contribution_interval=1, deposit_fee_twd=0.0))
    assert r.deposits["date"].tolist() == PAY and r.payments["transferred"].all()
    with pytest.raises(ValueError, match="contribution_interval"):
        cfg(contribution_interval=0)


def test_payment_on_start_day_counts_as_first():
    """起始日剛好是月初：第 0 天的付款是第 1 次，k = 2 時第 2 次付款（下個月初）才匯。"""
    c = cfg(start="2024-02-01", contribution_interval=2, deposit_fee_twd=0.0)
    r = run(c)
    assert r.payments["date"].tolist() == PAY
    assert r.payments["transferred"].tolist() == [False, True, False]
    assert r.deposits["date"].tolist() == [D[3]] and r.deposits["amount_twd"].tolist() == [20_000.0]


# ---------- 投資人層 ----------

def test_investor_hand_example():
    r = run(cfg())
    v = investor_view(r)
    # 待匯現金（收盤後）：0, 1萬, 1萬, 2萬, 2萬, 0（匯出）, 0
    assert v.pending.tolist() == [0, 10_000, 10_000, 20_000, 20_000, 0, 0]
    shares = 29_200 / 30 / 15
    wealth = [0, 10_000, 10_000, 20_000, 20_000, 29_200, shares * 16 * 30]
    assert v.wealth.tolist() == pytest.approx(wealth)
    assert v.flows.index.tolist() == PAY and v.flows.tolist() == [10_000.0] * 3
    # XIRR：每月實際付款的日期與金額（不是匯款日）
    expected = xirr(PAY + [D[6]], [-10_000, -10_000, -10_000, shares * 16 * 30])
    assert v.xirr() == pytest.approx(expected)
    # TWR：待匯期間報酬 0；匯款日付款前的財富 = 帳戶 0 + 待匯 2 萬，之後 3 萬變 29,200（匯款費）；最後一段 16/15
    assert v.metrics()["twr"] == pytest.approx(29_200 / 30_000 * 16 / 15 - 1)


def test_idle_cash_costs_return_when_prices_rise_and_not_when_flat():
    """成本 0：價格上漲時，k 越大（閒置越久）報酬越低；價格不動時，k 不影響期末財富。"""
    zero = dict(deposit_fee_twd=0.0)
    rising = {k: investor_view(run(cfg(contribution_interval=k, **zero))) for k in (1, 3)}
    assert rising[3].xirr() < rising[1].xirr()
    assert rising[3].metrics()["twr"] < rising[1].metrics()["twr"]
    flat = market(closes=(10,) * 7)
    w = {k: investor_view(run(cfg(contribution_interval=k, **zero), flat)).liquidation for k in (1, 3)}
    assert w[1] == pytest.approx(30_000) and w[3] == pytest.approx(30_000)


@pytest.mark.parametrize("execution", ["next_open", "next_close"])
def test_interval_one_investor_equals_account(execution):
    """k = 1、利率 0：沒有待匯現金，投資人層級的 TWR、XIRR 和引擎原本的結果完全相同（含成本、匯率變動）。"""
    from src.backtest.config import MAINSTREAM_COSTS

    c = BacktestConfig(**{**MAINSTREAM_COSTS, "initial_capital_twd": 50_000.0, "monthly_contribution_twd": 30_000.0,
                          "execution": execution})
    r = run_backtest(DollarCostAveraging("AAA"), dca_market(fx=[30.0, 30.5, 31.0, 31.5, 32.0, 32.5]), c)
    v = investor_view(r)
    pd.testing.assert_series_equal(v.unit_values(), r.unit_values("TWD"), check_names=False)
    assert v.xirr() == pytest.approx(r.xirr("TWD", liquidate=True), rel=1e-12)
    assert v.xirr(liquidate=False) == pytest.approx(r.xirr("TWD"), rel=1e-12)


def test_pending_interest_hand_example():
    """待匯現金年利率 1%（年複利、按日曆天數）：
    02-01 存 1 萬 → 03-01（29 天）→ 再存 1 萬 → 04-01（31 天）→ 存 1 萬後匯出 3 萬；利息留在銀行，04-15 再計 14 天。"""
    r = run(cfg(deposit_fee_twd=0.0))
    v = investor_view(r, pending_rate=0.01)
    g = lambda days: 1.01 ** (days / 365)  # noqa: E731
    at_0301 = 10_000 * g(29) + 10_000
    at_0401 = at_0301 * g(31) + 10_000 - 30_000  # 只剩利息
    assert v.pending[D[5]] == pytest.approx(at_0401)
    assert v.pending[D[6]] == pytest.approx(at_0401 * g(14))
    assert v.interest == pytest.approx(at_0401 * g(14))  # 全部是利息（本金都匯出了）
    assert v.pending[D[2]] == pytest.approx(10_000 * g(14))  # 期間中的利息也算進每日財富
    no_interest = investor_view(r)
    assert v.xirr() > no_interest.xirr()
    with pytest.raises(ValueError):
        investor_view(r, pending_rate=-0.01)


def test_lump_sum_investor_is_account():
    r = run_backtest(DollarCostAveraging("AAA"), market(),
                     BacktestConfig(**{**ZERO_COSTS, "initial_capital_twd": 30_000.0, "execution": "next_close"}))
    v = investor_view(r)
    assert v.flows.tolist() == [30_000.0] and (v.pending == 0).all()
    assert v.xirr() == pytest.approx(r.xirr("TWD", liquidate=True))


def test_initial_plus_batched_transfers():
    """期初單筆 + 每季匯款：期初那筆當天入帳，不算待匯現金。"""
    r = run(cfg(initial_capital_twd=30_000.0, deposit_fee_twd=0.0))
    v = investor_view(r)
    assert v.flows.tolist() == [30_000.0, 10_000.0, 10_000.0, 10_000.0]
    assert v.pending.tolist() == [0, 10_000, 10_000, 20_000, 20_000, 0, 0]
    assert math.isclose(v.flows.sum(), 60_000)
