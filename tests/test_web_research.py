"""src/web/research.py 與 charts.py：結論文字解析、網格摘要、圖表可轉成規格。"""

import pandas as pd

from src.research.snapshot import load
from src.web import charts
from src.web.research import absolute_momentum_table, findings, grid, grid_summary, group_by_kind, split_findings


def test_split_findings():
    text = "## 說明\n\n前言一行\n\n## [a] 標題 A\n\n內容 A\n\n## [b-2] 標題 B\n內容 B\n"
    intro, sections = split_findings(text)
    assert intro == "前言一行"
    assert sections == {"a": ("標題 A", "內容 A"), "b-2": ("標題 B", "內容 B")}


def test_findings_grouped_in_claim_order():
    intro, items = findings(load())
    groups = group_by_kind(items)
    assert list(groups) == ["穩健的結論", "無法和運氣區分", "觀察到的現象"]
    assert sum(len(v) for v in groups.values()) == len(items)
    assert "新台幣報酬" in intro  # 公式放在說明，不是結論
    assert all("新台幣報酬的算法" not in f.body for f in items)


def test_grid_summary_and_tables():
    snap = load()
    g = grid(snap)
    s = grid_summary(g)
    assert s["組數"] == 72 and s["最差"] <= s["中位數"] <= s["最好"]
    assert 1 <= s["事先固定排名"] <= 72
    from src.web.research import rolling
    t = absolute_momentum_table(rolling(snap))
    assert len(t) == 11 and t["含 2008"].sum() == 3


def test_charts_build_specs():
    idx = pd.date_range("2020-01-31", periods=5, freq="ME")
    wide = pd.DataFrame({"A": [1, 1.1, 1.0, 1.2, 1.3], "B": [1, 0.9, 0.95, 1.0, 1.1]}, index=idx)
    assert charts.line_chart(wide, "t", "y", log=True).to_dict()["mark"]["type"] == "line"
    dd = charts.drawdown_series(wide["A"])
    assert dd.iloc[2] == (1.0 / 1.1 - 1) and dd.max() == 0
    assert "layer" in charts.histogram_with_marker(pd.Series([0.1, 0.2, 0.3]), 0.2, "t", "x", "m").to_dict()


def test_one_minute_summary_is_separate_from_intro():
    from src.web.research import one_minute_summary

    text = "## 一分鐘摘要\n\n白話一。\n白話二。\n\n## 說明\n\n說明內容\n\n## [a] 標題 A\n\n內容 A\n"
    assert one_minute_summary(text) == "白話一。\n白話二。"
    intro, sections = split_findings(text)
    assert intro == "說明內容"  # 摘要不會重複出現在「閱讀前的說明」
    assert list(sections) == ["a"]
    assert one_minute_summary("## 說明\n\n只有說明\n\n## [a] A\n\nx\n") is None  # v1 沒有摘要


def test_link_code_paths_points_to_github():
    from src.web.research import REPO_URL, link_code_paths

    out = link_code_paths("檢查條件（`src/research/claims.py`），`pandas` 不是路徑")
    assert f"[`src/research/claims.py`]({REPO_URL}/blob/main/src/research/claims.py)" in out
    assert "`pandas`" in out and "pandas](" not in out


def test_curve_options_defaults_colors_and_hindsight_label():
    from src.web.research import curve_dashes, curve_options, selected_curves

    wide = load().curves(20, "USD")
    defaults, extras, colors = curve_options(wide.columns)
    assert defaults == ["買進持有 SPY 100%", "每季再平衡 SPY 60%＋IEF 40%", "9 檔等權重 每月再平衡", "動能 12-1 前 3"]
    assert "買進持有 QQQ 100%" in extras and not set(defaults) & set(extras)
    assert sorted(defaults + extras) == sorted(wide.columns)
    assert colors["買進持有 SPY 100%"] == "#8C8C8C"  # 基準灰色
    assert [colors[n] for n in defaults[1:]] == ["#1F5FA8", "#C46A12", "#0F766E"]  # 藍、橘、深青
    assert set(colors.values()) == {"#8C8C8C", "#1F5FA8", "#C46A12", "#0F766E"}  # 勾選的線沿用三色
    dash = {n: next(iter(curve_dashes([n]).values())) for n in defaults + extras}  # 鍵是圖例名稱（QQQ 有加註）
    assert all(dash[n] == [] for n in defaults) and all(dash[n] for n in extras)  # 預設實線、勾選虛線
    looks = {(colors[n], tuple(dash[n])) for n in defaults + extras}
    assert len(looks) == len(colors)  # 顏色＋線型的組合，每條線都不同
    data, chart_colors = selected_curves(wide, defaults + ["買進持有 QQQ 100%"], colors)
    assert "買進持有 QQQ 100%（事後挑選的標的）" in data.columns
    assert set(chart_colors) == set(data.columns)
    # 新版本多出未知的欄：預設不顯示、仍有顏色
    d2, e2, c2 = curve_options(list(wide.columns) + ["新策略"])
    assert "新策略" in e2 and "新策略" in c2 and d2 == defaults


def test_log_axis_follows_data():
    idx = pd.date_range("2020-01-31", periods=3, freq="ME")
    wide = pd.DataFrame({"A": [1.0, 2.0, 4.0], "B": [1.0, 0.8, 1.5]}, index=idx)
    scale = charts.line_chart(wide, "t", "y", log=True).to_dict()["encoding"]["y"]["scale"]
    assert scale["type"] == "log" and scale["nice"] is False
    lo, hi = scale["domain"]
    assert 0.7 < lo < 0.8 and 4.0 < hi < 4.3  # 不是固定的 0.1～30
    colored = charts.line_chart(wide, "t", "y", colors={"A": "#000000", "B": "#ff0000"}).to_dict()
    assert colored["encoding"]["color"]["scale"]["range"] == ["#000000", "#ff0000"]


def test_marker_color_is_orange():
    """穩健性檢查的標示線、標示點都用橘色 #C46A12（TEXT_CHANGES 第 16、17 條）。"""
    hist = charts.histogram_with_marker(pd.Series([0.1, 0.2, 0.3]), 0.2, "t", "x", "m").to_dict()
    assert hist["layer"][1]["mark"]["color"] == "#C46A12"
    df = pd.DataFrame({"a": [1.0, 2.0], "b": [1.0, 3.0], "h": [True, False]})
    color = charts.scatter(df, "a", "b", "h", "t").to_dict()["encoding"]["color"]
    assert color["condition"]["value"] == "#C46A12"


def test_line_chart_dashes_share_legend():
    idx = pd.date_range("2020-01-31", periods=2, freq="ME")
    wide = pd.DataFrame({"A": [1.0, 2.0], "B": [1.0, 1.5]}, index=idx)
    enc = charts.line_chart(wide, "t", "y", colors={"A": "#111111", "B": "#222222"},
                            dashes={"A": [], "B": [6, 4]}).to_dict()["encoding"]
    assert enc["strokeDash"]["scale"]["range"] == [[], [6, 4]]
    assert "strokeDash" not in charts.line_chart(wide, "t", "y").to_dict()["encoding"]


def test_repo_link():
    from src.web.research import REPO_URL, repo_link
    assert repo_link("研究紀錄", "docs/RESEARCH_LOG.md") == f"[研究紀錄]({REPO_URL}/blob/main/docs/RESEARCH_LOG.md)"
