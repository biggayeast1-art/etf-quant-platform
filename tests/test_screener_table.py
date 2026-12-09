"""src/screener/table.py 的單元測試，全部用手做的小資料，不連網路。"""

import pandas as pd
import pytest

from src.screener.table import (
    ascending_for,
    common_window,
    compute_screener_table,
    currency_view,
    filter_and_sort,
)


def daily(start, end, start_value=100.0, step=0.0):
    """每個工作日一筆的價格；step 為每天固定加多少。"""
    idx = pd.bdate_range(start, end)
    return pd.Series([start_value + step * i for i in range(len(idx))], index=idx, dtype=float)


def etf_list(*rows):
    return pd.DataFrame(rows, columns=["ticker", "name", "category"]).set_index("ticker")


FX = daily("2014-01-01", "2024-06-28", start_value=30.0)  # 匯率固定 30，資料到 2024-06-28


def test_common_window_end_is_limited_by_fx():
    prices = {"A": daily("2015-01-01", "2024-12-31"), "B": daily("2015-01-01", "2024-12-20")}
    target_start, start, end = common_window(prices, FX, years=3)
    assert end == pd.Timestamp("2024-06-28")  # 匯率最早結束
    assert target_start == start == pd.Timestamp("2021-06-28")


def test_one_stale_etf_does_not_drag_everyone_back():
    # STALE 的資料停在 2020（下市或沒更新）：不能讓所有 ETF 的期間都被拖到 2020，
    # 而是 STALE 自己被標示資料不足
    prices = {"A": daily("2015-01-01", "2024-06-28"), "STALE": daily("2015-01-01", "2020-03-31")}
    result = compute_screener_table(prices, FX, etf_list(("A", "A", "x"), ("STALE", "S", "x")), years=3)

    assert result.end == pd.Timestamp("2024-06-28")
    assert bool(result.table.loc["A", "sufficient"]) is True
    assert bool(result.table.loc["STALE", "sufficient"]) is False
    assert "只到 2020-03-31" in result.table.loc["STALE", "note"]


def test_weekend_target_start_does_not_misflag_monday_listing():
    # 結束日 2024-06-26（週三）→ 目標起始日 2021-06-26 是週六，第一個交易日是 06-28（週一）
    # NEW 剛好 06-28 上市，和 OLD 起點相同 → 應該算資料足夠
    fx = daily("2014-01-01", "2024-06-26", start_value=30.0)
    prices = {"OLD": daily("2015-01-01", "2024-06-26"), "NEW": daily("2021-06-28", "2024-06-26")}
    result = compute_screener_table(prices, fx, etf_list(("OLD", "O", "x"), ("NEW", "N", "x")), years=3)

    assert result.target_start == pd.Timestamp("2021-06-26")
    assert result.start == pd.Timestamp("2021-06-28")
    assert bool(result.table.loc["NEW", "sufficient"]) is True
    assert result.table.loc["NEW", "window_start"] == result.table.loc["OLD", "window_start"]


def test_all_insufficient_keeps_numeric_dtypes():
    prices = {"NEW": daily("2023-01-02", "2024-06-28")}
    view = currency_view(compute_screener_table(prices, FX, etf_list(("NEW", "N", "x")), years=3).table, "USD")
    assert view["annual_return"].dtype == float
    assert pd.api.types.is_datetime64_any_dtype(view["mdd_peak"])


def test_short_history_is_flagged_not_silently_shortened():
    # LONG 從 2015 開始；SHORT 2023 才上市，3 年期間不夠 → 標示資料不足、指標留空
    prices = {"LONG": daily("2015-01-01", "2024-06-28"), "SHORT": daily("2023-01-02", "2024-06-28")}
    result = compute_screener_table(prices, FX, etf_list(("LONG", "L", "股票"), ("SHORT", "S", "股票")), years=3)
    t = result.table

    assert bool(t.loc["LONG", "sufficient"]) is True
    assert bool(t.loc["SHORT", "sufficient"]) is False
    assert "資料不足" in t.loc["SHORT", "note"]
    assert pd.isna(t.loc["SHORT", "usd_annual_return"])
    assert pd.isna(t.loc["SHORT", "twd_max_drawdown"])


def test_all_sufficient_etfs_share_the_same_window():
    # 兩檔上市日不同，但都早於目標起始日 → 起點、終點都要一樣
    prices = {"A": daily("2015-01-01", "2024-06-28"), "B": daily("2019-05-01", "2024-12-31")}
    t = compute_screener_table(prices, FX, etf_list(("A", "A", "x"), ("B", "B", "x")), years=3).table

    assert t.loc["A", "window_start"] == t.loc["B", "window_start"] == pd.Timestamp("2021-06-28")
    assert t.loc["A", "window_end"] == t.loc["B", "window_end"] == pd.Timestamp("2024-06-28")


def test_listed_exactly_on_target_start_is_sufficient():
    prices = {"A": daily("2021-06-28", "2024-06-28")}
    t = compute_screener_table(prices, FX, etf_list(("A", "A", "x")), years=3).table
    assert bool(t.loc["A", "sufficient"]) is True


def test_metrics_match_hand_calculation():
    # 價格只在期間內最後一天從 100 跳到 133.1；匯率固定 → 美元與新台幣指標相同
    # 3 年累積 +33.1% → 年化 10%（1.1³ = 1.331）。年數以日曆天換算：3 年 = 1096 天 / 365.25
    idx = pd.bdate_range("2021-06-28", "2024-06-28")
    price = pd.Series(100.0, index=idx)
    price.iloc[-1] = 133.1
    t = compute_screener_table({"A": price}, FX, etf_list(("A", "A", "x")), years=3).table

    years = (pd.Timestamp("2024-06-28") - pd.Timestamp("2021-06-28")) / pd.Timedelta(days=365.25)
    assert t.loc["A", "usd_annual_return"] == pytest.approx(1.331 ** (1 / years) - 1)
    assert t.loc["A", "twd_annual_return"] == pytest.approx(t.loc["A", "usd_annual_return"])
    assert t.loc["A", "usd_max_drawdown"] == 0.0


def test_twd_differs_from_usd_when_fx_moves():
    # 價格固定 100，美元在最後一天升值 10% → 美元報酬 0，新台幣累積 +10%
    idx = pd.bdate_range("2021-06-28", "2024-06-28")
    fx = pd.Series(30.0, index=idx)
    fx.iloc[-1] = 33.0
    t = compute_screener_table({"A": pd.Series(100.0, index=idx)}, fx, etf_list(("A", "A", "x")), years=3).table
    assert t.loc["A", "usd_annual_return"] == pytest.approx(0.0)
    assert t.loc["A", "twd_annual_return"] > 0


def test_missing_price_data_is_flagged():
    prices = {"A": daily("2015-01-01", "2024-06-28")}
    t = compute_screener_table(prices, FX, etf_list(("A", "A", "x"), ("B", "B", "x")), years=3).table
    assert t.loc["B", "note"] == "沒有價格資料"


def test_currency_view_and_filter_sort():
    prices = {
        "A": daily("2015-01-01", "2024-06-28", step=0.10),
        "B": daily("2015-01-01", "2024-06-28", step=0.05),
        "C": daily("2023-01-02", "2024-06-28", step=0.20),  # 資料不足
        "D": daily("2015-01-01", "2024-06-28", step=0.20),
    }
    lst = etf_list(("A", "A", "股票"), ("B", "B", "股票"), ("C", "C", "股票"), ("D", "D", "債券"))
    t = compute_screener_table(prices, FX, lst, years=3).table

    view = currency_view(t, "twd")
    assert "annual_return" in view.columns and "twd_annual_return" not in view.columns

    # 只看「股票」，報酬由高到低：A > B，資料不足的 C 排最後
    out = filter_and_sort(view, categories=["股票"], sort_by="annual_return", ascending=False)
    assert list(out.index) == ["A", "B", "C"]
    # 反向排序時，資料不足的 C 仍然在最後
    out = filter_and_sort(view, categories=["股票"], sort_by="annual_return", ascending=True)
    assert list(out.index) == ["B", "A", "C"]


def test_best_first_means_the_right_direction_for_each_metric():
    view = pd.DataFrame(
        {
            "annual_return": [0.05, 0.15, 0.10],
            "annual_volatility": [0.30, 0.10, 0.20],
            "max_drawdown": [-0.10, -0.40, -0.25],
            "category": ["x", "x", "x"],
        },
        index=["A", "B", "C"],
    )

    def order(column, best_first):
        return list(filter_and_sort(view, sort_by=column, ascending=ascending_for(column, best_first)).index)

    assert order("annual_return", best_first=True) == ["B", "C", "A"]      # 報酬高的在前
    assert order("annual_volatility", best_first=True) == ["B", "C", "A"]  # 波動低的在前
    assert order("max_drawdown", best_first=True) == ["A", "C", "B"]       # 跌得少（−10%）的在前
    assert order("max_drawdown", best_first=False) == ["B", "C", "A"]      # 跌最多（−40%）的在前


def test_text_columns_best_first_is_a_to_z():
    assert ascending_for("ticker", best_first=True) is True
    assert ascending_for("category", best_first=False) is False


def test_currency_view_rejects_unknown_currency():
    t = compute_screener_table({"A": daily("2015-01-01", "2024-06-28")}, FX, etf_list(("A", "A", "x")), years=3).table
    with pytest.raises(ValueError):
        currency_view(t, "JPY")
