"""網站用的 Altair 圖表（回傳圖表物件，不直接畫；方便測試與重複使用）。

Altair 是 Streamlit 的相依套件，不需要另外安裝；因為程式直接 import，版本固定在 requirements.txt。
"""

from __future__ import annotations

import altair as alt
import pandas as pd

PERCENT = ".1%"


def log_domain(values: pd.Series, pad: float = 1.05) -> list[float]:
    """對數刻度的縱軸範圍：配合資料的最小、最大值（上下各留 5%），不要被取整到 0.1～100 這種整數次方。"""
    v = values[values > 0]
    return [float(v.min()) / pad, float(v.max()) * pad]


MARKER_COLOR = "#C46A12"  # 標示線、標示點用橘色（DESIGN.md：一頁一個主色，橘色作為對照）


def line_chart(wide: pd.DataFrame, title: str, y_title: str, log: bool = False, percent: bool = False,
               colors: dict[str, str] | None = None, dashes: dict[str, list[int]] | None = None) -> alt.Chart:
    """寬表（索引 = 日期、欄 = 系列）→ 折線圖。

    colors：{系列名稱: 顏色}，讓同一個策略在不同圖、不同勾選組合下都是同一個顏色。
    dashes：{系列名稱: 虛線樣式，例如 [6, 4]；實線 = []}。和顏色用同一個圖例。"""
    df = wide.copy()
    df.index.name = "日期"
    long = df.reset_index().melt("日期", var_name="系列", value_name="值").dropna()
    scale = alt.Scale(type="log", domain=log_domain(long["值"]), nice=False) if log else alt.Scale(zero=False)
    axis = alt.Axis(format=PERCENT) if percent else alt.Axis()
    legend = alt.Legend(orient="bottom", columns=2, labelLimit=0)
    if colors:
        names = list(wide.columns)
        color = alt.Color("系列:N", title=None, legend=legend, sort=names,
                          scale=alt.Scale(domain=names, range=[colors[n] for n in names]))
    else:
        color = alt.Color("系列:N", title=None, legend=legend)
    extra = {}
    if dashes:
        names = list(wide.columns)
        extra["strokeDash"] = alt.StrokeDash("系列:N", title=None, legend=legend, sort=names,
                                             scale=alt.Scale(domain=names, range=[dashes.get(n, []) for n in names]))
    return (
        alt.Chart(long, title=title)
        .mark_line()
        .encode(
            x=alt.X("日期:T", title=None),
            y=alt.Y("值:Q", title=y_title, scale=scale, axis=axis),
            color=color,
            **extra,
            tooltip=[alt.Tooltip("日期:T"), "系列:N", alt.Tooltip("值:Q", format=PERCENT if percent else ".3f")],
        )
        .properties(height=360)
    )


def drawdown_series(values: pd.Series) -> pd.Series:
    """單位淨值 → 每天距離前高的跌幅（0 ～ 負數）。"""
    return values / values.cummax() - 1


def histogram_with_marker(values: pd.Series, marker: float, title: str, x_title: str, marker_label: str) -> alt.LayerChart:
    """分布直方圖，並用橘線標出某一組（例如事先固定參數、使用者選的參數）的位置。"""
    df = pd.DataFrame({"值": values.to_numpy()})
    bars = (
        alt.Chart(df, title=title)
        .mark_bar(opacity=0.7)
        .encode(x=alt.X("值:Q", bin=alt.Bin(maxbins=20), title=x_title), y=alt.Y("count()", title="組數"))
    )
    rule = alt.Chart(pd.DataFrame({"值": [marker], "標記": [marker_label]})).mark_rule(color=MARKER_COLOR, size=2).encode(
        x="值:Q", tooltip=["標記:N", alt.Tooltip("值:Q", format=".3f")]
    )
    return (bars + rule).properties(height=260)


def scatter(df: pd.DataFrame, x: str, y: str, highlight: str, title: str) -> alt.Chart:
    """散布圖（例如樣本內 vs 樣本外 Sharpe），highlight 欄為 True 的點標成橘色。"""
    data = df.reset_index().rename(columns={"index": "組合"})
    return (
        alt.Chart(data, title=title)
        .mark_circle(size=60)
        .encode(
            x=alt.X(f"{x}:Q", scale=alt.Scale(zero=False)),
            y=alt.Y(f"{y}:Q", scale=alt.Scale(zero=False)),
            color=alt.condition(alt.datum[highlight], alt.value(MARKER_COLOR), alt.value("steelblue")),
            tooltip=["組合:N", alt.Tooltip(f"{x}:Q", format=".2f"), alt.Tooltip(f"{y}:Q", format=".2f")],
        )
        .properties(height=320)
    )


def bar_chart(df: pd.DataFrame, x: str, y: str, color: str | None, title: str, percent: bool = False) -> alt.Chart:
    enc = {
        "x": alt.X(f"{x}:N", title=None, sort=None),
        "y": alt.Y(f"{y}:Q", axis=alt.Axis(format=PERCENT) if percent else alt.Axis()),
        "tooltip": [f"{x}:N", alt.Tooltip(f"{y}:Q", format=PERCENT if percent else ".3f")],
    }
    if color:
        enc["color"] = alt.Color(f"{color}:N", title=None)
        enc["xOffset"] = f"{color}:N"
    return alt.Chart(df, title=title).mark_bar().encode(**enc).properties(height=300)


def drawdown_chart(wide: pd.DataFrame, marks, title: str, colors: dict[str, str] | None = None) -> alt.LayerChart:
    """回撤折線＋兩個標記：淺灰底 = 最長回本期間（策略），紅色底 = 最大回撤的高點 → 最低點（策略）。

    marks：src.web.backtest.DrawdownMarks（只標第一欄＝策略）。"""
    base = line_chart(wide, title, "回撤", percent=True, colors=colors)
    spans = []
    if marks.recovery_start is not None:
        label = f"最長回本 {marks.recovery_days} 天" + ("" if marks.recovered else "（期末仍未回本）")
        spans.append({"起": marks.recovery_start, "迄": marks.recovery_end, "標記": label, "色": "lightgray"})
    if marks.mdd_peak is not None:
        spans.append({"起": marks.mdd_peak, "迄": marks.mdd_trough, "標記": f"最大回撤 {marks.mdd:.1%}", "色": "salmon"})
    if not spans:
        return alt.layer(base)
    rects = (
        alt.Chart(pd.DataFrame(spans))
        .mark_rect(opacity=0.25)
        .encode(x="起:T", x2="迄:T", color=alt.Color("色:N", scale=None), tooltip=["標記:N", "起:T", "迄:T"])
    )
    return alt.layer(rects, base)
