"""3-2 途徑資料的清理規則。合成資料測規則本身；本地有真實資料時再鎖定已知的異常（資料不進 Git，沒有就跳過）。"""

from pathlib import Path

import pandas as pd
import pytest

from src.routes.data import clean_route_prices, common_start, trim_pre_listing


def prices(dates, close, volume):
    idx = pd.to_datetime(dates)
    return pd.DataFrame({"open": close, "high": close, "low": close, "close": close, "adj_close": close,
                         "volume": volume, "dividends": 0.0, "stock_splits": 0.0}, index=idx)


def test_trim_pre_listing_drops_zero_volume_head_only():
    df = prices(["2015-12-10", "2015-12-11", "2015-12-14", "2015-12-15", "2015-12-16"],
                [20.0, 20.0, 19.8, 19.9, 19.9], [0, 0, 5000, 0, 300])
    out = trim_pre_listing(df)
    assert out.index[0] == pd.Timestamp("2015-12-14")
    assert len(out) == 3  # 掛牌後的成交量 0 日（12-15）保留：那是真實的交易日，只是沒人成交


def test_trim_pre_listing_rejects_no_volume():
    with pytest.raises(ValueError):
        trim_pre_listing(prices(["2020-01-02"], [1.0], [0]))


def test_cspx_starts_2015_and_others_untouched():
    df = prices(["2014-12-31", "2015-01-02"], [100.0, 101.0], [10, 10])
    assert clean_route_prices("CSPX.L", df).index.tolist() == [pd.Timestamp("2015-01-02")]
    pd.testing.assert_frame_equal(clean_route_prices("VOO", df), df)


def test_common_start_is_latest_first_date():
    a = prices(["2015-01-02", "2015-12-14"], [1.0, 1.0], [1, 1])
    b = prices(["2015-12-14"], [1.0], [1])
    assert common_start({"a": a, "b": b}) == pd.Timestamp("2015-12-14")


REAL = all(Path(f"data/prices/{t}.csv").exists() for t in ["00646.TW", "CSPX.L", "VOO"])


@pytest.mark.skipif(not REAL, reason="需要本地價格資料")
def test_known_facts_of_real_data():
    from src.data.prices import load_prices

    raw_00646 = load_prices("00646.TW")
    t2 = clean_route_prices("00646.TW", raw_00646)
    assert t2.index[0] == pd.Timestamp("2015-12-14")  # 掛牌首日
    pre = raw_00646.loc[raw_00646.index < t2.index[0]]
    # 被丟掉的是掛牌前 8 天：成交量 0，價格在發行價 20 元附近（應是募集期間的淨值，不是成交價）
    assert len(pre) == 8 and (pre["volume"] == 0).all() and pre["close"].between(19.5, 20.1).all()
    assert (t2["dividends"] == 0).all()  # 00646 不配息
    # 2025-04 清明連假後補跌、隨後反彈：是真實行情，不是資料錯誤，不可被當成異常刪掉
    r = t2["close"].pct_change()
    assert r.loc["2025-04-07"] == pytest.approx(-0.126, abs=0.002)
    assert r.loc["2025-04-10"] == pytest.approx(0.104, abs=0.002)

    t3 = clean_route_prices("CSPX.L", load_prices("CSPX.L"))
    assert t3.index[0] >= pd.Timestamp("2015-01-01")
    assert (t3["dividends"] == 0).all()  # 累積型，不配息
    # 2015 年後開盤價落在當日高低之外的日子很少（所以只用收盤價成交）
    bad_open = (t3["open"] > t3["high"] * 1.0001) | (t3["open"] < t3["low"] * 0.9999)
    assert bad_open.sum() <= 5

    voo = load_prices("VOO")
    assert voo.loc["2013-10-24", "stock_splits"] == 0.5  # Yahoo 的錯誤分割，引擎不讀這欄（見 market.py）
    assert (voo["dividends"] > 0).sum() >= 60
