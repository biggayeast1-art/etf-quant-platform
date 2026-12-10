"""結果範圍（src/routes/ranges.py）：期間切法、獨立期間數、分位數／實際結果的選法用手算驗證；
任一起點的結果必須和 3-2 的 compare_routes 逐值相同。"""

import math

import numpy as np
import pandas as pd
import pytest

from src.routes.compare import compare_routes
from src.routes.proxy import proxy_prices
from src.routes.ranges import (
    AMOUNTS, Job, independent_periods, middle_index, month_bounds, range_routes, route_gaps, run_all, run_window,
    summarize, windows,
)


# ---------- 期間 ----------
def test_month_bounds_drops_first_and_unfinished_months():
    # 資料 2020-01-15 開始（第一個月無法確認完整）、到 2020-05-06（5 月還沒結束）
    dates = pd.bdate_range("2020-01-15", "2020-05-06")
    mb = month_bounds(dates, last_end="2020-05-06")
    assert [str(m) for m in mb.index] == ["2020-02", "2020-03", "2020-04"]
    assert mb.loc[pd.Period("2020-02"), "first"] == pd.Timestamp("2020-02-03")
    assert mb.loc[pd.Period("2020-04"), "last"] == pd.Timestamp("2020-04-30")
    # 結束日在月中：那個月的最後一個交易日晚於結束日 → 不完整
    assert [str(m) for m in month_bounds(dates, last_end="2020-04-29").index] == ["2020-02", "2020-03"]


def test_windows_hand():
    dates = pd.bdate_range("2019-12-02", "2023-03-15")  # 完整月份 2020-01～2023-02（38 個月）
    w = windows(dates, 1, last_end="2023-03-15")
    assert len(w) == 38 - 12 + 1
    assert w[0] == (pd.Timestamp("2020-01-01"), pd.Timestamp("2020-12-31"))  # bdate 沒有假日
    assert w[-1] == (pd.Timestamp("2022-03-01"), pd.Timestamp("2023-02-28"))
    assert windows(dates, 4, last_end="2023-03-15") == []  # 38 個月不夠 48 個月
    assert independent_periods(dates, 1, last_end="2023-03-15") == pytest.approx(38 / 12)


def test_windows_skip_data_gaps():
    dates = pd.bdate_range("2019-12-02", "2021-07-15")  # 完整月份到 2021-06（資料最後一個月 2021-07 不用）
    dates = dates[(dates < "2020-06-01") | (dates > "2020-06-30")]  # 2020-06 整個月沒有資料
    starts = [s for s, _ in windows(dates, 1, last_end="2021-07-15")]
    # 任何跨過 2020-06 的 12 個月期間都不能用
    assert all(not (s <= pd.Timestamp("2020-06-15") <= s + pd.DateOffset(months=12)) for s in starts)
    assert pd.Timestamp("2020-07-01") in starts


# ---------- 摘要 ----------
def test_middle_index_actual_result():
    assert middle_index(np.array([3.0, 1.0, 2.0])) == 2  # 排序 1、2、3 → 中間是 2（位置 2）
    assert middle_index(np.array([4.0, 1.0, 3.0, 2.0])) == 3  # 偶數個取較低的中間值 2，不內插成 2.5


def fake_runs(years: int, xirrs: list[float]) -> pd.DataFrame:
    starts = pd.date_range("2000-02-01", periods=len(xirrs), freq="MS")
    return pd.DataFrame({
        "years": years, "mode": "lump", "route": "route1", "start": starts, "end": starts,
        "invested": 100.0, "wealth": [100.0 * (1 + x) for x in xirrs], "xirr": xirrs,
    })


def test_summarize_percentiles_only_with_enough_independent_periods():
    dates = pd.bdate_range("1999-12-01", "2011-01-31")  # 完整月份 2000-01～2010-12 = 132 個月
    xs = [0.05, -0.10, 0.20, 0.00, 0.10]
    short = summarize(fake_runs(1, xs), dates, last_end="2011-01-31").iloc[0]  # 132 ÷ 12 = 11 段
    assert short["independent"] == pytest.approx(11.0)
    assert short["percentiles_shown"]
    assert short["p10_xirr"] == pytest.approx(np.percentile(xs, 10))  # 排序 −0.1、0、0.05、0.1、0.2 → −0.06
    assert short["p10_xirr"] == pytest.approx(-0.06)
    assert short["p50_xirr"] == pytest.approx(0.05)
    assert short["worst_xirr"] == -0.10 and short["worst_start"] == pd.Timestamp("2000-03-01")
    assert short["best_xirr"] == 0.20 and short["best_start"] == pd.Timestamp("2000-04-01")
    assert short["share_loss"] == pytest.approx(1 / 5)  # 只有 −10% 那個起點期末低於投入（0% 剛好打平不算）

    long = summarize(fake_runs(20, xs), dates, last_end="2011-01-31").iloc[0]  # 132 ÷ 240 = 0.55 段
    assert not long["percentiles_shown"]
    assert math.isnan(long["p10_xirr"]) and math.isnan(long["p90_wealth"])
    assert long["middle_xirr"] == 0.05 and long["middle_start"] == pd.Timestamp("2000-02-01")  # 實際結果


def test_route_gaps_hand():
    base = fake_runs(5, [0.10, 0.02])
    r2 = base.assign(route="route2", xirr=[0.095, 0.014])
    r3 = base.assign(route="route3", xirr=[0.102, 0.024])
    g = route_gaps(pd.concat([base, r2, r3])).iloc[0]
    assert g["route2_minus_route1_min"] == pytest.approx(-0.6)
    assert g["route2_minus_route1_max"] == pytest.approx(-0.5)
    assert g["route3_minus_route1_median"] == pytest.approx(0.3)
    assert g["route1_best_minus_worst"] == pytest.approx(8.0)


# ---------- 和 3-2 一致 ----------
@pytest.fixture(scope="module")
def market():
    idx = pd.bdate_range("2017-11-01", "2019-03-15")
    rng = np.random.default_rng(7)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(idx))))
    spy = pd.DataFrame({"open": close, "close": close, "dividends": np.where(idx.is_quarter_end, 0.5, 0.0)}, index=idx)
    fx = pd.Series(30 * np.exp(np.cumsum(rng.normal(0, 0.003, len(idx)))), index=idx)
    return proxy_prices(spy, fx), fx


@pytest.mark.parametrize("mode", ["dca", "lump"])
def test_window_equals_compare_routes(market, mode):
    prices, fx = market
    start, end = windows(prices["VOO"].index, 1, last_end="2019-03-15")[2]
    rows = {r["route"]: r for r in run_window(Job(1, mode, start, end), prices, fx)}
    table, _ = compare_routes(range_routes(), mode, prices, fx, str(start.date()), str(end.date()))
    for key in ("route1", "route2", "route3"):
        assert rows[key]["xirr"] == table.loc[key, "XIRR（變現後）"]
        assert rows[key]["wealth"] == table.loc[key, "期末變現（新台幣）"]
        assert rows[key]["invested"] == table.loc[key, "投入（新台幣）"]


def test_dca_windows_have_12n_payments_and_no_pending(market):
    prices, fx = market
    runs = run_all(prices, fx, horizons=(1,), modes=("dca",), last_end="2019-03-15")
    assert (runs["payments"] == 12).all()
    assert (runs["invested"] == 12 * AMOUNTS["dca"]).all()
    assert (runs["pending_end"] == 0).all()  # 每季匯款：第 12 次付款當天匯完


def test_parallel_same_as_single(market):
    prices, fx = market
    kw = dict(horizons=(1,), modes=("lump",), last_end="2019-03-15")
    single = run_all(prices, fx, workers=1, **kw)
    multi = run_all(prices, fx, workers=2, **kw)
    pd.testing.assert_frame_equal(single, multi)
