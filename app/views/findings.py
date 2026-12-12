"""研究結論頁：用白話整理 2-1～2-7 的發現，分成「穩健的」「無法和運氣區分的」「觀察到的現象」。

內容全部來自 results/CURRENT 指定的固定版本（進 Git），網頁上不重跑；資料更新後結論不會自動改變。
"""

import streamlit as st

from app.ui import card_container, page_header, set_footer
from src.research.snapshot import load
from src.web.site import DISCLAIMER, SOURCES
from src.web.charts import drawdown_series, line_chart
from src.web.research import (curve_options, data_note, findings, group_by_kind, link_code_paths,
                              curve_dashes, one_minute_summary, selected_curves)

HINTS = {
    "穩健的結論": "在所有穩健性檢查中（不同起點、成本、標的、參數）都成立。",
    "無法和運氣區分": "回測數字有差距，但差距小於統計誤差，或結論隨期間翻轉。不能說哪個比較好。",
    "觀察到的現象": "資料中看得到，但不是每個情況都成立，不能當成穩健的結論。",
}


@st.cache_data
def cached(version: str | None = None):
    snap = load(version)
    intro, items = findings(snap)
    summary = one_minute_summary(snap.findings())
    curves = {(y, c): snap.curves(y, c) for y in (10, 20) for c in ("USD", "TWD")}
    return snap.version, data_note(snap), summary, intro, items, curves


version, note, summary, intro, items, curves = cached()

page_header("研究結論")
set_footer((DISCLAIMER, note, SOURCES))  # 資料日期與結果版本放頁尾（不放頁首提示框）
if summary:
    st.subheader("一分鐘摘要")
    st.markdown(link_code_paths(summary))
    st.caption("細節與檢查方式見下方各項結論。")
with st.expander("閱讀前的說明", expanded=False):
    st.markdown(link_code_paths(intro))

for kind, group in group_by_kind(items).items():
    st.header(kind)
    st.caption(HINTS[kind])
    for f in group:
        with st.expander(f.title, expanded=(kind == "穩健的結論")):
            st.markdown(link_code_paths(f.body))
            status = "自動檢查：通過" if f.result.passed else "自動檢查：不成立（請勿引用）"
            (st.caption if f.result.passed else st.error)(f"{status}｜{f.result.detail}")

st.header("各策略的單位淨值（單筆投入、主流成本）")
with card_container("curves"):
    c1, c2, c3 = st.columns(3)
    years = c1.radio("期間", [10, 20], format_func=lambda y: f"近 {y} 年", horizontal=True, index=1)
    currency = c2.radio("幣別", ["USD", "TWD"], format_func=lambda c: "美元" if c == "USD" else "新台幣", horizontal=True)
    log = c3.checkbox("對數刻度", value=True)

    wide = curves[(years, currency)]
    defaults, extras, colors = curve_options(wide.columns)
    st.caption("預設顯示四條線，其他策略可勾選加入：")
    cols = st.columns(2)
    shown = defaults + [name for k, name in enumerate(extras) if cols[k % 2].checkbox(name, value=False, key=f"curve:{name}")]
if any("QQQ" in name for name in shown):
    st.caption("QQQ 是事後挑選的標的：它過去 20 年表現特別好，是事後才知道的。見上方「QQQ 的超額報酬」。")

chart_data, chart_colors = selected_curves(wide, shown, colors)
chart_dashes = curve_dashes(shown)  # 預設四條實線，勾選加入的用虛線
st.altair_chart(line_chart(chart_data, "單位淨值（期初 = 1）", "單位淨值", log=log, colors=chart_colors,
                           dashes=chart_dashes),
                width="stretch")
st.altair_chart(line_chart(chart_data.apply(drawdown_series), "回撤（以月底資料計算，會比每日資料略淺）", "回撤",
                           percent=True, colors=chart_colors, dashes=chart_dashes),
                width="stretch")
st.caption("曲線差異大，不代表策略比較好，見上方「無法和運氣區分」。")
