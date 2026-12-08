"""src/metrics/returns.py 的單元測試，全部用可以手算的小資料。"""

import pandas as pd
import pytest

from src.metrics.returns import annualize, compute_twd_returns


def series(mapping, name):
    s = pd.Series(mapping, name=name, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s


def test_hand_calculated_example():
    # 美元價格 100 → 110（+10%），匯率 30 → 31.5（+5%）
    # 台幣價格 3000 → 3465，台幣報酬 = 1.10 × 1.05 − 1 = 15.5%（不是相加的 15%）
    price = series({"2024-01-02": 100.0, "2024-01-03": 110.0}, "adj_close")
    fx = series({"2024-01-02": 30.0, "2024-01-03": 31.5}, "usd_twd")

    day2 = compute_twd_returns(price, fx).daily.loc["2024-01-03"]

    assert day2["r_usd"] == pytest.approx(0.10)
    assert day2["r_fx"] == pytest.approx(0.05)
    assert day2["price_twd"] == pytest.approx(3465.0)
    assert day2["r_twd"] == pytest.approx(0.155)
    assert day2["fx_effect"] == pytest.approx(0.055)  # 5% 匯率 + 0.5% 交叉項


def test_cumulative_returns_over_three_days():
    # 美元：100 → 110 → 99（+10% 再 −10%，累積 −1%）
    # 匯率：30 → 31.5 → 33（累積 +10%）
    # 台幣：3000 → 3465 → 3267，累積 = 0.99 × 1.10 − 1 = 8.9%
    price = series({"2024-01-02": 100.0, "2024-01-03": 110.0, "2024-01-04": 99.0}, "adj_close")
    fx = series({"2024-01-02": 30.0, "2024-01-03": 31.5, "2024-01-04": 33.0}, "usd_twd")

    df = compute_twd_returns(price, fx).daily

    assert df["cum_usd"].iloc[0] == 0.0
    assert df["cum_usd"].iloc[-1] == pytest.approx(-0.01)
    assert df["cum_fx"].iloc[-1] == pytest.approx(0.10)
    assert df["cum_twd"].iloc[-1] == pytest.approx(0.089)
    assert df["cum_fx_effect"].iloc[-1] == pytest.approx(0.099)


def test_compound_identity_holds_every_day():
    price = series({"2024-01-02": 100.0, "2024-01-03": 103.0, "2024-01-04": 97.5, "2024-01-05": 101.2}, "p")
    fx = series({"2024-01-02": 31.0, "2024-01-03": 30.7, "2024-01-04": 31.4, "2024-01-05": 31.1}, "usd_twd")

    df = compute_twd_returns(price, fx).daily.dropna(subset=["r_twd"])

    expected = (1 + df["r_usd"]) * (1 + df["r_fx"]) - 1
    pd.testing.assert_series_equal(df["r_twd"], expected, check_names=False)


def test_missing_fx_dates_are_reported_not_silently_dropped():
    # 匯率只到 1/3，1/12、1/15 超過 7 天沒有匯率 → 排除並回報
    price = series(
        {"2024-01-02": 100.0, "2024-01-03": 110.0, "2024-01-12": 120.0, "2024-01-15": 121.0},
        "adj_close",
    )
    fx = series({"2024-01-02": 30.0, "2024-01-03": 31.5}, "usd_twd")

    result = compute_twd_returns(price, fx)

    assert result.n_excluded == 2
    assert list(result.excluded_dates) == [pd.Timestamp("2024-01-12"), pd.Timestamp("2024-01-15")]
    assert result.summary()["n_excluded"] == 2
    assert result.daily.index[-1] == pd.Timestamp("2024-01-03")


def test_gap_in_middle_does_not_lose_price_change():
    # 中間有一天被排除，下一天的報酬會涵蓋整段，累積報酬仍等於期末/期初 − 1
    price = series({"2024-01-02": 100.0, "2024-01-20": 105.0, "2024-01-22": 120.0}, "adj_close")
    fx = series({"2024-01-02": 30.0, "2024-01-22": 30.0}, "usd_twd")  # 1/20 距 1/2 超過 7 天

    result = compute_twd_returns(price, fx)

    assert result.n_excluded == 1
    assert result.daily.loc["2024-01-22", "r_usd"] == pytest.approx(0.20)
    assert result.daily["cum_usd"].iloc[-1] == pytest.approx(0.20)


def test_too_little_data_raises():
    price = series({"2024-01-02": 100.0}, "adj_close")
    fx = series({"2024-01-02": 30.0}, "usd_twd")
    with pytest.raises(ValueError):
        compute_twd_returns(price, fx)


def test_annualize():
    # 剛好兩年（730.5 天）累積 +21% → 年化 10%
    start = pd.Timestamp("2020-01-01")
    end = start + pd.Timedelta(days=730.5)
    assert annualize(0.21, start, end) == pytest.approx(0.10)
