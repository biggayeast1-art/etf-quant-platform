"""成本與稅的單元測試（2-2，2-3 改用 CommissionSchedule）：手續費、滑價、換匯價差、股息預扣稅、最低交易門檻，全部手算。

小市場（見 test_backtest_engine.small_market）：
    AAA 開盤 [10, 10, 11, 11.5, 12]、收盤 [10, 10.5, 11, 12, 12.5]，d3 除息每股 0.5
    BBB 開盤 [20, 20, 20, 21, 22]，匯率固定 30
"""

import itertools

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import CONSERVATIVE_COSTS, CONSERVATIVE_SCHEDULE, ZERO_COSTS, BacktestConfig, CommissionSchedule
from src.backtest.engine import run_backtest
from src.backtest.strategy import BuyAndHold
from tests.test_backtest_engine import DATES, Momentum3, Scheduled, random_market, small_market


def cfg(**kwargs):
    """從「完全無成本」出發，只打開要測的那一項。"""
    base = dict(initial_capital_twd=300_000, **ZERO_COSTS)
    base.update(kwargs)
    return BacktestConfig(**base)


# ---------- 換匯價差 ----------

def test_fx_spread_on_deposit():
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(fx_spread_buy=0.002))
    usd = 300_000 / (30 * 1.002)  # = 9,980.04 美元（中間價可換 10,000）
    assert r.deposits["amount_usd"].iloc[0] == pytest.approx(usd)
    assert r.deposits["fx_cost_twd"].iloc[0] == pytest.approx(300_000 - usd * 30)  # ≈ 598.80
    assert r.daily["nav_usd"].iloc[0] == pytest.approx(usd)
    # 新台幣報酬以投入的 300,000 為基準 → 換匯成本反映在報酬裡；美元報酬以換到的美元為基準 → 不受影響
    no_spread = run_backtest(BuyAndHold("AAA"), small_market(), cfg())
    assert r.total_return("USD") == pytest.approx(no_spread.total_return("USD"))
    assert r.total_return("TWD") == pytest.approx((1 + no_spread.total_return("TWD")) / 1.002 - 1)


# ---------- 手續費 ----------

def test_commission_rate_applies():
    # 10,000 美元全買：v + 0.25% × v = 10,000 → v = 9,975.06，手續費 24.94（> 最低 10）
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(commission=CONSERVATIVE_SCHEDULE))
    v = 10_000 / 1.0025
    assert r.trades["value_usd"].iloc[0] == pytest.approx(v)
    assert r.trades["commission_usd"].iloc[0] == pytest.approx(v * 0.0025)
    assert r.positions.loc[DATES[1], "AAA"] == pytest.approx(v / 10)
    assert r.daily["cash_usd"].iloc[1] == pytest.approx(0, abs=1e-6)


def test_commission_minimum_applies():
    # 30,000 台幣 = 1,000 美元：0.25% 只有 2.5 美元 < 最低 10 → v = 1,000 − 10 = 990
    r = run_backtest(
        BuyAndHold("AAA"), small_market(), cfg(initial_capital_twd=30_000, commission=CONSERVATIVE_SCHEDULE)
    )
    assert r.trades["value_usd"].iloc[0] == pytest.approx(990)
    assert r.trades["commission_usd"].iloc[0] == pytest.approx(10)
    assert r.positions.loc[DATES[1], "AAA"] == pytest.approx(99)


def test_commission_at_boundary():
    # 成交 4,000 美元時 0.25% 剛好 = 10 美元：兩種算法答案相同。預算 4,010 美元 = 120,300 台幣
    r = run_backtest(
        BuyAndHold("AAA"), small_market(), cfg(initial_capital_twd=120_300, commission=CONSERVATIVE_SCHEDULE)
    )
    assert r.trades["value_usd"].iloc[0] == pytest.approx(4000)
    assert r.trades["commission_usd"].iloc[0] == pytest.approx(10)


def test_commission_on_reinvest():
    # 第一筆扣了手續費，只買到 9,975.06 / 10 = 997.506 股 → d3 配息 = 997.506 × 0.5 = 498.75
    # d4 再投入：0.25% × 498.75 = 1.25 < 10 → 用最低收費，買 498.75 − 10 = 488.75 美元
    r = run_backtest(
        BuyAndHold("AAA"), small_market(), cfg(commission=CONSERVATIVE_SCHEDULE, min_trade_usd=0)
    )
    dividend = 10_000 / 1.0025 / 10 * 0.5
    assert r.dividends["net_usd"].iloc[0] == pytest.approx(dividend)
    reinvest = r.trades[r.trades["reason"] == "reinvest"].iloc[0]
    assert reinvest["value_usd"] == pytest.approx(dividend - 10)
    assert reinvest["commission_usd"] == pytest.approx(10)
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(0, abs=1e-6)


def test_small_full_exit_commission_capped():
    # 只買 5 美元，出清時最低手續費 10 > 賣出金額 → 手續費最多收到等於賣出金額，現金不會變負
    schedule = {"2024-01-02": {"AAA": 0.0005}, "2024-01-04": {}}
    r = run_backtest(Scheduled(schedule), small_market(), cfg(commission=CommissionSchedule(min_usd=10)))
    sell = r.trades[r.trades["side"] == "sell"].iloc[0]
    assert sell["commission_usd"] == pytest.approx(sell["value_usd"])
    assert (r.daily["cash_usd"] >= 0).all()
    assert r.positions.loc[DATES[3]].sum() == 0


# ---------- 滑價 ----------

def test_slippage_buy_and_sell():
    schedule = {"2024-01-02": {"AAA": 1.0}, "2024-01-04": {}}
    r = run_backtest(Scheduled(schedule), small_market(), cfg(slippage_bps=5, dividends="cash"))
    buy, sell = r.trades.iloc[0], r.trades.iloc[1]
    assert buy["fill_price"] == pytest.approx(10 * 1.0005)  # 買貴 5 bps
    shares = 10_000 / 10.005
    assert buy["shares"] == pytest.approx(shares)
    assert buy["slippage_usd"] == pytest.approx(shares * 0.005)
    assert sell["fill_price"] == pytest.approx(11.5 * 0.9995)  # d3 開盤 11.5，賣便宜 5 bps
    # 出清後現金 = 賣得 + 配息（d3 除息、d2 收盤仍持有）
    assert r.daily["cash_usd"].iloc[3] == pytest.approx(shares * 11.5 * 0.9995 + shares * 0.5)


# ---------- 股息預扣稅 ----------

@pytest.mark.parametrize(
    "kwargs, rate",
    [
        (dict(withholding_tax=0.30), 0.30),  # 預設 30%
        (dict(withholding_tax=0.30, withholding_tax_by_ticker={"AAA": 0.0}), 0.0),  # 例如債券 ETF 免扣
        (dict(withholding_tax=0.30, withholding_tax_by_ticker={"aaa": 0.15}), 0.15),  # 代號大小寫不影響
        (dict(withholding_tax=0.30, withholding_tax_by_ticker={"BBB": 0.0}), 0.30),  # 覆寫別檔不影響 AAA
    ],
)
def test_withholding_tax(kwargs, rate):
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(**kwargs))
    div = r.dividends.iloc[0]
    assert div["gross_usd"] == pytest.approx(500)  # 1,000 股 × 0.5
    assert div["tax_usd"] == pytest.approx(500 * rate)
    assert div["net_usd"] == pytest.approx(500 * (1 - rate))
    # 再投入的是稅後金額：d4 開盤 12 元
    assert r.positions.loc[DATES[4], "AAA"] == pytest.approx(1000 + 500 * (1 - rate) / 12)


def test_default_tax_is_30_percent_for_all():
    c = BacktestConfig()
    assert c.tax_rate("SPY") == 0.30 and c.tax_rate("BND") == 0.30


# ---------- 最低交易門檻 ----------

def test_min_trade_derived_from_costs():
    c = BacktestConfig(**CONSERVATIVE_COSTS)
    assert c.min_trade_for(c.commission) == pytest.approx(1000)  # 10 ÷ 1%
    c = BacktestConfig(**CONSERVATIVE_COSTS, max_commission_ratio=0.02)
    assert c.min_trade_for(c.commission) == pytest.approx(500)
    c = BacktestConfig()  # 主流預設：無最低收費 → 門檻 0（一般與定期定額都是）
    assert c.min_trade_for(c.commission) == 0 and c.min_trade_for(c.dca_commission) == 0
    assert c.min_trade_for(CommissionSchedule(rate=0.001, fixed_usd=2.0)) == pytest.approx(200)  # 每筆固定 2 美元
    c = BacktestConfig(**{**CONSERVATIVE_COSTS, "min_trade_usd": 50})  # 手動指定覆蓋，兩組都用 50（情境組內已有的欄位要這樣覆寫）
    assert c.min_trade_for(c.commission) == 50 and c.min_trade_for(c.dca_commission) == 50


def test_default_threshold_accumulates_dividend():
    # 預設門檻 1,000 美元：500 美元的配息不再投入，留在現金
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(min_trade_usd=None, commission=CommissionSchedule(min_usd=10)))
    assert (r.trades["reason"] == "reinvest").sum() == 0
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(500, rel=1e-3)


# ---------- 2-1 邊界修正：新目標執行當天的配息不可再排入隔天的再投入 ----------

def test_fresh_target_day_dividend_not_reinvested():
    # d2 收盤決定改成 AAA 80% → d3（除息日）開盤執行；當天配息 500 已含在分母裡
    # 成交前淨值 = 1,000 × 11.5 + 500 = 12,000 → AAA 9,600、現金 2,400（刻意保留 20%）
    schedule = {"2024-01-02": {"AAA": 1.0}, "2024-01-04": {"AAA": 0.8}}
    r = run_backtest(Scheduled(schedule), small_market(), cfg(dividends="reinvest"))
    assert r.daily["cash_usd"].iloc[3] == pytest.approx(2400)
    # 隔天 d4 不可把 500 配息再投入，現金仍是 2,400
    assert (r.trades["reason"] == "reinvest").sum() == 0
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(2400)


# ---------- 設定檢查 ----------

def test_reconcile_mode_requires_zero_costs():
    with pytest.raises(ValueError, match="reconcile"):
        BacktestConfig(dividends="reconcile")
    BacktestConfig(dividends="reconcile", **ZERO_COSTS)  # 成本 0 可以


def test_invalid_cost_values():
    with pytest.raises(ValueError):
        BacktestConfig(withholding_tax=1.5)
    with pytest.raises(ValueError):
        BacktestConfig(withholding_tax_by_ticker={"BND": -0.1})
    with pytest.raises(ValueError):
        BacktestConfig(slippage_bps=-1)
    with pytest.raises(ValueError):
        BacktestConfig(max_commission_ratio=0)


# ---------- 有成本時的不變量 ----------

@pytest.mark.parametrize(
    "execution, dividends, fractional",
    list(itertools.product(["next_open", "next_close"], ["reinvest", "cash"], [True, False])),
)
def test_invariants_with_conservative_costs(execution, dividends, fractional):
    market, _ = random_market()
    config = BacktestConfig(
        **CONSERVATIVE_COSTS, initial_capital_twd=3_000_000, execution=execution, dividends=dividends, fractional=fractional
    )
    r = run_backtest(Momentum3(), market, config)
    t = r.trades
    assert len(t) > 10
    assert (r.daily["cash_usd"] >= 0).all()
    assert (r.positions.to_numpy() >= 0).all()
    # 每筆手續費 = max(金額 × 0.25%, 10)（出清時最多等於金額）
    expected = np.maximum(t["value_usd"] * 0.0025, 10)
    expected = np.where(t["side"] == "sell", np.minimum(expected, t["value_usd"]), expected)
    np.testing.assert_allclose(t["commission_usd"], expected)
    # 除了全部出清，每筆交易金額都 >= 1,000 美元門檻
    exits = t["side"] == "sell"
    assert (t.loc[~exits, "value_usd"] >= 1000 - 1e-6).all()
    # 現金流量完全由紀錄解釋：入金 − 買進 − 手續費 + 賣出 + 稅後配息 = 期末現金
    buys = t["side"] == "buy"
    cash = (
        r.deposits["amount_usd"].sum()
        - t.loc[buys, "value_usd"].sum()
        + t.loc[~buys, "value_usd"].sum()
        - t["commission_usd"].sum()
        + r.dividends["net_usd"].sum()
    )
    assert cash == pytest.approx(r.daily["cash_usd"].iloc[-1], abs=1e-6)


def test_cost_summary_matches_logs():
    market, _ = random_market()
    r = run_backtest(BuyAndHold("AAA"), market, BacktestConfig(initial_capital_twd=3_000_000))
    s = r.cost_summary()
    assert s["fx_spread_twd"] == pytest.approx(3_000_000 - 3_000_000 / 1.002)
    assert s["commission_twd"] > 0 and s["slippage_twd"] > 0 and s["withholding_tax_twd"] > 0
    assert s["withholding_tax_twd"] == pytest.approx((r.dividends["tax_usd"] * r.dividends["usd_twd"]).sum())
    # 預扣稅 = 稅前配息的 30%
    assert r.dividends["tax_usd"].sum() == pytest.approx(0.3 * r.dividends["gross_usd"].sum())


def test_costs_lower_return():
    market, _ = random_market()
    free = run_backtest(BuyAndHold("AAA"), market, BacktestConfig(initial_capital_twd=3_000_000, **ZERO_COSTS))
    costly = run_backtest(BuyAndHold("AAA"), market, BacktestConfig(initial_capital_twd=3_000_000))
    assert costly.total_return("TWD") < free.total_return("TWD")
    pd.testing.assert_index_equal(free.daily.index, costly.daily.index)


def test_cost_breakdown_report():
    from src.backtest.cost_report import cost_breakdown

    market, _ = random_market()
    table = cost_breakdown("AAA", years=1, market=market, capital_twd=3_000_000)
    assert table.loc["無成本", "實付成本（新台幣）"] == 0
    assert table.loc["全部成本", "新台幣報酬"] < table.loc["無成本", "新台幣報酬"]
    for label in ["只有滑價", "只有換匯價差", "只有股息預扣稅"]:  # 這三項一定讓報酬變差
        assert table.loc[label, "影響（百分點）"] < 0
        assert table.loc[label, "實付成本（新台幣）"] > 0
    singles = table.loc[["只有手續費", "只有滑價", "只有換匯價差", "只有股息預扣稅"], "影響（百分點）"].sum()
    assert table.attrs["interaction"] == pytest.approx(table.loc["全部成本", "影響（百分點）"] - singles)


# ---------- 提交前檢查補的回歸測試 ----------

def test_reinvest_threshold_uses_trade_value_after_commission():
    # 配息 1,000.50 美元 > 門檻 1,000，但扣 10 美元手續費後只能買 990.50 < 門檻 → 不買，繼續累積
    # （否則手續費 10 / 990.5 = 1.01%，超過 max_commission_ratio 1% 的保證）
    market = small_market(aaa_kwargs={"dividends": [0, 0, 0, 1.003, 0]})
    r = run_backtest(BuyAndHold("AAA"), market, cfg(commission=CONSERVATIVE_SCHEDULE, min_trade_usd=None))
    assert r.dividends["net_usd"].iloc[0] > 1000
    assert (r.trades["reason"] == "reinvest").sum() == 0
    assert r.daily["cash_usd"].iloc[4] == pytest.approx(r.dividends["net_usd"].iloc[0])


def test_every_trade_commission_within_max_ratio():
    # 保守成本：除了出清，每筆交易的手續費 / 金額 <= 1%
    market, _ = random_market(n=600)
    for strategy, fractional in itertools.product((BuyAndHold("AAA"), Momentum3()), (True, False)):
        # 整數股：捨去後金額變小，門檻要在捨去「之後」檢查（真實 SPY 曾出現 1 股 591 美元付 10 美元）
        r = run_backtest(strategy, market, BacktestConfig(**CONSERVATIVE_COSTS, initial_capital_twd=3_000_000, fractional=fractional))
        t = r.trades[r.trades["side"] == "buy"]
        assert len(t) > 0
        assert (t["commission_usd"] / t["value_usd"] <= 0.01 + 1e-12).all()


def test_config_is_hashable_and_immutable():
    a = BacktestConfig(withholding_tax_by_ticker={"bnd": 0.0, "TLT": 0.1})
    b = BacktestConfig(withholding_tax_by_ticker={"TLT": 0.1, "BND": 0.0})
    assert a == b and hash(a) == hash(b)  # 順序、大小寫不影響
    assert a.withholding_tax_by_ticker == (("BND", 0.0), ("TLT", 0.1))
    with pytest.raises(TypeError):
        a.withholding_tax_by_ticker["SPY"] = 0.0  # tuple 不能修改
    assert a.to_dict()["withholding_tax_by_ticker"] == (("BND", 0.0), ("TLT", 0.1))


def test_empty_logs_have_numeric_dtypes():
    # 不配息、不交易時，紀錄表仍是數字欄位，cost_summary 等計算不會出錯
    market = small_market(aaa_kwargs={"dividends": [0.0] * 5})
    r = run_backtest(Scheduled({}), market, BacktestConfig(initial_capital_twd=300_000))
    assert r.trades.empty and r.dividends.empty
    assert r.dividends["tax_usd"].dtype == float and r.trades["commission_usd"].dtype == float
    assert r.cost_summary()["withholding_tax_twd"] == 0


# ---------- 2-3：手續費模型（費率、最低、最高、每筆固定）與情境組 ----------

@pytest.mark.parametrize(
    "schedule, value, fee",
    [
        (CommissionSchedule(rate=0.001), 5_000, 5.0),  # 0.1% × 5,000
        (CommissionSchedule(rate=0.001), 50, 0.05),  # 無最低收費：小額也只收 0.1%
        (CommissionSchedule(rate=0.0025, min_usd=10), 1_000, 10.0),  # 2.5 < 最低 10
        (CommissionSchedule(rate=0.0025, min_usd=10), 8_000, 20.0),  # 20 > 最低 10
        (CommissionSchedule(rate=0.001, max_usd=1.0), 300, 0.3),  # 0.3 < 上限 1
        (CommissionSchedule(rate=0.001, max_usd=1.0), 5_000, 1.0),  # 5 → 封頂 1
        (CommissionSchedule(rate=0.0, fixed_usd=1.99), 5_000, 1.99),  # 每筆固定
        (CommissionSchedule(rate=0.001, min_usd=3, max_usd=20, fixed_usd=0.5), 1_000, 3.5),  # 1 → 最低 3，+0.5
        (CommissionSchedule(rate=0.001, min_usd=3, max_usd=20, fixed_usd=0.5), 50_000, 20.5),  # 50 → 上限 20，+0.5
        (CommissionSchedule(rate=0.0025, min_usd=10), 0, 0.0),  # 沒有成交不收
    ],
)
def test_commission_schedule_fee(schedule, value, fee):
    assert schedule.fee(value) == pytest.approx(fee)


def test_commission_schedule_validation():
    with pytest.raises(ValueError):
        CommissionSchedule(rate=0.001, min_usd=10, max_usd=5)  # 最低 > 最高
    with pytest.raises(ValueError):
        CommissionSchedule(rate=-0.001)
    with pytest.raises(TypeError):
        BacktestConfig(commission=0.001)  # 必須用 CommissionSchedule


def test_cost_presets():
    from src.backtest.config import MAINSTREAM_COSTS

    main = BacktestConfig()  # 預設 = 2026 主流
    assert main == BacktestConfig(**MAINSTREAM_COSTS)
    assert main.commission == CommissionSchedule(rate=0.001)
    assert main.dca_commission == CommissionSchedule(rate=0.001, max_usd=1.0)
    assert (main.fx_spread_buy, main.fx_spread_sell, main.withholding_tax) == (0.002, 0.002, 0.30)
    cons = BacktestConfig(**CONSERVATIVE_COSTS)  # 一行切換到保守情境
    assert cons.commission == cons.dca_commission == CommissionSchedule(rate=0.0025, min_usd=10)
    assert not BacktestConfig(**ZERO_COSTS).has_costs
    hash(cons)  # 含 CommissionSchedule 仍可 hash


def test_mainstream_small_reinvest_has_no_threshold():
    # 主流預設無最低收費 → 門檻 0：500 美元配息隔天就再投入，只付 0.1%
    r = run_backtest(BuyAndHold("AAA"), small_market(), cfg(commission=CommissionSchedule(rate=0.001), min_trade_usd=None))
    reinvest = r.trades[r.trades["reason"] == "reinvest"].iloc[0]
    assert reinvest["commission_usd"] == pytest.approx(reinvest["value_usd"] * 0.001)
    assert reinvest["value_usd"] + reinvest["commission_usd"] == pytest.approx(r.dividends["net_usd"].iloc[0])
