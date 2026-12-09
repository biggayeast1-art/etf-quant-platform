"""src/metrics/performance.py 的單元測試，全部用可以手算的小資料。"""

import math

import pandas as pd
import pytest

from src.metrics.performance import (
    annualized_return,
    annualized_volatility,
    max_drawdown,
    summarize,
)
from src.metrics.returns import compute_twd_returns


def values(prices, start="2024-01-01"):
    """把價格清單變成每天一筆的價值序列。"""
    return pd.Series(prices, index=pd.date_range(start, periods=len(prices), freq="D"), dtype=float)


# ---------- 年化報酬 ----------

def test_annualized_return_two_years():
    # 100 → 121，剛好兩年（730.5 天）→ 每年 10%：1.1 × 1.1 = 1.21
    start = pd.Timestamp("2020-01-01")
    s = pd.Series([100.0, 121.0], index=[start, start + pd.Timedelta(days=730.5)])
    assert annualized_return(s) == pytest.approx(0.10)


# ---------- 年化波動 ----------

def test_annualized_volatility_hand_calculated():
    # 100 → 110 → 99：日報酬 +10%、−10%，平均 0
    # 樣本標準差 = √[(0.1² + 0.1²) / (2 − 1)] = 0.1 × √2
    # 年化 = 0.1 × √2 × √252 = 0.1 × √504 ≈ 2.2450
    v = values([100.0, 110.0, 99.0])
    assert annualized_volatility(v) == pytest.approx(0.1 * math.sqrt(504))


def test_constant_return_has_zero_volatility():
    v = values([100.0, 101.0, 102.01, 103.0301])  # 每天都是 +1%
    assert annualized_volatility(v) == pytest.approx(0.0, abs=1e-12)


def test_volatility_needs_two_returns():
    with pytest.raises(ValueError):
        annualized_volatility(values([100.0, 110.0]))


# ---------- 最大回撤 ----------

def test_max_drawdown_picks_largest_drop_and_its_dates():
    # 100 → 120 → 90 → 130 → 104
    # 第一段：120 → 90 = −25%；第二段：130 → 104 = −20%
    # 最大回撤是 −25%，高點 1/2（120），低點 1/3（90）
    v = values([100.0, 120.0, 90.0, 130.0, 104.0])
    dd = max_drawdown(v)
    assert dd.max_drawdown == pytest.approx(-0.25)
    assert dd.peak_date == pd.Timestamp("2024-01-02")
    assert dd.trough_date == pd.Timestamp("2024-01-03")


def test_max_drawdown_drop_from_first_day():
    # 一開始就是最高點：100 → 80 → 90，回撤 −20%
    dd = max_drawdown(values([100.0, 80.0, 90.0]))
    assert dd.max_drawdown == pytest.approx(-0.20)
    assert dd.peak_date == pd.Timestamp("2024-01-01")
    assert dd.trough_date == pd.Timestamp("2024-01-02")


def test_max_drawdown_peak_is_first_day_the_high_was_reached():
    # 100 → 120 → 120 → 90：高點 120 出現兩次，取第一次（1/2）
    dd = max_drawdown(values([100.0, 120.0, 120.0, 90.0]))
    assert dd.max_drawdown == pytest.approx(-0.25)
    assert dd.peak_date == pd.Timestamp("2024-01-02")
    assert dd.trough_date == pd.Timestamp("2024-01-04")


def test_summarize_when_never_falls():
    # 從沒跌過：回撤 0、日期空白，而且表格的數字欄位仍是數字型態
    idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    table = summarize(compute_twd_returns(pd.Series([100.0, 101.0, 102.0], index=idx),
                                          pd.Series([30.0, 30.0, 30.0], index=idx)))
    assert (table["max_drawdown"] == 0).all()
    assert table["mdd_peak"].isna().all()
    assert table["annual_volatility"].dtype == float


def test_max_drawdown_never_falls():
    dd = max_drawdown(values([100.0, 100.0, 105.0]))
    assert dd.max_drawdown == 0.0
    assert dd.peak_date is None and dd.trough_date is None


def test_rejects_non_positive_values():
    with pytest.raises(ValueError):
        max_drawdown(values([100.0, 0.0, 50.0]))


# ---------- 美元與新台幣 ----------

def test_summarize_usd_and_twd():
    # 美元：100 → 110 → 88（先 +10% 再 −20%）
    # 匯率：30 → 30 → 33（第三天美元升值 10%）
    # 新台幣價格：3000 → 3300 → 2904
    #   美元最大回撤 = 88 / 110 − 1 = −20%
    #   新台幣最大回撤 = 2904 / 3300 − 1 = −12%（匯率緩衝了跌幅）
    idx = pd.to_datetime(["2024-01-02", "2024-01-03", "2024-01-04"])
    price = pd.Series([100.0, 110.0, 88.0], index=idx)
    fx = pd.Series([30.0, 30.0, 33.0], index=idx)

    table = summarize(compute_twd_returns(price, fx))

    assert table.loc["USD", "max_drawdown"] == pytest.approx(-0.20)
    assert table.loc["TWD", "max_drawdown"] == pytest.approx(-0.12)
    assert table.loc["TWD", "mdd_peak"] == pd.Timestamp("2024-01-03")
    assert table.loc["TWD", "mdd_trough"] == pd.Timestamp("2024-01-04")
    # 新台幣日報酬：+10%、−12% → 樣本標準差 = |0.10 − (−0.12)| / √2
    assert table.loc["TWD", "annual_volatility"] == pytest.approx(0.22 / math.sqrt(2) * math.sqrt(252))
