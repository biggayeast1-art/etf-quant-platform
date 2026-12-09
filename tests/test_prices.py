"""src/data/prices.py 的單元測試。

全部用手做的小資料，不連網路，所以測試快又穩定。
"""

import pandas as pd
import pytest

from src.data import prices


def make_raw(dates, adj_close, tz="America/New_York"):
    """模擬 yfinance 回傳的原始格式（英文大寫欄位、帶時區的日期）。"""
    n = len(dates)
    index = pd.DatetimeIndex(pd.to_datetime(dates)).tz_localize(tz)
    return pd.DataFrame(
        {
            "Open": [100.0] * n,
            "High": [101.0] * n,
            "Low": [99.0] * n,
            "Close": [100.0] * n,
            "Adj Close": adj_close,
            "Volume": [1000] * n,
            "Dividends": [0.0] * n,
            "Stock Splits": [0.0] * n,
        },
        index=index,
    )


def test_clean_renames_columns_and_removes_timezone():
    raw = make_raw(["2024-01-02", "2024-01-03"], [95.0, 96.0])
    df = prices.clean_prices(raw)

    assert list(df.columns) == prices.REQUIRED_COLUMNS
    assert df.index.tz is None
    assert df.index.name == "date"
    assert df.index[0] == pd.Timestamp("2024-01-02")


def test_clean_sorts_dedupes_and_drops_missing_adj_close():
    # 亂序、重複日期、缺值
    raw = make_raw(
        ["2024-01-04", "2024-01-02", "2024-01-03", "2024-01-03"],
        [97.0, 95.0, 96.0, 96.5],
    )
    raw.iloc[0, raw.columns.get_loc("Adj Close")] = None  # 01-04 沒有還原價

    df = prices.clean_prices(raw)

    assert list(df.index) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]
    assert df.loc["2024-01-03", "adj_close"] == 96.5  # 重複日期保留最後一筆


def test_clean_rejects_missing_column():
    raw = make_raw(["2024-01-02"], [95.0]).drop(columns=["Adj Close"])
    with pytest.raises(ValueError, match="adj_close"):
        prices.clean_prices(raw)


def test_clean_rejects_non_positive_price():
    raw = make_raw(["2024-01-02", "2024-01-03"], [95.0, 0.0])
    with pytest.raises(ValueError):
        prices.clean_prices(raw)


def test_save_and_load_roundtrip(tmp_path):
    df = prices.clean_prices(make_raw(["2024-01-02", "2024-01-03"], [95.0, 96.0]))
    path = prices.save_prices(df, "spy", data_dir=tmp_path)

    assert path.name == "SPY.csv"  # 代號統一大寫
    loaded = prices.load_prices("SPY", data_dir=tmp_path)
    pd.testing.assert_frame_equal(loaded, df, check_dtype=False, check_freq=False)


def test_get_prices_caches_full_history_even_for_short_request(tmp_path, monkeypatch):
    # 第一次只要求 2024 年以後：下載與快取仍要是完整歷史，回傳時才切片，
    # 否則之後要長期資料時會被誤判為「資料不足」
    calls = []

    def fake_fetch(ticker, start, end=None):
        calls.append((start, end))
        return prices.clean_prices(make_raw(["2010-01-04", "2024-01-02", "2024-01-03"], [50.0, 95.0, 96.0]))

    monkeypatch.setattr(prices, "fetch_prices", fake_fetch)

    short = prices.get_prices("SPY", start="2024-01-01", data_dir=tmp_path)
    assert calls == [(prices.DEFAULT_START, None)]
    assert list(short["adj_close"]) == [95.0, 96.0]
    assert prices.load_prices("SPY", data_dir=tmp_path).index[0] == pd.Timestamp("2010-01-04")


def test_get_prices_uses_cache_instead_of_downloading(tmp_path, monkeypatch):
    df = prices.clean_prices(make_raw(["2024-01-02", "2024-01-03", "2024-01-04"], [95.0, 96.0, 97.0]))
    prices.save_prices(df, "SPY", data_dir=tmp_path)

    def fail_fetch(*args, **kwargs):
        raise AssertionError("有快取時不應該上網下載")

    monkeypatch.setattr(prices, "fetch_prices", fail_fetch)

    # end 不包含當天：只回傳 01-02、01-03
    result = prices.get_prices("SPY", start="2024-01-02", end="2024-01-04", data_dir=tmp_path)
    assert list(result["adj_close"]) == [95.0, 96.0]
