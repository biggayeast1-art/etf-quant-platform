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
    assert list(groups) == ["確定的結論", "無法和運氣區分", "觀察到的現象"]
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
