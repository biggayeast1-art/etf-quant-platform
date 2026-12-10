"""投資規劃頁的資料整理（src/web/planning.py）：用手造的小表格驗證每一個顯示的字串與數字。"""

import math

import numpy as np
import pandas as pd
import pytest

from src.web.planning import (
    TIE_PP, amount_table, amount_text, breakeven_conclusion, breakeven_table, estate_warning_text, estate_warnings, horizon_table, load_planning, long_range_note, long_range_table, pct,
    pp, proxy_tables, range_text, ratio_data, ratio_message, ratio_table, short_range_table, short_range_xirr, wan,
    period_label, tie_note, winner, yield_table,
)


def test_formats():
    assert wan(127_000) == "12.7 萬"
    assert wan(12_345_678) == "1,234.6 萬"
    assert pct(0.1034) == "10.3%"
    assert pp(-0.618) == "-0.62" and pp(0.27) == "+0.27"
    assert wan(np.nan) == "" and pct(np.nan) == ""
    assert amount_text(0.0) == "最小金額就勝出"
    assert amount_text(math.inf) == "不會勝出"
    assert amount_text(61_766) == "NT$6.2 萬"


def test_range_text():
    assert range_text([61_766, 66_787, 60_939]) == "約 NT$6.1～6.7 萬"
    assert range_text([math.inf, math.inf]) == "不會勝出"
    assert range_text([0.0, 0.0, np.nan]) == "最小金額就勝出"
    assert range_text([0.0, 3_708, 3_448]) == "約 NT$0.3～0.4 萬；模擬在試算的最小金額就已勝出"
    assert range_text([math.inf, 100_000]) == "約 NT$10.0～10.0 萬；有的算法不會勝出"


def summary_rows() -> pd.DataFrame:
    base = dict(mode="dca", route="route1", invested=120_000.0, share_loss=0.24, starts=310, independent=26.75)
    short = dict(base, years=1, percentiles_shown=True, p10_wealth=110_000.0, p50_wealth=127_000.0,
                 p90_wealth=136_000.0, p10_xirr=-0.153, p50_xirr=0.103, p90_xirr=0.262,
                 worst_xirr=-0.475, worst_start=pd.Timestamp("2008-03-03"), worst_wealth=87_000.0,
                 middle_xirr=0.102, middle_start=pd.Timestamp("2022-11-01"), middle_wealth=127_000.0,
                 best_xirr=0.389, best_start=pd.Timestamp("2023-04-03"), best_wealth=143_000.0)
    long = dict(base, years=20, invested=2_400_000.0, share_loss=0.0, starts=82, independent=1.34,
                percentiles_shown=False, p10_wealth=np.nan, p50_wealth=np.nan, p90_wealth=np.nan,
                p10_xirr=np.nan, p50_xirr=np.nan, p90_xirr=np.nan,
                worst_xirr=0.066, worst_start=pd.Timestamp("2000-04-03"), worst_wealth=4_876_000.0,
                middle_xirr=0.103, middle_start=pd.Timestamp("2003-07-01"), middle_wealth=7_525_000.0,
                best_xirr=0.135, best_start=pd.Timestamp("2006-11-01"), best_wealth=10_985_000.0)
    other = dict(short, route="route2")
    return pd.DataFrame([long, short, other])


def test_short_range_table_wealth_first():
    t = short_range_table(summary_rows(), "dca")
    assert len(t) == 1  # 只有獨立期間 >= 5 的年數；只有途徑 1
    r = t.iloc[0]
    assert (r["投資年數"], r["投入"]) == ("1 年", "12.0 萬")
    assert (r["壞（第 10 百分位）"], r["中（第 50 百分位）"], r["好（第 90 百分位）"]) == ("11.0 萬", "12.7 萬", "13.6 萬")
    assert r["期末低於投入的起點"] == "24%"
    assert (r["起點數"], r["獨立期間（段）"]) == (310, "26.8")
    x = short_range_xirr(summary_rows(), "dca").iloc[0]
    assert x["壞（第 10 百分位）"] == "-15.3%"
    assert x["最差"] == "-47.5%（2008-03-03 起）"


def test_long_range_table_actual_results_only():
    t = long_range_table(summary_rows(), "dca")
    assert t["投資年數"].tolist() == ["20 年"]
    r = t.iloc[0]
    assert r["最差"] == "487.6 萬（年化 6.6%，2000-04-03 起）"
    assert r["中間"] == "752.5 萬（年化 10.3%，2003-07-01 起）"
    assert (r["起點數"], r["獨立期間（段）"]) == (82, "1.3")
    assert not any("百分位" in c for c in t.columns)
    assert list(t.columns[:3]) == ["投資年數", "起點數", "獨立期間（段）"]  # 必須標示的欄位放前面，不用橫向捲動
    note = long_range_note(summary_rows(), "dca")
    assert "20 年期有 82 個起點" in note and "約 1.3 段" in note


def gaps_rows() -> pd.DataFrame:
    def row(years, start, r3, r2):
        return dict(years=years, mode="dca", route1_best_minus_worst=start,
                    route3_minus_route1_median=r3, route3_minus_route1_min=r3 - 0.1, route3_minus_route1_max=r3 + 0.1,
                    route2_minus_route1_median=r2, route2_minus_route1_min=r2 - 0.1, route2_minus_route1_max=r2 + 0.1)
    return pd.DataFrame([row(1, 86.3, -6.9, -0.2), row(10, 17.6, -0.39, -0.62), row(20, 6.9, -0.02, -0.61)])


def test_ratio_excludes_one_year_and_uses_absolute_size():
    d = ratio_data(gaps_rows(), "dca")
    assert sorted(d["years"].unique()) == [10, 20]
    r = d[(d["years"] == 10) & d["項目"].str.startswith("途徑 2")].iloc[0]
    assert r["差距（pp）"] == pytest.approx(-0.62)
    assert r["差距大小（pp）"] == pytest.approx(0.62)
    t = ratio_table(gaps_rows(), "dca")
    assert t.loc[0, "起點差距 ÷ 最大的途徑差距"] == "28 倍"  # 17.6 ÷ 0.62 = 28.4
    assert t.loc[0, "途徑 2 − 途徑 1"] == "-0.62（-0.72～-0.52）"
    msg = ratio_message(gaps_rows(), "dca")
    assert "最多約 0.6 個百分點" in msg and "相差 6.9～17.6 個百分點" in msg


def amounts_rows() -> pd.DataFrame:
    return pd.DataFrame([
        {"mode": "dca", "amount": 10_000.0, "途徑 1 XIRR": 0.1514, "途徑 2 XIRR": 0.1463, "途徑 3 XIRR": 0.1461,
         "途徑 3 匯款間隔（月）": 6.0, "途徑 3 − 途徑 1（pp）": -0.528, "途徑 2 − 途徑 1（pp）": -0.506, "勝出": "途徑 1",
         "途徑 1 超過 6 萬美元": "2024-05-15"},
        {"mode": "lump", "amount": 300_000.0, "途徑 1 XIRR": 0.1356, "途徑 2 XIRR": 0.1309, "途徑 3 XIRR": 0.1374,
         "途徑 3 匯款間隔（月）": 1.0, "途徑 3 − 途徑 1（pp）": 0.175, "途徑 2 − 途徑 1（pp）": -0.470, "勝出": "途徑 3",
         "途徑 1 超過 6 萬美元": np.nan},
    ])


def test_amount_table_and_estate_warnings():
    t = amount_table(amounts_rows(), "dca")
    assert t.loc[0, "金額"] == "NT$1 萬" and t.loc[0, "途徑 3 匯款間隔"] == "每 6 個月"
    assert t.loc[0, "途徑 3 − 途徑 1（pp）"] == "-0.53"
    assert t.loc[0, "勝出"] == "途徑 1"  # 15.14% vs 14.63%：相差 0.51，判勝負
    assert amount_table(amounts_rows(), "lump").loc[0, "途徑 1 超過 6 萬美元"] == "未超過"
    assert estate_warnings(amounts_rows()) == ["每月 NT$1 萬：2024-05-15 起持有超過 6 萬美元"]
    text = estate_warning_text(amounts_rows())
    assert text.count("\n- ") == 1 and "遺產稅" in text
    assert "身故" in text and "26%～40%" in text and "18%" not in text  # 申報門檻不是免稅額；超過部分的邊際稅率
    assert estate_warning_text(amounts_rows()[amounts_rows()["mode"] == "lump"]) == ""


def test_winner_ties_below_threshold():
    assert TIE_PP == 0.1
    assert winner({"途徑 1": 0.1514, "途徑 2": 0.1463, "途徑 3": 0.1461}) == "途徑 1"
    assert winner({"途徑 1": 0.1514, "途徑 2": 0.1463, "途徑 3": 0.1510}) == "差不多"  # 相差 0.04
    assert winner({"途徑 1": 0.1514, "途徑 2": 0.1463, "途徑 3": 0.1527}) == "途徑 3"  # 相差 0.13
    assert winner({"途徑 1": 0.15, "途徑 2": 0.14, "途徑 3": 0.1509}) == "差不多"   # 0.09 < 0.1
    assert winner({"途徑 1": 0.15, "途徑 2": 0.14, "途徑 3": 0.1511}) == "途徑 3"   # 0.11 ≥ 0.1


def test_tie_note_cites_one_year_fx_noise():
    gaps = pd.DataFrame([dict(years=1, mode="lump", route3_minus_route1_min=-0.9, route3_minus_route1_max=3.37),
                         dict(years=1, mode="dca", route3_minus_route1_min=-9.0, route3_minus_route1_max=1.0)])
    note = tie_note(gaps)
    assert "0.1 個百分點" in note and "-0.90 到 +3.37" in note and "途徑 2" in note


def test_amount_table_real_results_ties():
    """實際結果：股息稅 30%、每月 5 萬（-0.04）與 10 萬（+0.06）差距太小 → 差不多；20 萬（+0.13）→ 途徑 3。"""
    p = load_planning()
    t = amount_table(p.amounts[0.30], "dca").set_index("金額")["勝出"]
    assert t["NT$5 萬"] == "差不多" and t["NT$10 萬"] == "差不多"
    assert t["NT$1 萬"] == "途徑 1" and t["NT$20 萬"] == "途徑 3"
    for tax in (0.30, 0.15):  # 不是「差不多」的列，勝出的途徑和報告原本的判定相同
        for mode in ("dca", "lump"):
            a = p.amounts[tax][p.amounts[tax]["mode"] == mode].sort_values("amount").reset_index(drop=True)
            shown = amount_table(p.amounts[tax], mode)["勝出"]
            keep = shown != "差不多"
            assert (shown[keep] == a.loc[keep, "勝出"]).all()


def test_breakeven_conclusion_includes_yield_and_horizon_uncertainty():
    p = load_planning()
    text = breakeven_conclusion(p.breakeven, p.horizon)
    assert "大約每月數萬元以上，途徑 3 才有優勢" in text
    assert "殖利率越高、投資越久，門檻越低" in text
    assert "殖利率（1%～2%）" in text and "投資年數（5～20 年）" in text
    assert "約 NT$1 萬到 24 萬不等" in text  # 20 年模擬 1.08 萬 ～ 5 年公式 23.4 萬
    assert "殖利率 2% 約 NT$3.3 萬" in text and "殖利率 1% 約 NT$11.0 萬" in text
    assert "股息稅降到 15%，途徑 3 在任何金額都不會勝出" in text
    assert period_label(p.manifests["amounts"]) == "僅限 2015～2026、殖利率 1.48%"


def breakeven_rows() -> pd.DataFrame:
    cols = ["模擬", "公式（實現優勢）", "公式（期間殖利率）", "公式（殖利率 1.0%）", "公式（殖利率 2.0%）"]

    def row(tax, fee, monthly, lump):
        out = {"途徑 1 股息稅": tax, "匯款費": fee}
        for c, m, l in zip(cols, monthly, lump):
            out[f"每月・{c}"], out[f"單筆・{c}"] = m, l
        return out
    inf = math.inf
    return pd.DataFrame([
        row(0.15, 800.0, [inf] * 5, [inf] * 5),
        row(0.30, 800.0, [61_766, 66_787, 60_939, 109_580, 33_245], [0.0, 42_827, 41_104, 65_662, 29_303]),
    ])


def test_breakeven_and_yield_tables():
    t = breakeven_table(breakeven_rows())
    assert t["途徑 1 股息稅"].tolist() == ["30%", "15%"]  # 目前的稅率排前面
    assert t.loc[0, "每月投入的兩平點"] == "約 NT$6.1～6.7 萬"  # 殖利率敏感度不算進範圍
    assert t.loc[0, "單筆投入的兩平點"] == "約 NT$4.1～4.3 萬；模擬在試算的最小金額就已勝出"
    assert t.loc[1, "每月投入的兩平點"] == "不會勝出"
    labeled = breakeven_table(breakeven_rows(), "僅限 2015～2026、殖利率 1.48%")
    assert labeled.columns[2] == "每月投入的兩平點（僅限 2015～2026、殖利率 1.48%）"
    assert labeled.iloc[0, 2] == "約 NT$6.1～6.7 萬"
    y = yield_table(breakeven_rows())
    assert list(y.columns) == ["匯款費", "殖利率 1.0%", "殖利率 2.0%"]
    assert y.loc[0, "殖利率 1.0%"] == "NT$11.0 萬"


def test_horizon_table_range():
    h = pd.DataFrame([{"投資年數": 5, "期間": "2021-11-27～2026-11-27", "期間殖利率": 0.0128,
                       "每月兩平・模擬": 97_653, "每月兩平・公式（實現優勢）": 233_714, "每月匯款兩平・模擬": 153_080}])
    t = horizon_table(h)
    assert t.loc[0, "每月投入的兩平點"] == "約 NT$9.8～23.4 萬"
    assert t.loc[0, "期間殖利率"] == "1.3%"


def test_proxy_tables():
    check = pd.DataFrame([{"比較": "途徑 3：CSPX", "start": "2015-01-02", "end": "2026-11-27", "annual_gap": 0.0001,
                           "tracking_error": 0.034, "year_min": -0.0065, "year_max": 0.0069}])
    bt = pd.DataFrame([{"方案": "單筆", "途徑": "途徑 2", "XIRR（實際）": 0.1309, "XIRR（代理）": 0.1297,
                        "代理 − 實際（pp）": -0.12}])
    c, b = proxy_tables(check, bt)
    assert c.loc[0, "重疊期間"] == "2015-01～2026-11"
    assert c.loc[0, "逐年差距（pp）"] == "-0.65～+0.69"
    assert b.loc[0, "代理 − 實際（pp）"] == "-0.12"


def test_load_planning_missing_results(tmp_path):
    with pytest.raises(FileNotFoundError, match="--publish"):
        load_planning(tmp_path)


def test_load_planning_real_results():
    p = load_planning()
    assert set(p.summary["years"]) == {1, 3, 5, 10, 15, 20}
    assert set(p.amounts) == {0.30, 0.15}
    assert {"ranges", "amounts", "routes"} <= set(p.manifests)
