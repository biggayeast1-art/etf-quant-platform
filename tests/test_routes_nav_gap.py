"""00646 差距拆解（src/routes/nav_gap.py）與淨值資料（src/data/nav.py）。手算小資料 + 本地真實資料的事實。"""

import math
from pathlib import Path

import pandas as pd
import pytest

from src.data.nav import parse_nav
from src.routes.nav_gap import decompose, log_rate, total_return_index

D = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07"])


def test_log_rate():
    assert log_rate(100, 100 * math.e, 2.0) == pytest.approx(0.5)


def test_total_return_index_hand_example():
    """收盤 10 → 10 → 9.5（除息 1 元、扣 30%）→ 10。
    第 3 天：(9.5 + 0.7) / 10 = 1.02；第 4 天：10 / 9.5。"""
    close = pd.Series([10.0, 10.0, 9.5, 10.0], index=D)
    div = pd.Series([0.0, 0.0, 1.0, 0.0], index=D)
    tri = total_return_index(close, div, 0.30)
    assert tri.tolist() == pytest.approx([1.0, 1.0, 1.02, 1.02 * 10 / 9.5])


def test_parse_nav():
    records = [
        {"UPDATE_T": "2020-01-03T00:00:00", "NOW_NAV": 20.1, "NOW_PRICE": 20.0, "OS_UNIT": 1000.0},
        {"UPDATE_T": "2020-01-02T00:00:00", "NOW_NAV": 20.0, "NOW_PRICE": 20.2, "OS_UNIT": 1000.0},
    ]
    df = parse_nav(records)
    assert df.index.tolist() == [pd.Timestamp("2020-01-02"), pd.Timestamp("2020-01-03")]  # 依日期排序
    assert df.loc["2020-01-02", "price"] / df.loc["2020-01-02", "nav"] - 1 == pytest.approx(0.01)
    with pytest.raises(ValueError):
        parse_nav([])


def test_decompose_parts_sum_and_premium_formula():
    """三段相加 = 總差距；溢折價段 = [ln(1 + 期初溢價) − ln(1 + 期末溢價)] ÷ 年數。"""
    days = pd.bdate_range("2020-01-01", "2022-01-03")
    n = len(days)
    growth = pd.Series([1.0005 ** i for i in range(n)], index=days)
    nav = pd.DataFrame({"nav": 20 * growth, "price": 20 * growth}, index=days)
    nav.iloc[0, 1] = nav.iloc[0, 0] * 0.99  # 期初折價 1%
    nav.iloc[-1, 1] = nav.iloc[-1, 0] * 1.02  # 期末溢價 2%
    cspx = 100 * growth * pd.Series([1.0001 ** i for i in range(n)], index=days)
    voo = pd.DataFrame({"close": 300 * growth, "dividends": 0.0}, index=days)
    fx = pd.Series(30.0, index=pd.date_range("2019-12-25", "2022-01-10"))
    d = decompose(nav, cspx, voo, fx, str(days[0].date()), str(days[-1].date()))
    assert d["gap_cspx_vs_voo"] + d["gap_fund_drag"] + d["gap_premium"] == pytest.approx(d["gap_total"], abs=1e-15)
    assert d["gap_premium"] == pytest.approx((math.log(0.99) - math.log(1.02)) / d["years"])
    assert d["gap_fund_drag"] == pytest.approx(0.0, abs=1e-12)  # VOO 與 00646 淨值同樣成長 → 基金沒有落後
    assert d["gap_cspx_vs_voo"] == pytest.approx(math.log(1.0001 ** (n - 1)) / d["years"])
    assert d["premium_start"] == pytest.approx(-0.01) and d["premium_end"] == pytest.approx(0.02)


REAL = Path("data/nav/00646.csv").exists() and Path("data/prices/VOO.csv").exists()


@pytest.mark.skipif(not REAL, reason="需要本地淨值與價格資料")
def test_real_data_timing_facts():
    """鎖定拆解所依據的事實：00646 T 日淨值跟美國 T 日收盤同步；T 日市價主要反映美國 T−1 日；官網市價 = Yahoo 收盤。"""
    from src.data.nav import get_nav
    from src.data.prices import load_prices

    nav = get_nav()
    voo = load_prices("VOO")["close"].pct_change()
    r_nav, r_price = nav["nav"].pct_change(), nav["price"].pct_change()
    same_day = pd.concat([r_nav, voo], axis=1, join="inner").dropna().corr().iloc[0, 1]
    prev_us = voo.copy()
    prev_us.index = prev_us.index + pd.Timedelta(days=1)  # 美國 T−1 日的報酬放到 T 日（週一對週五的部分略過）
    price_prev = pd.concat([r_price, prev_us], axis=1, join="inner").dropna().corr().iloc[0, 1]
    assert same_day > 0.9
    assert price_prev > 0.6
    yahoo = load_prices("00646.TW")["close"]
    both = pd.concat([nav["price"], yahoo], axis=1, join="inner").dropna()
    assert ((both.iloc[:, 0] - both.iloc[:, 1]).abs() <= 0.006).mean() > 0.99
    assert nav.index[0] == pd.Timestamp("2015-12-14")
