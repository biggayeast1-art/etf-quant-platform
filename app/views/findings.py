"""研究結論頁：用白話整理 2-1～2-7 的發現，分成「確定的」「無法和運氣區分的」「觀察到的現象」。

內容全部來自 results/CURRENT 指定的固定版本（進 Git），網頁上不重跑；資料更新後結論不會自動改變。
"""

import streamlit as st

from src.research.snapshot import load
from src.web.charts import drawdown_series, line_chart
from src.web.research import data_note, findings, group_by_kind

ICONS = {"確定的結論": "✅", "無法和運氣區分": "🎲", "觀察到的現象": "🔍"}
HINTS = {
    "確定的結論": "在 2-7 的所有穩健性檢查中（不同起點、成本、標的、參數）都成立。",
    "無法和運氣區分": "回測數字有差距，但差距小於統計誤差，或結論隨期間翻轉。不能說哪個比較好。",
    "觀察到的現象": "資料中看得到，但不是每個情況都成立，不能當成確定的結論。",
}


@st.cache_data
def cached(version: str | None = None):
    snap = load(version)
    intro, items = findings(snap)
    curves = {(y, c): snap.curves(y, c) for y in (10, 20) for c in ("USD", "TWD")}
    return snap.version, data_note(snap), intro, items, curves


version, note, intro, items, curves = cached()

st.title("研究結論")
st.info(note)
with st.expander("閱讀前的說明", expanded=False):
    st.markdown(intro)

for kind, group in group_by_kind(items).items():
    st.header(f"{ICONS[kind]} {kind}")
    st.caption(HINTS[kind])
    for f in group:
        with st.expander(f.title, expanded=(kind == "確定的結論")):
            st.markdown(f.body)
            status = "目前版本的資料檢查：通過" if f.result.passed else "目前版本的資料檢查：不成立（請勿引用）"
            (st.caption if f.result.passed else st.error)(f"{status}｜{f.result.detail}")

st.header("📈 各策略的單位淨值（單筆投入、主流成本）")
c1, c2, c3 = st.columns(3)
years = c1.radio("期間", [10, 20], format_func=lambda y: f"近 {y} 年", horizontal=True, index=1)
currency = c2.radio("幣別", ["USD", "TWD"], format_func=lambda c: "美元" if c == "USD" else "新台幣", horizontal=True)
log = c3.checkbox("對數刻度", value=True)
wide = curves[(years, currency)]
st.altair_chart(line_chart(wide, "單位淨值（期初 = 1）", "單位淨值", log=log), use_container_width=True)
st.altair_chart(line_chart(wide.apply(drawdown_series), "回撤（以月底資料計算，會比每日資料略淺）", "回撤", percent=True),
                use_container_width=True)
st.caption("曲線差異大不代表策略優劣：見上方「無法和運氣區分」。本頁僅供學習與研究，不構成投資建議。")
