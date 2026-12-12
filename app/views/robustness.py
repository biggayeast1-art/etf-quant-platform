"""穩健性檢查頁（2-7 的結果）：參數網格分布、樣本內／外、滾動起點、逐一移除標的、60/40 敏感度。

全部用預先計算、進 Git 的固定版本（results/CURRENT），網頁上不重跑。
"""

import streamlit as st

from app.ui import card_container, page_header, set_footer
from src.research.snapshot import load
from src.web import research as rs
from src.web.charts import bar_chart, histogram_with_marker, scatter
from src.web.site import DISCLAIMER, SOURCES

PRESETS = {"mainstream": "主流成本", "conservative": "保守成本"}


@st.cache_data
def cached(version: str | None = None):
    snap = load(version)
    return {
        "version": snap.version,
        "note": rs.data_note(snap),
        "grid": {p: rs.grid(snap, p) for p in PRESETS},
        "rolling": {p: rs.rolling(snap, p) for p in PRESETS},
        "loo": rs.leave_one_out(snap),
        "sens": rs.sensitivity_6040(snap),
        "tests": rs.tests_table(snap),
    }


data = cached()
page_header("穩健性檢查", "為了避免結論只是過度擬合，這一頁用五種方式檢查研究結果：換一組參數、樣本內外對照、換不同起點、逐一拿掉一檔標的、比較 60/40 的再平衡方式。")
set_footer((DISCLAIMER, data["note"], SOURCES))  # 資料日期與結果版本放頁尾（不放頁首提示框）
with card_container("preset"):
    preset = st.radio("成本情境", list(PRESETS), format_func=PRESETS.get, horizontal=True)
    st.caption("保守成本的最低交易金額是 1,000 美元，等權重每月的小額調整多半不會成交，所以兩種成本情境的差異，也包含交易次數的改變。")

tab1, tab2, tab3, tab4, tab5 = st.tabs(["參數網格", "樣本內／外", "滾動起點", "逐一移除標的", "60/40 再平衡"])

with tab1:
    g = data["grid"][preset]
    s = rs.grid_summary(g)
    st.markdown(
        f"動能參數 **{s['組數']} 組**全部列出（含表現差的）。美元 Sharpe：最差 {s['最差']:.2f}、中位數 {s['中位數']:.2f}、"
        f"最好 {s['最好']:.2f}；事先固定的 12-1／前 3 為 {s['事先固定']:.2f}（第 {s['事先固定排名']} 名）。"
        f"贏過同標的池等權重的組合：{s['贏過等權重比例']:.0%}。"
    )
    st.altair_chart(histogram_with_marker(g["Sharpe"], s["事先固定"], "72 組參數的 Sharpe 分布（橘線 = 事先固定）",
                                          "Sharpe（美元）", "事先固定 12-1／前 3"), width="stretch")
    t = data["tests"][data["tests"]["成本"] == preset]
    st.markdown("**參數差異是否只是運氣**（Memmel 檢定，|z| < 2 = 無法區分）")
    st.dataframe(t[["檢定", "A", "B", "z"]], hide_index=True, column_config={"z": st.column_config.NumberColumn(format="%.2f")})
    st.markdown("**各參數取值**（其餘參數全部組合的中位數）")
    st.dataframe(rs.by_parameter(g), hide_index=True, column_config={
        "Sharpe 中位數": st.column_config.NumberColumn(format="%.3f"),
        "贏過等權重比例": st.column_config.NumberColumn(format="percent"),
        "換手率中位數": st.column_config.NumberColumn(format="percent")})
    with st.expander("全部 72 組"):
        cols = ["年化報酬", "Sharpe", "最大回撤", "換手率", "累計成本", "全期排名", "樣本內排名", "樣本外排名"]
        st.dataframe(g.sort_values("全期排名")[cols], column_config={
            c: st.column_config.NumberColumn(format="percent") for c in ("年化報酬", "最大回撤", "換手率", "累計成本")})

with tab2:
    g = data["grid"][preset]
    best = g["樣本內 Sharpe"].idxmax()
    st.markdown(
        f"樣本內（2005-12～2014-12）Sharpe 最高的是 **{best}**（{g.loc[best, '樣本內 Sharpe']:.2f}），"
        f"到樣本外（2015 年起）排第 **{int(g.loc[best, '樣本外排名'])}** 名（共 72 組）。"
        f"事先固定的 12-1／前 3：樣本內第 {int(g.loc[rs.PREFIXED_NAME, '樣本內排名'])} 名 → 樣本外第 "
        f"{int(g.loc[rs.PREFIXED_NAME, '樣本外排名'])} 名。贏過等權重的組合：樣本內 {g['樣本內 勝等權重'].mean():.0%} → "
        f"樣本外 {g['樣本外 勝等權重'].mean():.0%}。"
    )
    plot = g.assign(標記=g.index.isin([best, rs.PREFIXED_NAME]))
    st.altair_chart(scatter(plot, "樣本內 Sharpe", "樣本外 Sharpe", "標記", "樣本內 vs 樣本外 Sharpe（橘點 = 樣本內最佳、事先固定）"),
                    width="stretch")
    st.caption("如果樣本內好的參數在樣本外也好，點會沿著右上方排列；實際上幾乎沒有關係。")

with tab3:
    r = data["rolling"][preset]
    st.markdown("每年 1 月為起點的 10 年期（2006～2016 共 11 個起點）。相鄰期間共用 9 年，只能描述，不能當成獨立的證據。")
    st.altair_chart(bar_chart(r, "起點", "Sharpe", "策略", "各起點 10 年期的 Sharpe（美元）"), width="stretch")
    st.markdown("**絕對動能是否降低最大回撤**")
    st.dataframe(rs.absolute_momentum_table(r), column_config={
        c: st.column_config.NumberColumn(format="percent") for c in ("動能", "動能＋絕對動能", "SPY")} | {
        "改善（百分點）": st.column_config.NumberColumn(format="%+.1f")})
    st.markdown("**成本結構**（各項占總成本比例，各起點的範圍）")
    share = r.groupby("策略")[["預扣稅占比", "交易成本占比", "換匯占比"]].agg(["min", "max"])
    share.columns = [f"{a}（{'最低' if b == 'min' else '最高'}）" for a, b in share.columns]
    st.dataframe(share, column_config={c: st.column_config.NumberColumn(format="percent") for c in share.columns})

with tab4:
    loo = data["loo"]
    st.markdown("事先固定的 12-1／前 3，每次從 9 檔標的池拿掉一檔重跑（等權重也拿掉同一檔），主流成本、2005-12 起。")
    plot = loo.drop("（全部 9 檔）").reset_index().rename(columns={"拿掉": "拿掉的標的"})
    st.altair_chart(bar_chart(plot, "拿掉的標的", "動能−等權重", None, "拿掉後「動能 − 等權重」的 Sharpe 差（低於 0 = 輸給等權重）"),
                    width="stretch")
    st.dataframe(loo, column_config={c: st.column_config.NumberColumn(format="%+.3f") for c in loo.columns})

with tab5:
    sens = data["sens"]
    sens = sens[sens["成本"] == preset]
    st.markdown("SPY 60%＋IEF 40%（單筆投入）：7 種再平衡方式 × IEF 預扣稅 0%／30%。")
    for period, part in sens.groupby("期間", sort=False):
        wide = part.pivot(index="方式", columns="IEF 預扣稅", values="Sharpe")
        st.markdown(f"**{period}** Sharpe（7 種方式最大差距 {(wide.max() - wide.min()).max():.3f}）")
        st.dataframe(wide.round(3))

