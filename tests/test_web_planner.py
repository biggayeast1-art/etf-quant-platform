"""規劃工具的數字與句子（src/web/planner.py）：小資料手算，並確認目前 results/ 的值與設計圖一致。"""

import pandas as pd
import pytest

from src.web import planner as P
from src.web.planning import load_planning


def summary_rows():
    """兩個年數：1 年（百分位）、10 年（實際最差／中間／最好）。每月 1 萬。"""
    base = {"mode": "dca", "route": "route1"}
    return pd.DataFrame([
        {**base, "years": 1, "starts": 100, "independent": 20.0, "invested": 120_000.0, "percentiles_shown": True,
         "p10_wealth": 108_000.0, "p50_wealth": 126_000.0, "p90_wealth": 138_000.0,
         "worst_wealth": 90_000.0, "middle_wealth": 126_000.0, "best_wealth": 150_000.0,
         "worst_start": "2008-03-03", "middle_start": "2012-01-02", "best_start": "2023-04-03", "share_loss": 0.25},
        {**base, "years": 10, "starts": 50, "independent": 2.5, "invested": 1_200_000.0, "percentiles_shown": False,
         "p10_wealth": None, "p50_wealth": None, "p90_wealth": None,
         "worst_wealth": 1_080_000.0, "middle_wealth": 2_100_000.0, "best_wealth": 3_000_000.0,
         "worst_start": "2000-07-03", "middle_start": "2007-06-01", "best_start": "2016-06-01", "share_loss": 0.04},
        {**base, "route": "route2", "years": 10, "starts": 50, "independent": 2.5, "invested": 1_200_000.0,
         "percentiles_shown": False, "worst_wealth": 1.0, "middle_wealth": 1.0, "best_wealth": 1.0,
         "worst_start": "2000-07-03", "middle_start": "2000-07-03", "best_start": "2000-07-03", "share_loss": 0.0},
    ])


def test_long_horizon_uses_actual_worst_middle_best_scaled_by_amount():
    v = P.range_view(summary_rows(), 50_000, 10)  # 每月 5 萬 = 每月 1 萬的 5 倍
    assert not v.percentiles and v.invested == 6_000_000
    assert v.headline == "每月 5 萬、10 年共投入 600 萬，最後帳戶總值落在 540 萬～1,500 萬"
    assert [t.label for t in v.tiles[:3]] == ["最差：2000 年 7 月開始", "中間：2007 年 6 月開始", "最好：2016 年 6 月開始"]
    assert [t.value for t in v.tiles[:3]] == ["540 萬", "1,050 萬", "1,500 萬"]
    assert [t.note for t in v.tiles[:3]] == ["比投入少 60 萬", "比投入多 450 萬", "比投入多 900 萬"]
    assert v.tiles[1].main and not v.tiles[0].main
    assert (v.tiles[3].value, v.tiles[3].note) == ("4%", "50 個開始時間中有 2 個")


def test_short_horizon_uses_percentiles_and_bad_mid_good_wording():
    v = P.range_view(summary_rows(), 10_000, 1)
    assert v.percentiles
    assert v.headline == "每月 1 萬、1 年共投入 12.0 萬，八成的開始時間，最後帳戶總值落在 10.8 萬～13.8 萬"
    assert [t.label for t in v.tiles[:3]] == ["壞：第 10 百分位", "中：第 50 百分位", "好：第 90 百分位"]
    assert [t.note for t in v.tiles[:3]] == ["比投入少 1.2 萬", "比投入多 0.6 萬", "比投入多 1.8 萬"]
    text = v.headline + v.explain + "".join(t.label for t in v.tiles)
    assert "最差" not in text and "最好" not in text
    assert (v.tiles[3].value, v.tiles[3].note) == ("25%", "100 個開始時間中有 25 個")


def test_wan_and_diff_formatting():
    assert P.wan(126_000) == "12.6 萬" and P.wan(1_128_006) == "113 萬" and P.wan(219_700_000) == "21,970 萬"
    assert P.diff_text(1_128_006, 1_200_000) == "比投入少 7 萬"   # 差額跟著總值的位數
    assert P.diff_text(120_100, 120_000) == "和投入差不多"


def test_multiple_rows_and_axis():
    rows = P.multiple_rows(summary_rows(), 10)
    assert [(r.years, r.percentiles, r.selected) for r in rows] == [(1, True, False), (10, False, True)]
    assert rows[0].text == "0.90／1.05／1.15" and rows[1].text == "0.90／1.75／2.50"
    assert P.axis_max(rows) == 5
    assert P.axis_max([P.MultipleRow(20, 2.0, 3.0, 5.4, False, False)]) == 6


def amounts(r1, r2, r3, amount=10_000.0, exceed="2024-05-15"):
    return pd.DataFrame([{"mode": "dca", "amount": amount, "途徑 1 XIRR": r1, "途徑 2 XIRR": r2, "途徑 3 XIRR": r3,
                          "途徑 1 超過 6 萬美元": exceed}])


def test_route_view_route1_wins():
    v = P.route_view(amounts(0.1514, 0.1463, 0.1461), 10_000)
    assert v.best == "route1" and v.headline == "每月 1 萬：歷史試算中，複委託買 VOO 的成本最低"
    assert "只差約 0.5 個百分點" in v.body
    assert [(c.delta, c.badge) for c in v.cards] == [
        ("基準", "試算最佳"), ("每年少約 0.5 個百分點", ""), ("每年少約 0.5 個百分點（每月 1 萬時）", "")]


def test_route_view_tie_under_0_1pp():
    v = P.route_view(amounts(0.1514, 0.1463, 0.1510, 50_000.0), 50_000)
    assert v.best == "差不多"
    assert v.headline == "每月 5 萬：複委託買 VOO 和海外券商買 CSPX 差不多"
    assert [c.badge for c in v.cards] == ["差不多", "", "差不多"]
    assert v.cards[2].delta == "和途徑 1 差不多（每月 5 萬時）" and not v.cards[2].delta_is_gap


def test_route_view_route3_wins():
    v = P.route_view(amounts(0.1515, 0.1463, 0.1528, 200_000.0), 200_000)
    assert v.best == "route3" and v.headline == "每月 20 萬：歷史試算中，海外券商買 CSPX 的成本最低"
    assert v.cards[2].delta == "每年多約 0.1 個百分點（每月 20 萬時）" and v.cards[2].badge == "試算最佳"


def test_route_note_last_sentence_only_when_data_confirms():
    yes = P.route_note(amounts(0.154, 0.146, 0.152), 800, 0.15)
    no = P.route_note(amounts(0.150, 0.146, 0.152), 800, 0.15)
    assert yes.endswith("若美國股息稅降到 15%，途徑 1 在任何金額的成本都最低。")
    assert "降到" not in no and no.startswith("匯款費 NT$800 時")


def test_estate_years_from_first_payment():
    m = {"start": "2015-12-14", "end": "2026-11-27"}
    assert P.estate_years(amounts(0, 0, 0), m["start"], 10_000) == pytest.approx(3075 / 365.25)  # 8.42 年
    assert P.estate_title(amounts(0, 0, 0), m, 10_000) == "③ 遺產稅提醒：每月 1 萬，以 2015 年 12 月開始投資計算，約 8.4 年後超過 6 萬美元"
    assert P.estate_title(amounts(0, 0, 0, exceed="未超過"), m, 10_000) == \
        "③ 遺產稅提醒：每月 1 萬，在 2015～2026 年間沒有超過 6 萬美元"


def test_planning_footer():
    assert "套用在過去的資料上；金額為名目新台幣，未扣除通膨。本站為個人學習作品" in P.PLANNING_FOOTER[0]
    assert P.PLANNING_FOOTER[0].endswith("沒有任何關係。")


def test_route_headline_has_no_recommendation_words():
    """標題只描述歷史試算結果：任何途徑勝出都不出現「建議」「就好」「比較好」。"""
    for xs, best in (((0.1528, 0.1463, 0.1515), "route1"), ((0.1463, 0.1528, 0.1515), "route2"),
                     ((0.1463, 0.1515, 0.1528), "route3")):
        v = P.route_view(amounts(*xs, 10_000.0), 10_000)
        assert v.best == best and f"歷史試算中，{P.ROUTE_NAMES[best]} 的成本最低" in v.headline
        assert not any(w in v.headline for w in ("建議", "就好", "比較好"))
        assert [c.badge for c in v.cards].count("試算最佳") == 1


def test_published_results_match_design():
    """目前 results/ 的值和設計圖（每月 1 萬、10 年）一致；設計圖 1 年那一列抄錯的地方以資料為準（1.05、1.14）。"""
    p = load_planning()
    v = P.range_view(p.summary, 10_000, 10)
    assert v.headline == "每月 1 萬、10 年共投入 120 萬，最後帳戶總值落在 113 萬～283 萬"
    assert [t.value for t in v.tiles] == ["113 萬", "211 萬", "283 萬", "3%"]
    assert [t.note for t in v.tiles] == ["比投入少 7 萬", "比投入多 91 萬", "比投入多 163 萬", "202 個開始時間中有 7 個"]
    assert [r.text for r in P.multiple_rows(p.summary, 10)] == [
        "0.92／1.05／1.14", "0.95／1.16／1.34", "0.97／1.32／1.53", "0.94／1.76／2.35", "1.76／2.33／3.42", "2.03／3.14／4.58"]
    assert P.route_view(p.amounts[0.30], 10_000).headline == "每月 1 萬：歷史試算中，複委託買 VOO 的成本最低"
    assert P.estate_title(p.amounts[0.30], p.manifests["amounts"], 10_000) == "③ 遺產稅提醒：每月 1 萬，以 2015 年 12 月開始投資計算，約 8.4 年後超過 6 萬美元"
    assert "20 年期有 82 個開始時間，但只有約 1.3 段" in P.overlap_note(p.summary)
