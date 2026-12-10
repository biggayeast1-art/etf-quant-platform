"""依投入金額選途徑（src/routes/amounts.py）：公式與內插用手算驗證，模擬用小市場檢查一致性。"""

import math

import numpy as np
import pandas as pd
import pytest

from src.routes.amounts import (
    average_dividend_yield, best_route3, comparison_table, cost_weight, dca_gap, estate_exposure, formula_breakeven,
    interpolate_breakeven, lump_extra_cost, lump_gap, optimal_interval, realized_advantage, sim_breakeven,
    simulate_grid, solve_breakeven, tax_advantage, transfer_extra_cost,
)
from src.routes.proxy import proxy_prices


# ---------- 公式 ----------
def test_tax_advantage():
    # 殖利率 1.5% × (30% − 15%) − (0.07% − 0.03%) = 0.225% − 0.04%
    assert tax_advantage(0.015, 0.30) == pytest.approx(0.00185)
    assert tax_advantage(0.015, 0.15) == pytest.approx(-0.0004)  # 稅率相同時只剩費用率差


def test_transfer_extra_cost_hand():
    # 每 3 個月匯 3 萬、匯款費 800、匯率 30：
    # 途徑 3 買 (30,000 − 800) ÷ 30 = 973.3 美元，0.05% = 0.49 < 最低 1.7 → 1.7 美元
    # 途徑 1 每月 333.3 美元 × 0.1% = 0.333 美元（上限 1），3 個月 = 1.0 美元
    assert transfer_extra_cost(3, 10_000, 800, 30) == pytest.approx(800 + 30 * (1.7 - 1.0))


def test_cost_weight_no_growth_and_integrals():
    # g → 0：資金年數 = 12M × T² ÷ 2，權重 = 2 ÷ (12M × T)
    assert cost_weight(10_000, 10, 0.0) == pytest.approx(2 / (12 * 10_000 * 10))
    # g = 0.1：和數值積分比對 [∫ e^{g(T−s)} ds] ÷ [12M ∫ u e^{gu} du]
    g, T, M = 0.1, 10.0, 10_000.0
    u = np.linspace(0, T, 200_001)
    lost = np.trapezoid(np.exp(g * (T - u)), u)
    sens = 12 * M * np.trapezoid(u * np.exp(g * u), u)
    assert cost_weight(M, T, g) == pytest.approx(lost / sens, rel=1e-6)
    assert cost_weight(M, T, g) < cost_weight(M, T, 0.0)  # 資產成長讓固定成本的比例變小


def test_dca_gap_hand_no_growth():
    # 報酬 0、每月匯款：差距 = 優勢 − 12 × 每次額外成本 × 2 ÷ (12M × T)
    extra = 800 + 30 * (1.7 - 10_000 / 30 * 0.001)  # 途徑 3 最低 1.7 美元、途徑 1 0.333 美元
    expected = 0.002 - 12 * extra * 2 / (12 * 10_000 * 10)
    assert dca_gap(0.002, 10_000, 1, 800, 10, 0.0, 30) == pytest.approx(expected)
    assert dca_gap(0.002, 500, 1, 800, 10, 0.0, 30) == -math.inf  # 匯出的錢不夠付匯款費


def test_dca_gap_idle_cost_grows_with_interval():
    # 匯款費 0 時，間隔越長只多了閒置成本：k = 12 比 k = 1 差
    no_fee = [dca_gap(0.002, 100_000, k, 0.0, 10, 0.10, 30) for k in (1, 12)]
    assert no_fee[1] < no_fee[0]


def test_optimal_interval_hand():
    # Baumol–Tobin：k* = √(24 × 800 ÷ (10,000 × 0.1)) = √19.2
    r = math.exp(0.1) - 1  # g = ln(1 + r) = 0.1
    assert optimal_interval(800, 10_000, r) == pytest.approx(math.sqrt(19.2))


def test_lump_gap_hand():
    # 100 萬、匯款費 800、匯率 30：途徑 3 手續費 0.05% × 999,200 = 499.6 元，途徑 1 0.1% × 100 萬 = 1,000 元
    extra = 800 + 499.6 - 1000
    assert lump_extra_cost(1_000_000, 800, 30) == pytest.approx(extra)
    assert lump_gap(0.002, 1_000_000, 800, 10, 30, 0.0) == pytest.approx(0.002 + math.log(1 - extra / 1e6) / 10)
    assert lump_gap(0.002, 1_000_000, 800, 10, 30, 0.1) == pytest.approx(1.1 * (0.002 + math.log(1 - extra / 1e6) / 10))


def test_solve_breakeven():
    assert solve_breakeven(lambda a: 0.001 - 100 / a, 1_000, 1e8) == pytest.approx(100_000, rel=1e-5)
    assert solve_breakeven(lambda a: 0.001, 1_000, 1e8) == 0.0  # 最小金額就勝出
    assert solve_breakeven(lambda a: -0.001, 1_000, 1e8) == math.inf  # 不會勝出


def test_formula_breakeven_picks_best_interval():
    m, k = formula_breakeven("dca", 0.002, 800, 10, 0.0, 30)
    # 報酬 0 時沒有閒置成本，間隔越長匯款費越少 → 每年匯一次的兩平點最低
    assert k == 12
    assert dca_gap(0.002, m, 12, 800, 10, 0.0, 30) == pytest.approx(0.0, abs=1e-9)
    assert formula_breakeven("dca", -0.001, 800, 10, 0.1, 30)[0] == math.inf  # 沒有優勢：不會勝出


def test_interpolate_breakeven_linear_in_inverse_amount():
    # 差距 = 0.001 − 40 ÷ 金額：兩平點 40,000；格點 1 萬、2 萬、5 萬
    amounts = [10_000, 20_000, 50_000]
    gaps = [0.001 - 40 / a for a in amounts]  # −0.003、−0.001、+0.0002
    assert interpolate_breakeven(amounts, gaps) == pytest.approx(40_000)
    assert interpolate_breakeven(amounts, [0.1, 0.2, 0.3]) == 0.0
    assert interpolate_breakeven(amounts, [-0.3, -0.2, -0.1]) == math.inf


def test_average_dividend_yield_hand():
    idx = pd.DatetimeIndex(["2020-01-01", "2020-07-01", "2021-01-01"])  # 366 天
    spy = pd.DataFrame({"close": [100.0, 100.0, 100.0], "dividends": [0.0, 1.0, 1.0]}, index=idx)
    assert average_dividend_yield(spy, "2020-01-01", "2021-01-01") == pytest.approx(2 / (366 / 365.25) / 100)


def test_realized_advantage_round_trip():
    # 最大單筆的模擬差距反解成「優勢」，再代回公式要得到同一個差距
    grid = pd.DataFrame([
        {"mode": "lump", "amount": 1e7, "route": "route1", "tax": 0.30, "fee": np.nan, "xirr": 0.10},
        {"mode": "lump", "amount": 1e7, "route": "route3", "tax": np.nan, "fee": 800.0, "xirr": 0.12},
    ])
    adv = realized_advantage(grid, 10, 30)
    assert lump_gap(adv, 1e7, 800, 10, 30, 0.10) == pytest.approx(0.02)


# ---------- 模擬（小市場） ----------
@pytest.fixture(scope="module")
def small_market():
    idx = pd.bdate_range("2019-12-02", "2021-12-31")
    rng = np.random.default_rng(3)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.01, len(idx))))
    spy = pd.DataFrame({"open": close, "close": close, "dividends": np.where(idx.is_quarter_end, 0.6, 0.0)}, index=idx)
    fx = pd.Series(30.0, index=idx)
    return proxy_prices(spy, fx), fx


@pytest.fixture(scope="module")
def small_grid(small_market):
    prices, fx = small_market
    return simulate_grid(prices, fx, "2020-01-02", "2021-12-31", monthly_amounts=(10_000.0, 100_000.0),
                         lump_amounts=(300_000.0, 3_000_000.0), fees=(0.0, 800.0), taxes=(0.30, 0.15),
                         intervals=(1, 3))


def test_simulate_grid_rows(small_grid):
    g = small_grid
    # 每個定期定額金額：途徑 1 × 2 稅率 + 途徑 2 + 途徑 3 × 2 匯款費 × 2 頻率 = 7；單筆只有 1 個頻率 = 5
    assert (g[g["mode"] == "dca"].groupby("amount").size() == 7).all()
    assert (g[g["mode"] == "lump"].groupby("amount").size() == 5).all()
    assert g["xirr"].notna().all()


def test_lower_route1_tax_helps_route1(small_grid):
    r1 = small_grid[small_grid["route"] == "route1"]
    for (mode, amount), grp in r1.groupby(["mode", "amount"]):
        by_tax = grp.set_index("tax")["xirr"]
        assert by_tax[0.15] > by_tax[0.30]


def test_transfer_fee_hurts_route3(small_grid):
    best = best_route3(small_grid)
    for (mode, amount), grp in best.groupby(["mode", "amount"]):
        by_fee = grp.set_index("fee")["xirr"]
        assert by_fee[0.0] > by_fee[800.0]


def test_comparison_table_and_estate_flag(small_grid):
    t = comparison_table(small_grid, fee=800.0, tax=0.30)
    assert set(t["勝出"]) <= {"途徑 1", "途徑 2", "途徑 3"}
    lump = t[t["mode"] == "lump"].set_index("amount")
    # 300 萬 ÷ 30 = 10 萬美元：第一天就超過 6 萬；30 萬 = 1 萬美元：兩年內不會超過
    assert lump.loc[3_000_000.0, "途徑 1 超過 6 萬美元"] == "2020-01-02"
    assert lump.loc[300_000.0, "途徑 1 超過 6 萬美元"] == "未超過"
    gap = (t["途徑 3 XIRR"] - t["途徑 1 XIRR"]) * 100
    assert np.allclose(gap, t["途徑 3 − 途徑 1（pp）"])


def test_sim_breakeven_consistent_with_table(small_grid):
    t = comparison_table(small_grid, fee=800.0, tax=0.30)
    dca = t[t["mode"] == "dca"].sort_values("amount")
    expected = interpolate_breakeven(dca["amount"], dca["途徑 3 − 途徑 1（pp）"])
    assert sim_breakeven(small_grid, "dca", 800.0, 0.30) == pytest.approx(expected)


def test_estate_exposure_threshold():
    class Fake:
        def nav(self, currency):
            return pd.Series([50_000.0, 59_999.0, 60_000.0, 61_000.0, 55_000.0],
                             index=pd.bdate_range("2020-01-01", periods=5))
    peak, first = estate_exposure(Fake())
    assert peak == 61_000.0
    assert first == pd.Timestamp("2020-01-06")  # 營業日 01-01、02、03、06：01-03 剛好 6 萬不算「超過」


def test_route_config_amount_default_unchanged():
    from src.routes.compare import LUMP_SUM_TWD, MONTHLY_TWD, default_routes, route_config

    route = default_routes()[0]
    dates = pd.bdate_range("2020-01-01", "2020-12-31")
    assert route_config(route, "dca", "2020-01-02", "2020-12-31", dates).monthly_contribution_twd == MONTHLY_TWD
    assert route_config(route, "lump", "2020-01-02", "2020-12-31", dates).initial_capital_twd == LUMP_SUM_TWD
    cfg = route_config(route, "dca", "2020-01-02", "2020-12-31", dates, amount=50_000.0)
    assert cfg.monthly_contribution_twd == 50_000.0 and cfg.initial_capital_twd == 0.0
    with pytest.raises(ValueError):
        route_config(route, "dca", "2020-01-02", "2020-12-31", dates, amount=0.0)
