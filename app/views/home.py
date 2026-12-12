"""首頁（3-4，依 docs/design/home.dc.html，文字逐字照用）。

數字：長條圖與第一張卡片的差距從 results/ranges 讀（src/web/home.py，有測試）；
遺產稅的年數從 results/amounts 算（同規劃工具）；其他數字是已查證的研究結論（預扣稅占比見 RESEARCH_LOG 2-x），照設計圖文字。
卡片與長條圖只有文字和數字，用 st.html 輸出；「前往規劃工具」用 Streamlit 按鈕，才能在網站內切換頁面。
"""

from html import escape

import streamlit as st

from app.ui import PRIMARY, ROUTE_GAP_BAR, ROUTE_GAP_TEXT, card_html, cta_container, strong
from src.web.home import fmt_pp, gap_bars, load_estate_years, load_ten_year_gaps

gaps = load_ten_year_gaps()
low, high = gaps.route_range()

hero = (
    '<section class="ui-hero">'
    '<p class="ui-eyebrow">2000～2026 年資料｜新台幣計算｜已扣手續費與稅</p>'
    "<h1>台灣人買美股 ETF，<br>該在意的是哪些事</h1>"
    '<p class="ui-lead">我們用 2000 年以來的資料，回測台灣投資人常見的做法：用什麼策略、從哪裡買、什麼時候開始。</p>'
    "</section>"
)

cards = "".join([
    card_html("什麼時候開始、放多久，影響最大",
              f"每月定期定額投資 {gaps.years} 年，起點選得好或不好，年化報酬可以差到 "
              f"{strong(fmt_pp(gaps.timing_pp) + ' 個百分點')}；換成三種不同的購買途徑，"
              f"差距只有 {fmt_pp(low)}～{fmt_pp(high)} 個百分點。"),
    card_html("長期持有的成本，主要是股息稅",
              f"美國對股息預扣 30%，在被動投資的總成本裡占了 {strong('84～97%')}。"
              "手續費、滑價和換匯加起來不到兩成，換一家券商省不了多少。"),
    card_html("各種策略都沒有明顯贏過長期持有",
              f"股債 60/40、分散持有、動能輪動，和單純買進 S&amp;P 500 相比，把波動考慮進去後，差距 "
              f"{strong('小到和運氣分不出來')}。"),
    card_html("金額大了，要留意美國遺產稅",
              f"直接持有美國 ETF 超過 {strong('6 萬美元')}，身故時超過的部分要課 26%～40%。"
              f"每月投入 1 萬元，大約 {load_estate_years():.1f} 年就會超過。"),
])


def bar_row(bar) -> str:
    fill, text = (PRIMARY, PRIMARY) if bar.kind == "timing" else (ROUTE_GAP_BAR, ROUTE_GAP_TEXT)
    weight = ' style="font-weight: 500"' if bar.kind == "timing" else ""
    return (
        '<div class="ui-bar">'
        f'<span class="ui-bar-label"{weight}>{escape(bar.label)}</span>'
        f'<div class="ui-bar-track"><div class="ui-bar-fill" style="width: {bar.width_pct:.1f}%; background: {fill}"></div></div>'
        f'<span class="ui-bar-value" style="color: {text}">{bar.text}</span>'
        "</div>"
    )


chart = (
    '<section class="ui-panel">'
    '<div style="display: flex; flex-direction: column; gap: 8px">'
    f"<h2>投資 {gaps.years} 年，開始時間和購買途徑各差多少</h2>"
    '<p class="ui-muted">每月定期定額 NT$1 萬，年化報酬的差距（個百分點）。'
    f"2000 年起每個月都當作一個開始時間，共 {gaps.starts} 個。</p>"
    "</div>"
    f'<div class="ui-bars">{"".join(bar_row(b) for b in gap_bars(gaps))}</div>'
    "<p>長期持續的投入，對結果的影響最大。</p>"
    "</section>"
)

st.html(f'<div class="ui-stack">{hero}<section class="ui-grid">{cards}</section>{chart}</div>')

with cta_container("planning"):
    st.html(
        '<div style="display: flex; flex-direction: column; gap: 6px; max-width: 640px">'
        "<h2>想看看自己的情況</h2>"
        "<p>選擇每月投入的金額和打算投資的年數，就能看到歷史上的結果範圍，以及比較適合的購買途徑。</p>"
        "</div>"
    )
    if st.button("前往規劃工具", type="primary", key="go_planning"):
        st.switch_page("views/planning.py")
