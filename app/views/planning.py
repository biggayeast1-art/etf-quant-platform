"""規劃工具（3-4，依 docs/design/planning.dc.html，文字逐字照用、數字從 results/ 計算）。

只讀 results/ranges、results/amounts、results/routes（預先算好、進 Git），部署時不需要 data/。
數字與句子在 src/web/planner.py（主畫面）與 src/web/planning.py（看細節），都有測試；這裡只負責輸出。
"""

from html import escape

import streamlit as st

from app.ui import PRIMARY, card_container, note_html, set_footer
from src.web import planner as P
from src.web.planning import (
    BREAKEVEN_NOTE, ESTATE_TAX_NOTE, FLAT_CURVE_NOTE, MODE_LABELS, ONE_YEAR_ROUTE_NOTE, ROUTE_LABELS, SHORT_XIRR_NOTE,
    TIE_PP, amount_table, breakeven_conclusion, breakeven_table, data_note, estate_warnings, horizon_table, load_planning,
    long_range_note, long_range_table, period_label, proxy_tables, ratio_message, ratio_table, short_range_table,
    short_range_xirr, tie_note, yield_table,
)
from src.web.research import repo_link

VERIFICATION_DOC = "docs/ROUTES_VERIFICATION.md"


@st.cache_data
def cached():
    return load_planning()


p = cached()
set_footer(P.PLANNING_FOOTER)
amounts_m = p.manifests["amounts"]
AMOUNTS = [float(a) for a in amounts_m["monthly_amounts"]]
YEARS = P.horizons(p.summary)
TAX, LOW_TAX = float(amounts_m["default_tax"]), min(p.amounts)

st.html(
    '<section class="ui-page-head"><h1>每月定期定額的歷史結果</h1>'
    "<p>把 2000 年以來的每個月都當作一次開始投資，算出每一次最後的結果。新台幣計算，已扣手續費、稅與匯款費。</p>"
    "</section>"
)

with card_container("controls"):
    c1, c2 = st.columns(2, gap="large")
    amount = c1.segmented_control("每月投入", AMOUNTS, default=AMOUNTS[0], required=True, key="plan_amount",
                                  format_func=P.amount_label)
    years = c2.segmented_control("打算投資幾年", YEARS, default=10 if 10 in YEARS else YEARS[0], required=True,
                                 key="plan_years", format_func=lambda y: f"{y} 年")


# ---------- ① 結果範圍 ----------
def tile_html(t: P.Tile) -> str:
    return (f'<div class="ui-tile{" ui-main" if t.main else ""}"><span>{escape(t.label)}</span>'
            f'<span class="ui-tile-value">{escape(t.value)}</span><span>{escape(t.note)}</span></div>')


def pos(v: float, top: int) -> float:
    return 100 * v / top


def mult_row_html(r: P.MultipleRow, top: int) -> str:
    band = (f"position: absolute; left: {pos(r.low, top):.1f}%; width: {pos(r.high - r.low, top):.1f}%; "
            "top: 4px; bottom: 4px; border-radius: 3px; ")
    band += "background: #9DB9DD;" if r.percentiles else f"border: 2px solid {PRIMARY}; box-sizing: border-box;"
    return (
        f'<div class="ui-mult-row{" ui-selected" if r.selected else ""}">'
        f'<span class="ui-mult-label">{r.years} 年</span>'
        '<div class="ui-mult-track">'
        f'<div style="position: absolute; left: {pos(1, top):.1f}%; top: -4px; bottom: -4px; border-left: 2px dashed #9AA3B2"></div>'
        f'<div style="{band}"></div>'
        f'<div style="position: absolute; left: {pos(r.mid, top):.1f}%; top: 0; bottom: 0; width: 3px; background: {PRIMARY}"></div>'
        "</div>"
        f'<span class="ui-mult-value">{r.text}</span>'
        "</div>"
    )


def axis_html(top: int) -> str:
    ticks = ['<span style="left: 0; transform: none">0</span>',
             f'<span style="left: {pos(1, top):.1f}%; color: #1A1F2B; font-weight: 500">'
             '<span class="ui-wide">1 倍＝剛好拿回本金</span><span class="ui-narrow">1</span></span>']
    # 窄螢幕只留 0、1、最右端，其他刻度隱藏，避免文字重疊
    ticks += [f'<span class="ui-wide" style="left: {pos(k, top):.1f}%">{k}</span>' for k in range(2, top)]
    ticks.append(f'<span style="right: 0; left: auto; transform: none">{top} 倍</span>')
    return (f'<div class="ui-mult-row ui-axis"><span></span><div class="ui-mult-axis">{"".join(ticks)}</div>'
            "<span>壞／中／好</span></div>")


view = P.range_view(p.summary, amount, years)
rows = P.multiple_rows(p.summary, years)
top = P.axis_max(rows)
legend = (
    '<div class="ui-legend">'
    '<span><span style="display: inline-block; width: 18px; height: 10px; background: #9DB9DD; border-radius: 2px"></span>'
    "1～5 年：所有開始時間中第 10～90 百分位</span>"
    f'<span><span style="display: inline-block; width: 18px; height: 10px; border: 2px solid {PRIMARY}; box-sizing: border-box; '
    'border-radius: 2px"></span>10 年以上：實際發生的最差～最好（歷史太短，不算機率）</span>'
    f'<span><span style="display: inline-block; width: 3px; height: 14px; background: {PRIMARY}"></span>中間</span>'
    "</div>"
)
section1 = (
    '<section class="ui-section"><div class="ui-section-head"><p class="ui-kicker">① 結果範圍</p>'
    f"<h2>{escape(view.headline)}</h2><p>{escape(view.explain)}</p></div>"
    f'<div class="ui-tiles">{"".join(tile_html(t) for t in view.tiles)}</div>'
    '<div class="ui-mult"><h3>投資越久，範圍越往上移（帳戶總值是投入本金的幾倍）</h3>'
    + axis_html(top) + "".join(mult_row_html(r, top) for r in rows) + legend + "</div>"
    f'<p class="ui-small">{escape(P.overlap_note(p.summary))}</p></section>'
)


# ---------- ② 用哪種方式買 ----------
def route_card_html(c: P.RouteCard) -> str:
    cls = {P.PICK_BADGE: " ui-pick", "差不多": " ui-tie"}.get(c.badge, "")
    badge = f'<span class="ui-badge">{c.badge}</span>' if c.badge else ""
    return (f'<div class="ui-route{cls}">{badge}'
            f'<span class="ui-route-title{"" if c.badge else " ui-no-badge"}">{escape(c.title)}</span>'
            f'<span class="ui-route-desc">{escape(c.desc)}</span>'
            f'<span class="ui-route-delta{" ui-gap" if c.delta_is_gap else ""}">{escape(c.delta)}</span></div>')


route = P.route_view(p.amounts[TAX], amount)
section2 = (
    '<section class="ui-section" style="gap: 24px"><div class="ui-section-head"><p class="ui-kicker">② 用哪種方式買</p>'
    f"<h2>{escape(route.headline)}</h2><p>{escape(route.body)}</p></div>"
    f'<div class="ui-routes">{"".join(route_card_html(c) for c in route.cards)}</div>'
    f'<p class="ui-small">{escape(P.route_note(p.amounts[LOW_TAX], amounts_m["default_fee"], LOW_TAX))}</p></section>'
)

# ---------- ③ 遺產稅提醒 ----------
section3 = note_html(P.estate_title(p.amounts[TAX], amounts_m, amount), P.ESTATE_BODY)

st.html(f'<div class="ui-sections">{section1}{section2}{section3}</div>')

# ---------- 看細節（原「投資規劃」頁的內容，數字與說明不變） ----------
with st.expander("看細節：三種途徑的完整數字、損益兩平範圍、計算方式"):
    t_amount, t_breakeven, t_xirr, t_data = st.tabs(["各金額的途徑比較", "損益兩平範圍", "年化報酬與其他方案", "資料與假設"])

    with t_amount:
        st.caption(f"期間 {amounts_m['start']} ～ {amounts_m['end']}，實際價格；途徑 3 取每個金額下最好的匯款頻率"
                   f"（每 1／2／3／6／12 個月匯一次），匯款費 NT${amounts_m['default_fee']:,.0f}。")
        c1, c2 = st.columns(2)
        mode_a = c1.radio("方案", ["dca", "lump"], format_func={"dca": "定期定額（每月金額）", "lump": "單筆"}.get,
                          horizontal=True, key="amount_mode")
        tax = c2.radio("途徑 1 的股息預扣稅", sorted(p.amounts, reverse=True), format_func=lambda t: f"{t:.0%}",
                       horizontal=True, help="目前 30%；若台美租稅相關立法生效可能降到 15%（見查證文件第 1 節）。")
        st.dataframe(amount_table(p.amounts[tax], mode_a), hide_index=True, width="stretch")
        st.caption(tie_note(p.gaps, TIE_PP))
        items = estate_warnings(p.amounts[tax][p.amounts[tax]["mode"] == mode_a])
        if items:
            st.markdown("**途徑 1 持有超過 6 萬美元的時間**（美國遺產稅，不放進報酬計算）\n"
                        + "\n".join(f"- {i}" for i in items))
        st.markdown(ESTATE_TAX_NOTE + f"（法條與來源：{repo_link('查證文件第 3 節', VERIFICATION_DOC)}。）")
        st.markdown("**開始時間 vs 購買途徑**")
        st.markdown(ratio_message(p.gaps, mode_a))
        st.dataframe(ratio_table(p.gaps, mode_a), hide_index=True, width="stretch")
        st.caption("途徑差距：同一個開始時間，途徑 2、3 減途徑 1 的年化報酬，取所有開始時間的中位數（括號為最小～最大）。"
                   "1 年期不列入（匯率時點的雜訊）。")

    with t_breakeven:
        st.markdown("**損益兩平點：途徑 3 開始勝過途徑 1 的金額**")
        st.markdown(breakeven_conclusion(p.breakeven, p.horizon))
        st.markdown(f"下表只代表 {amounts_m['start']}～{amounts_m['end']} 這一段期間（平均殖利率 "
                    f"{amounts_m['period_dividend_yield']:.2%}、投資約 {amounts_m['years']:.0f} 年），不是一般適用的門檻：")
        st.dataframe(breakeven_table(p.breakeven, period_label(amounts_m)), hide_index=True, width="stretch")
        st.caption(FLAT_CURVE_NOTE + " 範圍 = 模擬與兩種公式算法的最小～最大。" + BREAKEVEN_NOTE)
        st.markdown("**殖利率的影響**（公式；途徑 3 的優勢來自少扣的股息稅，殖利率越低優勢越小）")
        st.dataframe(yield_table(p.breakeven), hide_index=True, width="stretch")
        st.caption(f"這段期間平均殖利率 {amounts_m['period_dividend_yield']:.2%}，偏低，所以兩平點偏高。")
        st.markdown("**投資年數的影響**（代理序列；每個年數只有一段歷史）")
        st.dataframe(horizon_table(p.horizon), hide_index=True, width="stretch")
        st.caption("投資越久，兩平點越低：途徑 3 的優勢按資產比例累積，匯款費是固定金額。")

    with t_xirr:
        st.caption("上方的結果範圍是途徑 1、每月 NT$1 萬；這裡可以換成單筆或其他途徑，並看年化報酬（XIRR）。")
        c1, c2 = st.columns(2)
        mode = c1.radio("方案", list(MODE_LABELS), format_func=MODE_LABELS.get, horizontal=True, key="range_mode")
        route_key = c2.radio("途徑", list(ROUTE_LABELS), format_func=ROUTE_LABELS.get, key="range_route",
                             help="結果範圍要呈現的是「結果有多寬」，主畫面只看途徑 1；這裡可以切換，但不是拿來比較途徑。")
        if route_key != "route1":
            st.caption(ONE_YEAR_ROUTE_NOTE)
        st.markdown("**1、3、5 年：投入多少 → 期末多少**（壞／中／好 = 所有開始時間的第 10／50／90 百分位數）")
        st.dataframe(short_range_table(p.summary, mode, route_key), hide_index=True, width="stretch")
        st.markdown("**1、3、5 年的年化報酬（XIRR）**")
        st.dataframe(short_range_xirr(p.summary, mode, route_key), hide_index=True, width="stretch")
        st.caption(SHORT_XIRR_NOTE)
        st.markdown("**10、15、20 年：實際發生過的最差／中間／最好**（不重疊的期間不到 5 段，不計算百分位數）")
        st.dataframe(long_range_table(p.summary, mode, route_key), hide_index=True, width="stretch")
        st.caption(long_range_note(p.summary, mode, route_key))

    with t_data:
        st.markdown(data_note(p))
        check, backtest = proxy_tables(p.proxy_check, p.proxy_backtest)
        st.markdown("**代理序列與實際資料的差距（重疊期間）**")
        st.dataframe(check, hide_index=True, width="stretch")
        st.caption("新台幣、含息、投資人成本之前；正值 = 代理序列高估。途徑 2 的基金落後 0.60 個百分點是用同一段期間量的"
                   "（校準），年化差距接近 0 是設計使然，要看逐年差距。")
        st.dataframe(backtest, hide_index=True, width="stretch")
        st.caption("完整回測（含成本與稅）的年化報酬：長年期的途徑 2、3 是推估值，重疊期間誤差約 ±0.1 個百分點，"
                   "途徑 2 的逐年誤差可到 ±0.8。")
        st.markdown(f"- 計算方式與每一個設計決定：{repo_link('研究紀錄階段 3', 'docs/RESEARCH_LOG.md')}（3-2、3-3）；"
                    f"稅與費用的來源：{repo_link('查證文件', VERIFICATION_DOC)}。\n"
                    "- 匯率：FRED（紐約中午）；股息預扣稅、手續費、匯款費都是可調的參數，數字是目前的預設假設。\n"
                    "- 研究方法與穩健性檢查：導覽列「研究方法」。")
