"""首頁數字（src/web/home.py）：小資料手算，並確認目前 results/ranges 的值與設計圖一致。"""

import pandas as pd
import pytest

from src.web.home import estate_sentence, fmt_pp, gap_bars, load_ten_year_gaps, ten_year_gaps


def small_results():
    gaps = pd.DataFrame({
        "years": [10, 10, 5], "mode": ["dca", "lump", "dca"],
        "route2_minus_route1_median": [-0.62, -0.9, -1.0],
        "route3_minus_route1_median": [-0.385, 0.3, -2.0],
        "route1_best_minus_worst": [17.6, 17.5, 36.0],
    })
    summary = pd.DataFrame({
        "years": [10, 10, 10], "mode": ["dca", "dca", "lump"], "route": ["route1", "route2", "route1"],
        "starts": [202, 202, 202],
    })
    return gaps, summary


def test_ten_year_gaps_picks_dca_route1_and_abs_medians():
    g = ten_year_gaps(*small_results())
    assert (g.years, g.starts, g.timing_pp) == (10, 202, 17.6)
    assert g.route2_pp == pytest.approx(0.62) and g.route3_pp == pytest.approx(0.385)  # 中位數取絕對值
    assert g.route_range() == (pytest.approx(0.385), pytest.approx(0.62))


def test_ten_year_gaps_missing_horizon_raises():
    gaps, summary = small_results()
    with pytest.raises(ValueError):
        ten_year_gaps(gaps, summary, years=20)


def test_gap_bars_widths_share_one_scale():
    bars = gap_bars(ten_year_gaps(*small_results()))
    assert [b.label for b in bars] == ["最好與最差的開始時間", "台股 00646 和複委託 VOO", "海外券商 CSPX 和複委託 VOO"]
    assert [b.kind for b in bars] == ["timing", "route", "route"]
    assert bars[0].width_pct == 100
    assert bars[1].width_pct == pytest.approx(100 * 0.62 / 17.6)   # 3.52%
    assert bars[2].width_pct == pytest.approx(100 * 0.385 / 17.6)  # 2.19%
    assert [b.text for b in bars] == ["17.6", "0.6", "0.4"]


def test_fmt_pp_rounds_to_one_decimal():
    assert fmt_pp(17.596) == "17.6" and fmt_pp(0.385) == "0.4" and fmt_pp(0.62) == "0.6"


def test_published_results_match_design():
    """目前 results/ranges 的值就是設計圖上的 17.6／0.6／0.4、202 個起點（資料更新後這個測試要跟著檢查）。"""
    g = load_ten_year_gaps()
    assert g.starts == 202
    assert [b.text for b in gap_bars(g)] == ["17.6", "0.6", "0.4"]
    assert [round(b.width_pct, 1) for b in gap_bars(g)] == [100.0, 3.5, 2.2]


def test_estate_sentence_names_start_and_rounds_years():
    """首頁不需要小數點：8.42 年 → 8 年；開始時間 2015-12 寫成「2015 年底」。"""
    assert estate_sentence() == "以 2015 年底開始計算，每月投入 1 萬元，大約 8 年就會超過。"
