"""全站共用的樣式元件（3-4，依 docs/design/DESIGN.md 第 2 節）：整體 CSS、卡片、標題、頁尾。

分工：
    - 顏色、字體、字級、圓角放在 .streamlit/config.toml（Streamlit 主題），這裡只補主題做不到的 CSS。
    - 只有文字與數字的卡片：在這裡組成 HTML，用 st.html 輸出（顏色、字級可以照設計圖）。
    - 裡面有互動元件的卡片：用 card_container()（st.container 加上 key，CSS 依 key 套白底與內距），
      因為 Streamlit 的按鈕、表格不能放進自己寫的 HTML。
    - CSS 只用少數 Streamlit 的 data-testid／st-key-* 選擇器；Streamlit 升級後要檢查（版本固定在 requirements.txt）。
"""

from __future__ import annotations

from html import escape

import streamlit as st

from src.web.site import FOOTER_LINES, REPO_URL

# DESIGN.md 第 2 節
PRIMARY = "#1F5FA8"
PRIMARY_LIGHT = "#E8F0FA"
TEXT = "#1A1F2B"
TEXT_BODY = "#3A4252"
TEXT_MUTED = "#5B6475"
BORDER = "#E3E6EC"
CARD_BG = "#FFFFFF"
ROUTE_GAP_BAR = "#C46A12"
ROUTE_GAP_TEXT = "#A4560C"
NOTE_BG, NOTE_BORDER, NOTE_TITLE, NOTE_TEXT = "#FFF6E5", "#F0D9AE", "#6B4200", "#4A3A1E"
CONTENT_WIDTH = "1120px"
CARD_KEY_PREFIX = "card-"
CTA_KEY = "cta-"
FOOTER_STATE_KEY = "_page_footer"  # 頁面自己的頁尾文字（main.py 每次執行前清除）

CSS = f"""
<style>
/* 內容最大寬度約 1120px（Streamlit 只有 736px 窄版與滿版兩種） */
/* 寬度 1120px、左右 24px（實際內容 1072px，同設計圖）。
   上方留白不覆寫：Streamlit 預設會依頂部導覽列留出空間（覆寫成固定值時，內容會被導覽列蓋住） */
[data-testid="stMainBlockContainer"] {{ max-width: {CONTENT_WIDTH}; padding-left: 24px; padding-right: 24px; padding-bottom: 2rem; }}
/* 標題旁自動出現的連結圖示 */
[data-testid="stHeaderActionElements"] {{ display: none; }}
/* 互動卡片：card_container() 產生的容器 */
div[class*="st-key-{CARD_KEY_PREFIX}"] {{
    background: {CARD_BG}; border: 1px solid {BORDER}; border-radius: 12px; padding: 24px;
}}
.ui-card {{ background: {CARD_BG}; border: 1px solid {BORDER}; border-radius: 12px; padding: 28px;
           display: flex; flex-direction: column; gap: 12px; }}
.ui-card h2 {{ margin: 0; font-size: 20px; line-height: 1.5; font-weight: 700; color: {TEXT}; }}
.ui-card p {{ margin: 0; font-size: 15px; line-height: 1.85; color: {TEXT_BODY}; }}
.ui-strong {{ color: {PRIMARY}; font-weight: 700; line-height: 1; white-space: nowrap; }}  /* 放大的數字不撐高所在那一行；數字不拆成兩行 */
/* 斷行：標題與標語平均分配各行，段落避免最後一行只剩一兩個字 */
[data-testid="stMain"] h1, [data-testid="stMain"] h2, [data-testid="stMain"] h3, .ui-eyebrow {{ text-wrap: balance; }}
[data-testid="stMain"] p, [data-testid="stMain"] li {{ text-wrap: pretty; }}
[data-testid="stMain"] p.ui-eyebrow {{ text-wrap: balance; }}  /* 標語是段落元素，要蓋過上一行 */
.ui-eyebrow {{ margin: 0; font-size: 14px; font-weight: 500; color: {PRIMARY}; letter-spacing: 0.04em; }}
.ui-lead {{ margin: 0; font-size: 16px; line-height: 1.7; color: {TEXT_MUTED}; }}
.ui-note {{ background: {NOTE_BG}; border: 1px solid {NOTE_BORDER}; border-radius: 12px; padding: 24px 28px;
           display: flex; flex-direction: column; gap: 8px; }}
.ui-note h2 {{ margin: 0; font-size: 18px; font-weight: 700; color: {NOTE_TITLE}; }}
.ui-note p {{ margin: 0; font-size: 15px; line-height: 1.7; color: {NOTE_TEXT}; }}
.ui-footer {{ border-top: 1px solid {BORDER}; margin-top: 48px; padding-top: 24px; display: flex;
             flex-direction: column; gap: 6px; font-size: 13px; line-height: 1.7; color: {TEXT_MUTED}; }}
.ui-footer p {{ margin: 0; }}
/* 首頁：大標題區、兩欄卡片、白底區塊、長條圖、前往規劃工具 */
.ui-hero {{ display: flex; flex-direction: column; gap: 16px; max-width: 760px; }}
.ui-hero h1 {{ margin: 0; padding: 0; font-size: 44px; line-height: 1.25; font-weight: 700; color: {TEXT}; }}
.ui-hero .ui-lead {{ font-size: 18px; color: {TEXT_BODY}; }}
.ui-stack {{ display: flex; flex-direction: column; gap: 56px; }}
.ui-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(440px, 100%), 1fr)); gap: 20px; }}
.ui-card .ui-strong {{ font-size: 21px; }}
.ui-panel {{ background: {CARD_BG}; border: 1px solid {BORDER}; border-radius: 12px; padding: 36px 32px;
            display: flex; flex-direction: column; gap: 24px; }}
.ui-panel h2 {{ margin: 0; padding: 0; font-size: 24px; font-weight: 700; color: {TEXT}; }}
.ui-panel p {{ margin: 0; font-size: 15px; line-height: 1.7; color: {TEXT_BODY}; }}
.ui-panel p.ui-muted {{ color: {TEXT_MUTED}; }}
.ui-bars {{ display: flex; flex-direction: column; gap: 18px; }}
.ui-bar {{ display: grid; grid-template-columns: 220px minmax(0, 1fr) 72px; align-items: center; gap: 16px; }}
.ui-bar-label {{ font-size: 15px; color: {TEXT}; }}
.ui-bar-track {{ height: 28px; background: #F0F2F5; border-radius: 6px; }}
.ui-bar-fill {{ height: 100%; border-radius: 6px; }}
.ui-bar-value {{ font-size: 18px; font-weight: 700; text-align: right; }}
@media (max-width: 640px) {{
  .ui-hero h1 {{ font-size: 32px; }}
  .ui-bar {{ grid-template-columns: minmax(0, 1fr) 56px; gap: 8px 12px; }}
  .ui-bar-label {{ grid-column: 1 / -1; }}
}}
/* 規劃工具：頁首、白底區塊、數字框、倍數圖、途徑卡片 */
.ui-page-head {{ display: flex; flex-direction: column; gap: 10px; }}
.ui-page-head h1 {{ margin: 0; padding: 0; font-size: 34px; line-height: 1.3; font-weight: 700; color: {TEXT}; }}
.ui-page-head p {{ margin: 0; font-size: 16px; line-height: 1.7; color: {TEXT_MUTED}; }}
.ui-sections {{ display: flex; flex-direction: column; gap: 32px; margin-bottom: 16px; }}
.ui-section {{ background: {CARD_BG}; border: 1px solid {BORDER}; border-radius: 12px; padding: 32px;
              display: flex; flex-direction: column; gap: 28px; }}
.ui-section-head {{ display: flex; flex-direction: column; gap: 6px; }}
.ui-section-head .ui-kicker {{ margin: 0; font-size: 14px; font-weight: 500; color: {PRIMARY}; }}
.ui-section h2 {{ margin: 0; padding: 0; font-size: 24px; line-height: 1.4; font-weight: 700; color: {TEXT}; }}
.ui-section h3 {{ margin: 0; padding: 0; font-size: 17px; font-weight: 700; color: {TEXT}; }}
.ui-section p {{ margin: 0; font-size: 15px; line-height: 1.7; color: {TEXT_BODY}; }}
.ui-section p.ui-small {{ font-size: 14px; color: {TEXT_MUTED}; }}
.ui-tiles {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 16px; }}
.ui-tile {{ background: #F7F8FA; border-radius: 10px; padding: 20px; display: flex; flex-direction: column; gap: 4px; }}
.ui-tile span {{ font-size: 14px; color: {TEXT_MUTED}; }}
.ui-tile span.ui-tile-value {{ font-size: 30px; font-weight: 700; color: {TEXT}; line-height: 1.4; }}
.ui-tile.ui-main {{ background: {PRIMARY_LIGHT}; }}
.ui-tile.ui-main span {{ color: {TEXT_BODY}; }}
.ui-tile.ui-main span.ui-tile-value {{ color: {PRIMARY}; }}
.ui-mult {{ display: flex; flex-direction: column; gap: 14px; }}
.ui-mult-row {{ display: grid; grid-template-columns: 56px minmax(0, 1fr) 150px; gap: 12px; align-items: center; }}
.ui-mult-row.ui-axis {{ font-size: 13px; color: {TEXT_MUTED}; }}
.ui-mult-row.ui-selected {{ background: #F4F8FD; margin: 0 -8px; padding: 6px 8px; border-radius: 6px; }}
.ui-mult-label {{ font-size: 15px; color: {TEXT}; }}
.ui-mult-value {{ font-size: 14px; color: {TEXT_BODY}; }}
.ui-selected .ui-mult-label {{ font-weight: 700; }}
.ui-selected .ui-mult-value {{ color: {TEXT}; font-weight: 500; }}
.ui-mult-track {{ position: relative; height: 22px; background: #F0F2F5; border-radius: 4px; }}
.ui-selected .ui-mult-track {{ background: #E6EAF0; }}
.ui-mult-axis {{ position: relative; height: 18px; }}
.ui-mult-axis > span {{ position: absolute; transform: translateX(-50%); white-space: nowrap; }}
.ui-narrow {{ display: none; }}
.ui-legend {{ display: flex; flex-wrap: wrap; gap: 8px 24px; font-size: 13px; color: {TEXT_MUTED}; }}
.ui-legend > span {{ display: inline-flex; align-items: center; gap: 6px; }}
.ui-routes {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; }}
.ui-route {{ border: 1px solid {BORDER}; border-radius: 10px; padding: 20px; display: flex; flex-direction: column; gap: 8px; }}
.ui-route.ui-pick {{ border: 2px solid {PRIMARY}; }}
.ui-route.ui-tie {{ border: 2px solid #9DB9DD; }}
.ui-route .ui-badge {{ align-self: flex-start; font-size: 12px; font-weight: 700; color: #FFFFFF; background: {PRIMARY};
                      border-radius: 4px; padding: 2px 8px; }}
.ui-route.ui-tie .ui-badge {{ color: {PRIMARY}; background: {PRIMARY_LIGHT}; }}
.ui-route .ui-route-title {{ font-size: 17px; font-weight: 700; color: {TEXT}; }}
.ui-route .ui-route-title.ui-no-badge {{ margin-top: 26px; }}
.ui-route .ui-route-desc {{ font-size: 14px; line-height: 1.6; color: {TEXT_MUTED}; }}
.ui-route .ui-route-delta {{ font-size: 15px; font-weight: 500; color: {TEXT}; }}
.ui-route .ui-route-delta.ui-gap {{ color: {ROUTE_GAP_TEXT}; }}
@media (max-width: 640px) {{
  .ui-section {{ padding: 24px 20px; }}
  .ui-mult-row {{ grid-template-columns: 44px minmax(0, 1fr) 112px; gap: 8px; }}
  .ui-mult-value {{ font-size: 13px; }}
  .ui-mult-axis .ui-wide {{ display: none; }}
  .ui-mult-axis .ui-narrow {{ display: inline; }}
  .ui-route .ui-route-title.ui-no-badge {{ margin-top: 0; }}
}}
/* 互動卡片之間的間距：Streamlit 元件間距 16px + 16px = 32px（同設計圖） */
div[class*="st-key-{CARD_KEY_PREFIX}"] {{ margin: 16px 0; }}
/* 互動卡片裡的按鈕群組（segmented_control）：分開的按鈕、高 44px，選取中用主色實底（同設計圖） */
div[class*="st-key-{CARD_KEY_PREFIX}"] [data-testid="stButtonGroup"] [data-testid="stWidgetLabel"] p {{
    font-size: 14px; font-weight: 500; color: {TEXT_BODY}; }}
div[class*="st-key-{CARD_KEY_PREFIX}"] [data-testid="stButtonGroup"] [role="radiogroup"] {{ flex-wrap: wrap; gap: 8px; }}
div[class*="st-key-{CARD_KEY_PREFIX}"] button[data-variant="segmented_control"] {{
    min-height: 44px; padding: 0 16px; border: 1px solid #D5DAE2; border-radius: 8px; background: {CARD_BG}; color: {TEXT}; }}
div[class*="st-key-{CARD_KEY_PREFIX}"] button[data-variant="segmented_control"] p {{ font-size: 15px; }}
div[class*="st-key-{CARD_KEY_PREFIX}"] button[data-variant="segmented_control"]:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
div[class*="st-key-{CARD_KEY_PREFIX}"] button[data-variant="segmented_control"][aria-checked="true"],
div[class*="st-key-{CARD_KEY_PREFIX}"] button[data-variant="segmented_control"][aria-checked="true"]:hover {{
    background: {PRIMARY}; border-color: {PRIMARY}; color: #FFFFFF; }}
div[class*="st-key-{CARD_KEY_PREFIX}"] button[data-variant="segmented_control"][aria-checked="true"] p {{
    font-weight: 700; color: #FFFFFF; }}  /* 選取中滑鼠移上去也維持主色實底、白色粗體 */
/* 看細節：白底折疊區 */
[data-testid="stExpander"] details {{ background: {CARD_BG}; border-color: {BORDER}; border-radius: 12px; }}
[data-testid="stExpander"] summary p {{ font-size: 16px; font-weight: 500; }}
div[class*="st-key-{CTA_KEY}"] {{ background: {PRIMARY_LIGHT}; border-radius: 12px; padding: 32px; margin-top: 40px; }}
div[class*="st-key-{CTA_KEY}"] h2 {{ margin: 0; padding: 0; font-size: 22px; font-weight: 700; color: {TEXT}; }}
div[class*="st-key-{CTA_KEY}"] p {{ margin: 0; font-size: 15px; line-height: 1.7; color: {TEXT_BODY}; }}
div[class*="st-key-{CTA_KEY}"] button {{ min-height: 48px; padding: 0 28px; }}
div[class*="st-key-{CTA_KEY}"] button p {{ font-size: 16px; font-weight: 700; color: #FFFFFF; }}
.ui-footer a {{ color: {PRIMARY}; text-decoration: none; }}
</style>
"""


def apply_style() -> None:
    """每次執行頁面都要呼叫一次（main.py 負責）。只含 <style> 的 st.html 不佔版面。"""
    st.html(CSS)


def strong(text: str) -> str:
    """句子裡的重點數字：主色加粗（DESIGN.md 文字規則 1：不單獨放大成標題）。"""
    return f'<strong class="ui-strong">{escape(text)}</strong>'


def card_html(title: str, body_html: str) -> str:
    """文字卡片。title 會跳脫；body_html 由呼叫端組好（可含 strong()），呼叫端負責跳脫自己的文字。"""
    return f'<article class="ui-card"><h2>{escape(title)}</h2><p>{body_html}</p></article>'


def card(title: str, body_html: str) -> None:
    st.html(card_html(title, body_html))


def note_html(title: str, body: str) -> str:
    """提醒區塊（例如遺產稅）：淡橘底。"""
    return f'<section class="ui-note"><h2>{escape(title)}</h2><p>{escape(body)}</p></section>'


def note(title: str, body: str) -> None:
    st.html(note_html(title, body))


def page_header(title: str, lead: str | None = None, eyebrow: str | None = None) -> None:
    """頁面標題：可選的上方小字（主色）、標題、說明（次要文字）。"""
    top = f'<p class="ui-eyebrow">{escape(eyebrow)}</p>' if eyebrow else ""
    body = f"<p>{escape(lead)}</p>" if lead else ""
    st.html(f'<section class="ui-page-head">{top}<h1>{escape(title)}</h1>{body}</section>')


def cta_container(key: str):
    """淡藍底的行動區塊（例如首頁的「前往規劃工具」）：裡面放文字與 Streamlit 按鈕，按鈕才能在網站內切換頁面。"""
    # 水平排列、兩端對齊、窄螢幕換行（等同設計圖的 flex + space-between + wrap）
    return st.container(key=CTA_KEY + key, horizontal=True, horizontal_alignment="distribute",
                        vertical_alignment="center", wrap=True, gap="medium")


def card_container(key: str):
    """有互動元件的卡片：with card_container("controls"): ...（CSS 依 key 前綴套白底、邊框與內距）。"""
    return st.container(key=CARD_KEY_PREFIX + key)


def footer_html(lines: tuple[str, ...] | None = None) -> str:
    """頁尾：免責聲明集中在這裡；資料來源放第二行，最後接 GitHub 連結。頁面可傳入自己的頁尾文字（例如規劃工具多一行推估說明）。"""
    lines = lines or FOOTER_LINES
    *head, last = [escape(x) for x in lines]
    link = f'<a href="{REPO_URL}" target="_blank">方法與原始碼（GitHub）</a>'
    body = "".join(f"<p>{x}</p>" for x in head) + f"<p>{last}｜{link}</p>"
    return f'<footer class="ui-footer">{body}</footer>'


def set_footer(lines: tuple[str, ...]) -> None:
    """頁面要用不同的頁尾文字時呼叫（例如規劃工具多一行推估說明）；main.py 在頁面之後輸出。"""
    st.session_state[FOOTER_STATE_KEY] = tuple(lines)


def footer(lines: tuple[str, ...] | None = None) -> None:
    st.html(footer_html(lines or st.session_state.get(FOOTER_STATE_KEY)))


def stop_page() -> None:
    """取代 st.stop()：先輸出頁尾再停止。

    main.py 在頁面執行完後才輸出頁尾；頁面若直接 st.stop()，後面的頁尾就不會執行。
    也不能用 try/finally 補輸出：st.stop() 送出停止要求後，之後每個元件輸出時都會再次中止。
    """
    footer()
    st.stop()
