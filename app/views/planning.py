"""投資規劃頁（3-3）：結果範圍、起點差距 vs 途徑差距、依投入金額選途徑。

只讀 results/ranges、results/amounts、results/routes（預先算好、進 Git），部署時不需要 data/。
計算與文字整理在 src/web/planning.py；這裡只負責排版（3-4 重新設計介面時只換這個檔案）。
"""

import streamlit as st

from src.web.charts import bar_chart
from src.web.planning import (
    BREAKEVEN_NOTE, FLAT_CURVE_NOTE, MODE_LABELS, ONE_YEAR_ROUTE_NOTE, REQUIRED_NOTES, ROUTE_LABELS, SHORT_XIRR_NOTE,
    ESTATE_TAX_NOTE, TIE_PP, amount_table, breakeven_conclusion, breakeven_table, data_note, estate_warning_text, horizon_table,
    load_planning, long_range_note,
    long_range_table, period_label, tie_note,
    proxy_tables, ratio_data, ratio_message, ratio_table, short_range_table, short_range_xirr, yield_table,
)


@st.cache_data
def cached():
    return load_planning()


p = cached()

st.title("投資規劃：結果範圍與途徑選擇")
st.info(data_note(p))
st.warning("\n".join(f"- {n}" for n in REQUIRED_NOTES))

tab_range, tab_ratio, tab_amount, tab_data = st.tabs(["結果範圍", "什麼比較重要", "依投入金額選途徑", "資料與假設"])

with tab_range:
    st.subheader("過去每個月開始投資，N 年後的結果")
    st.caption("2000 年起每個月初當作一個起點；新台幣計、含成本與稅、期末全部賣出換回新台幣。")
    c1, c2 = st.columns(2)
    mode = c1.radio("方案", list(MODE_LABELS), format_func=MODE_LABELS.get, horizontal=True, key="range_mode")
    route = c2.radio("途徑", list(ROUTE_LABELS), format_func=ROUTE_LABELS.get, key="range_route",
                     help="結果範圍要呈現的是「結果有多寬」，預設只看途徑 1；其他途徑可以切換，但不是拿來比較途徑。")
    if route != "route1":
        st.caption(ONE_YEAR_ROUTE_NOTE)

    st.markdown("**1、3、5 年：投入多少 → 期末多少**（壞／中／好 = 所有起點的第 10／50／90 百分位數）")
    st.dataframe(short_range_table(p.summary, mode, route), hide_index=True, width="stretch")
    st.caption(SHORT_XIRR_NOTE)
    with st.expander("年化報酬（XIRR，次要）"):
        st.dataframe(short_range_xirr(p.summary, mode, route), hide_index=True, width="stretch")

    st.markdown("**10、15、20 年：只列實際發生過的最差／中間／最好**（獨立期間不到 5 段，不計算百分位數）")
    st.dataframe(long_range_table(p.summary, mode, route), hide_index=True, width="stretch")
    st.caption(long_range_note(p.summary, mode, route))

with tab_ratio:
    st.subheader("起點（什麼時候開始）vs 途徑（買哪一檔）")
    mode_r = st.radio("方案", list(MODE_LABELS), format_func=MODE_LABELS.get, horizontal=True, key="ratio_mode")
    st.markdown(ratio_message(p.gaps, mode_r))
    st.altair_chart(bar_chart(ratio_data(p.gaps, mode_r), "投資年數", "差距大小（pp）", "項目",
                              "年化報酬的差距（個百分點，取絕對值）"), width="stretch")
    st.dataframe(ratio_table(p.gaps, mode_r), hide_index=True, width="stretch")
    st.caption("途徑差距：同一個起點，途徑 2、3 減途徑 1 的年化報酬，取所有起點的中位數（括號為最小～最大）。"
               "1 年期不列入（匯率時點的雜訊）。3、5 年的定期定額，途徑 3 每季匯款 NT$800 占每月 1 萬的比例很高，差距較大。")
    st.markdown("**累積金額超過 6 萬美元之後**：途徑 1（直接持有美國註冊的 ETF）有美國遺產稅的風險；"
                "途徑 2（台灣基金）、途徑 3（愛爾蘭基金）一般不屬美國資產。" + ESTATE_TAX_NOTE +
                "這不是每年的報酬差距，但一旦發生，金額可能遠大於途徑之間每年零點幾個百分點的差距，值得優先考慮。"
                "（法條與來源：docs/ROUTES_VERIFICATION.md 第 3 節；本專案不把遺產稅放進報酬計算。）")

with tab_amount:
    st.subheader("投入金額不同，該選哪一條途徑？")
    st.caption(f"期間 {p.manifests['amounts']['start']} ～ {p.manifests['amounts']['end']}，實際價格；"
               "途徑 3 取每個金額下最好的匯款頻率（每 1／2／3／6／12 個月匯一次），匯款費 NT$800。")
    c1, c2 = st.columns(2)
    mode_a = c1.radio("方案", ["dca", "lump"], format_func={"dca": "定期定額（每月金額）", "lump": "單筆"}.get,
                      horizontal=True, key="amount_mode")
    tax = c2.radio("途徑 1 的股息預扣稅", [0.30, 0.15], format_func=lambda t: f"{t:.0%}", horizontal=True,
                   help="目前 30%；若台美租稅相關立法生效可能降到 15%（見查證文件第 1 節）。")
    st.dataframe(amount_table(p.amounts[tax], mode_a), hide_index=True, width="stretch")
    st.caption(tie_note(p.gaps, TIE_PP))
    estate = estate_warning_text(p.amounts[tax][p.amounts[tax]["mode"] == mode_a])
    if estate:
        st.warning(estate)

    st.markdown("**損益兩平點：途徑 3 開始勝過途徑 1 的金額**")
    st.markdown(breakeven_conclusion(p.breakeven, p.horizon))
    label = period_label(p.manifests["amounts"])
    m = p.manifests["amounts"]
    st.markdown(f"下表只代表 {m['start']}～{m['end']} 這一段期間（平均殖利率 {m['period_dividend_yield']:.2%}、"
                f"投資約 {m['years']:.0f} 年），不是一般適用的門檻：")
    st.dataframe(breakeven_table(p.breakeven, label), hide_index=True, width="stretch")
    st.caption(FLAT_CURVE_NOTE + " 範圍 = 模擬與兩種公式算法的最小～最大。" + BREAKEVEN_NOTE)
    st.markdown("**殖利率的影響**（公式；途徑 3 的優勢來自少扣的股息稅，殖利率越低優勢越小）")
    st.dataframe(yield_table(p.breakeven), hide_index=True, width="stretch")
    st.caption(f"這段期間平均殖利率 {p.manifests['amounts']['period_dividend_yield']:.2%}，偏低，所以兩平點偏高。")
    st.markdown("**投資年數的影響**（代理序列；每個年數只有一段歷史）")
    st.dataframe(horizon_table(p.horizon), hide_index=True, width="stretch")
    st.caption("投資越久，兩平點越低：途徑 3 的優勢按資產比例累積，匯款費是固定金額。")

with tab_data:
    st.subheader("代理序列與實際資料的差距（重疊期間）")
    check, backtest = proxy_tables(p.proxy_check, p.proxy_backtest)
    st.dataframe(check, hide_index=True, width="stretch")
    st.caption("新台幣、含息、投資人成本之前；正值 = 代理序列高估。途徑 2 的基金落後 0.60 個百分點是用同一段期間量的"
               "（校準），年化差距接近 0 是設計使然，要看逐年差距。")
    st.dataframe(backtest, hide_index=True, width="stretch")
    st.caption("完整回測（含成本與稅）的年化報酬：長年期的途徑 2、3 是推估值，重疊期間誤差約 ±0.1 個百分點，"
               "途徑 2 的逐年誤差可到 ±0.8。")
    st.markdown("- 計算方式與每一個設計決定：docs/PLAN.md 3-2、3-3；稅與費用的來源：docs/ROUTES_VERIFICATION.md。\n"
                "- 匯率：FRED（紐約中午）；股息預扣稅、手續費、匯款費都是可調的參數，數字是目前的預設假設。")
