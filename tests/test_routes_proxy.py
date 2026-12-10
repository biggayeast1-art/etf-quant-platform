"""代理序列（src/routes/proxy.py）：用手算得出答案的小資料驗證。"""

import math

import numpy as np
import pandas as pd
import pytest

from src.routes.nav_gap import total_return_index
from src.routes.proxy import (
    ROUTE2_FUND_DRAG, SPY_TER, VOO_TER, accumulating, fee_adjusted, growth_factor, proxy_prices, to_twd, tracking,
    validation_table,
)


def frame(dates, close, open_=None, dividends=None) -> pd.DataFrame:
    idx = pd.DatetimeIndex(pd.to_datetime(dates))
    return pd.DataFrame({
        "open": open_ if open_ is not None else close,
        "close": close,
        "dividends": dividends if dividends is not None else [0.0] * len(close),
    }, index=idx, dtype=float)


def test_growth_factor_uses_calendar_days():
    idx = pd.DatetimeIndex(["2000-01-01", "2000-01-02", "2001-01-01"])  # 0、1、366 天
    f = growth_factor(idx, 0.01)
    assert f[0] == 1.0
    assert f[1] == pytest.approx(math.exp(0.01 / 365.25))
    assert f[2] == pytest.approx(math.exp(0.01 * 366 / 365.25))


def test_fee_adjusted_adds_gap_to_total_return_and_keeps_yield():
    # 第二天配息 2、收盤 100 → 扣 30% 的含息報酬 = (100 + 1.4) ÷ 100 = 1.014
    df = frame(["2000-01-03", "2001-01-02"], [100.0, 100.0], dividends=[0.0, 2.0])
    out = fee_adjusted(df, 0.01)
    days = 365
    f = math.exp(0.01 * days / 365.25)
    assert out["close"].tolist() == pytest.approx([100.0, 100.0 * f])
    assert out["dividends"].iloc[1] / out["close"].iloc[1] == pytest.approx(0.02)  # 殖利率不變
    tr = total_return_index(out["close"], out["dividends"], 0.30)
    assert math.log(tr.iloc[-1]) == pytest.approx(math.log(1.014) + 0.01 * days / 365.25)


def test_accumulating_reinvests_after_tax_dividend_at_close():
    # 收盤 100 → 102（配息 2，扣 15% 剩 1.7）→ 99
    df = frame(["2020-01-02", "2020-01-03", "2020-01-06"], [100.0, 102.0, 99.0],
               open_=[99.0, 101.0, 100.0], dividends=[0.0, 2.0, 0.0])
    out = accumulating(df, 0.15, 0.0)
    day1 = 100 * (102 + 1.7) / 100  # 103.7
    day2 = day1 * 99 / 102
    assert out["close"].tolist() == pytest.approx([100.0, day1, day2])
    assert out["open"].tolist() == pytest.approx([99.0, day1 * 101 / 102, day2 * 100 / 99])
    assert (out["dividends"] == 0).all()


def test_accumulating_tax_rate_matters_only_on_dividend_days():
    df = frame(["2020-01-02", "2020-01-03"], [100.0, 100.0], dividends=[0.0, 2.0])
    low, high = accumulating(df, 0.15, 0.0), accumulating(df, 0.30, 0.0)
    assert low["close"].iloc[-1] / high["close"].iloc[-1] == pytest.approx(101.7 / 101.4)


def test_to_twd_uses_same_or_previous_fx():
    df = frame(["2020-01-02", "2020-01-03", "2020-01-06"], [10.0, 11.0, 12.0])
    fx = pd.Series([30.0, 31.0], index=pd.to_datetime(["2020-01-02", "2020-01-03"]))  # 01-06 沒有匯率 → 用 01-03
    out = to_twd(df, fx)
    assert out["close"].tolist() == pytest.approx([300.0, 341.0, 372.0])
    with pytest.raises(ValueError):
        to_twd(frame(["2019-12-01", "2020-01-02"], [1.0, 1.0]), fx)  # 匯率資料開始之前


def test_proxy_prices_route_relations():
    dates = ["2020-01-02", "2020-01-03", "2021-01-04"]
    spy = frame(dates, [100.0, 100.0, 100.0], dividends=[0.0, 2.0, 0.0])
    fx = pd.Series([30.0, 30.0, 28.0], index=pd.to_datetime(dates))
    px = proxy_prices(spy, fx)
    assert set(px) == {"VOO", "CSPX.L", "00646.TW"}
    t = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days / 365.25
    # 途徑 1：仍配息（交給引擎扣 30%）
    assert px["VOO"]["dividends"].iloc[1] > 0
    # 途徑 3：股息扣 15% 再投入
    assert px["CSPX.L"]["close"].iloc[-1] == pytest.approx(101.7 * math.exp((SPY_TER - 0.0007) * t))
    # 途徑 2：扣 30% 再投入、再扣基金落後，乘上匯率
    gap = SPY_TER - VOO_TER - ROUTE2_FUND_DRAG
    assert px["00646.TW"]["close"].iloc[0] == pytest.approx(3000.0)
    assert px["00646.TW"]["close"].iloc[-1] == pytest.approx(101.4 * math.exp(gap * t) * 28.0)


def test_tracking_constant_drift():
    # 代理序列固定 100；實際每年少 1%（連續複利）→ 代理高估 0.01，每個完整年度差約 0.01，追蹤誤差幾乎為 0
    idx = pd.bdate_range("2015-01-01", "2018-12-31")
    proxy = pd.Series(100.0, index=idx)
    actual = pd.Series(100.0 * np.exp(-0.01 * (idx - idx[0]).days / 365.25), index=idx)
    r = tracking(proxy, actual, "2015-01-01", "2018-12-31")
    assert r["annual_gap"] == pytest.approx(0.01)
    assert r["n_years"] == 3  # 2016、2017、2018（2015 年的報酬沒有前一年底）
    assert r["year_min"] == pytest.approx(0.01, abs=1e-4)
    assert r["year_max"] == pytest.approx(0.01, abs=1e-4)
    assert r["tracking_error"] < 5e-4  # 只剩月份天數不同（28～31 天）造成的微小差異


def test_tracking_one_month_bump_shows_in_tracking_error_not_gap():
    # 實際序列只在 2016-06 多 2%，7 月回來：年化差距 0，但月報酬差距 +0.02、−0.02
    idx = pd.bdate_range("2016-01-01", "2016-12-31")
    proxy = pd.Series(100.0, index=idx)
    actual = proxy.copy()
    actual[(idx.month == 6)] = 100.0 * math.exp(0.02)
    r = tracking(proxy, actual, "2016-01-01", "2016-12-31")
    assert r["annual_gap"] == pytest.approx(0.0)
    diffs = np.array([0.0] * 4 + [-0.02, 0.02] + [0.0] * 5)  # 11 個月報酬差距（代理 − 實際）
    assert r["tracking_error"] == pytest.approx(diffs.std(ddof=1) * math.sqrt(12))


def test_validation_table_zero_when_actual_equals_proxy():
    idx = pd.bdate_range("2014-01-01", "2017-12-31")
    rng = np.random.default_rng(0)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx))))
    divs = np.where(idx.is_quarter_end, 0.5, 0.0)
    spy = pd.DataFrame({"open": close, "close": close, "dividends": divs}, index=idx)
    fx = pd.Series(30 + np.cumsum(rng.normal(0, 0.02, len(idx))), index=idx)
    px = proxy_prices(spy, fx)
    nav = pd.DataFrame({"nav": px["00646.TW"]["close"], "price": px["00646.TW"]["close"]})
    table = validation_table(spy, {"VOO": px["VOO"], "CSPX.L": px["CSPX.L"]}, nav, fx, "2017-12-31")
    assert table["annual_gap"].abs().max() < 1e-12
    assert table["tracking_error"].abs().max() < 1e-12


def test_backtest_check_zero_when_proxy_is_actual():
    from src.routes.proxy import backtest_check

    idx = pd.bdate_range("2019-12-02", "2021-06-30")
    rng = np.random.default_rng(1)
    close = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, len(idx))))
    spy = pd.DataFrame({"open": close, "close": close, "dividends": np.where(idx.is_quarter_end, 0.5, 0.0)},
                       index=idx)
    fx = pd.Series(30.0, index=idx)
    px = proxy_prices(spy, fx)
    table = backtest_check(px, px, fx, "2020-01-02", "2021-06-30")
    assert len(table) == 6  # 單筆、定期定額 × 三條途徑
    assert table["代理 − 實際（pp）"].abs().max() < 1e-9
    assert table["XIRR（實際）"].notna().all()
