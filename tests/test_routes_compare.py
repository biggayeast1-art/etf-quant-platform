"""3-2 途徑比較模組：用三個不同交易日曆的合成市場手算驗證。"""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from src.backtest.config import ZERO_COSTS
from src.routes.investor import investor_view
from src.routes.compare import (
    ROUTE1_COSTS, ROUTE2_COSTS, ROUTE3_IBKR, Route, check_same_cash_flows, compare_routes, default_routes,
    route_config, run_route, scenarios, shifted,
)

DAYS = pd.bdate_range("2024-01-02", "2024-04-30")
HOLIDAYS = {  # 三個市場的休市日不同
    "VOO": ["2024-01-15", "2024-02-19", "2024-03-29"],
    "00646.TW": ["2024-02-08", "2024-02-09", "2024-02-12", "2024-02-13", "2024-02-14", "2024-04-04", "2024-04-05"],
    "CSPX.L": ["2024-01-01", "2024-03-29", "2024-04-01"],
}
START, END = "2024-01-02", "2024-04-26"


def synthetic_prices(dividend_on=None):
    rng = np.random.default_rng(0)
    out = {}
    for t, hol in HOLIDAYS.items():
        idx = DAYS.difference(pd.to_datetime(hol))
        close = 100 * np.cumprod(1 + rng.normal(0.0005, 0.01, len(idx)))
        df = pd.DataFrame({"open": close * 0.999, "high": close * 1.01, "low": close * 0.99, "close": close,
                           "adj_close": close, "volume": 1000, "dividends": 0.0, "stock_splits": 0.0}, index=idx)
        if dividend_on and t in dividend_on:
            df.loc[dividend_on[t], "dividends"] = 1.0
        out[t] = df
    return out


def synthetic_fx():
    days = pd.date_range("2023-12-25", "2024-05-10")
    return pd.Series(30 + 0.01 * np.arange(len(days)), index=days, name="usd_twd")


def zero_cost(route: Route) -> Route:
    extra = {"account_currency": "TWD"} if route.costs.get("account_currency") == "TWD" else {}
    return replace(route, costs={**ZERO_COSTS, **extra})


def test_all_routes_execute_at_next_close():
    for r in default_routes():
        cfg = route_config(r, "lump", START, END, DAYS)
        assert cfg.execution == "next_close"


@pytest.mark.parametrize("mode", ["lump", "dca"])
def test_same_cash_flows_across_calendars(mode):
    table, results = compare_routes(default_routes(), mode, synthetic_prices(), synthetic_fx(), START, END)
    counts = table["付款次數"].tolist()
    assert len(set(counts)) == 1
    assert len(set(table["投入（新台幣）"])) == 1
    if mode == "dca":
        assert counts[0] == 3  # 2、3、4 月的第一個交易日（起始日 1/2 視為非月初，見引擎說明）
        # 各市場的月初可以不同：2/1 都開市，但 4/1 倫敦休市 → 4/2
        assert results["route3"].deposits["date"].iloc[-1] == pd.Timestamp("2024-04-02")
        assert results["route1"].deposits["date"].iloc[-1] == pd.Timestamp("2024-04-01")


def test_check_same_cash_flows_rejects_mismatch():
    _, results = compare_routes(default_routes(), "dca", synthetic_prices(), synthetic_fx(), START, END)
    views = {k: investor_view(r) for k, r in results.items()}
    views["route2"].flows = views["route2"].flows.iloc[:-1]
    with pytest.raises(AssertionError, match="現金流不同"):
        check_same_cash_flows(views)


@pytest.mark.parametrize("key", ["route1", "route2", "route3"])
def test_zero_cost_buy_and_hold_equals_price_ratio(key):
    """成本 0、買進持有：期末新台幣價值 ÷ 投入 = 價格漲幅 ×（美元途徑）匯率漲幅。
    00646、CSPX 的價格已含基金層級的稅與內扣費用，所以不能再另外扣任何東西。"""
    route = zero_cost(next(r for r in default_routes() if r.key == key))
    prices, fx = synthetic_prices(), synthetic_fx()
    r = run_route(route, "lump", prices, fx, START, END)
    close = prices[route.ticker]["close"]
    buy_day, last_day = r.trades["date"].iloc[0], r.daily.index[-1]
    expected = close[last_day] / close[buy_day]
    if key != "route2":
        expected *= r.daily["fx_twd"].iloc[-1] / r.deposits["fx_twd"].iloc[0]
    assert r.nav("TWD").iloc[-1] / 1_000_000 == pytest.approx(expected, rel=1e-12)
    assert buy_day == r.daily.index[1]  # 第 0 天收盤決定、第 1 天收盤成交


def test_fund_level_tax_not_deducted_again():
    """若 00646 或 CSPX 出現配息（合成），投資人層級不可再扣 30%；途徑 1 的 VOO 照扣 30%。"""
    prices = synthetic_prices(dividend_on={"VOO": "2024-03-01", "00646.TW": "2024-03-01", "CSPX.L": "2024-03-01"})
    _, results = compare_routes(default_routes(), "lump", prices, synthetic_fx(), START, END)
    d1, d2, d3 = (results[k].dividends for k in ("route1", "route2", "route3"))
    assert len(d1) == len(d2) == len(d3) == 1
    assert d1["tax"].iloc[0] == pytest.approx(0.30 * d1["gross"].iloc[0])
    assert d2["tax"].iloc[0] == 0.0 and d3["tax"].iloc[0] == 0.0


def test_route_defaults():
    assert ROUTE1_COSTS["withholding_tax"] == 0.30
    assert ROUTE2_COSTS["account_currency"] == "TWD" and ROUTE2_COSTS["sell_tax_rate"] == 0.001
    assert ROUTE2_COSTS["withholding_tax"] == ROUTE3_IBKR["withholding_tax"] == 0.0
    fx_known = {r.key: r.fx_same_day for r in default_routes()}
    assert fx_known == {"route1": True, "route2": False, "route3": False}  # 只有紐約收盤時已知當天匯率


def test_each_scenario_changes_one_thing():
    base = {r.key: r for r in default_routes()}
    for name, routes in scenarios().items():
        changed = [r.key for r in routes
                   if (r.ticker, r.label, r.costs, r.start_shift, r.end_shift)
                   != (base[r.key].ticker, base[r.key].label, base[r.key].costs, base[r.key].start_shift,
                       base[r.key].end_shift)]
        if name == "預設":
            assert changed == []
        elif "其他途徑晚 1 天" in name:
            assert changed == ["route1", "route3"]
        else:
            assert len(changed) == 1, name
    s = scenarios()
    assert {r.key: r.costs["withholding_tax"] for r in s["途徑 1 預扣稅 15%"]}["route1"] == 0.15
    assert {r.key: r.costs["withholding_tax"] for r in s["途徑 1 預扣稅 10%"]}["route1"] == 0.10


def test_shifted_dates():
    dates = DAYS.difference(pd.to_datetime(HOLIDAYS["00646.TW"]))
    assert shifted(dates, "2024-02-10", 0, "start") == pd.Timestamp("2024-02-15")  # 連假中 → 往後找
    assert shifted(dates, "2024-02-10", 0, "end") == pd.Timestamp("2024-02-07")  # 結束日 → 往前找
    assert shifted(dates, "2024-02-07", 1, "end") == pd.Timestamp("2024-02-15")
    assert shifted(dates, "2024-02-15", -1, "start") == pd.Timestamp("2024-02-07")
    with pytest.raises(ValueError):
        shifted(dates, "2024-01-02", -1, "start")


def test_usd_routes_valued_at_same_fx_and_exit_costs_counted():
    """期末估值：途徑 1、3 同一天用同一個匯率；成本合計包含期末變現的成本（XIRR（變現後）也有扣）。"""
    table, results = compare_routes(default_routes(), "lump", synthetic_prices(), synthetic_fx(), START, END)
    assert results["route1"].daily["fx_twd"].iloc[-1] == results["route3"].daily["fx_twd"].iloc[-1]
    for key, r in results.items():
        exit_cost = float(r.nav("TWD").iloc[-1]) - r.liquidation_value("TWD")
        assert exit_cost > 0
        assert table.loc[key, "成本：exit_twd"] == pytest.approx(exit_cost)
        listed = [c for c in table.columns if c.startswith("成本：")]
        assert table.loc[key, "成本合計（新台幣）"] == pytest.approx(table.loc[key, listed].fillna(0).sum())


def test_transfer_table_same_payments_and_fee_totals():
    """每月／每季／每年匯款與途徑 1、2 並列：投資人付款次數與總額全部相同；匯款費合計 = 匯款次數 × 匯款費。
    合成期間只有 3 次付款：每年匯款期末還沒匯過，錢全部是待匯現金。"""
    from src.routes.compare import transfer_table

    t = transfer_table(synthetic_prices(), synthetic_fx(), START, END)
    assert t["付款次數"].nunique() == 1 and t["投入（新台幣）"].nunique() == 1
    assert t.loc["route3_k1_fee800", "匯款次數"] == 3
    assert t.loc["route3_k3_fee800", "匯款次數"] == 1
    assert t.loc["route3_k12_fee800", "匯款次數"] == 0
    assert t.loc["route3_k12_fee800", "期末待匯現金（新台幣）"] == 30_000
    assert t.loc["route3_k12_fee800", "XIRR（變現後）"] == pytest.approx(0.0, abs=1e-9)  # 錢沒動、沒利息
    for key, row in t.iterrows():
        if key.startswith("route3"):
            fee = float(key.split("fee")[1].split("_")[0])
            assert row["匯款費合計（新台幣）"] == pytest.approx(row["匯款次數"] * fee)
    assert t.loc["route3_k3_fee800_rate1", "待匯現金利息（新台幣）"] > 0
    assert t.loc["route3_k3_fee0", "XIRR（變現後）"] > t.loc["route3_k3_fee800", "XIRR（變現後）"]
