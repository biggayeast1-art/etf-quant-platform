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

from src.web.site import REPO_URL, footer_lines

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

CSS = f"""
<style>
/* 內容最大寬度約 1120px（Streamlit 只有 736px 窄版與滿版兩種） */
[data-testid="stMainBlockContainer"] {{ max-width: {CONTENT_WIDTH}; padding-top: 6rem; padding-bottom: 2rem;  /* 頂部導覽列約 56px 高 */ }}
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
.ui-strong {{ color: {PRIMARY}; font-weight: 700; }}
.ui-eyebrow {{ margin: 0; font-size: 14px; font-weight: 500; color: {PRIMARY}; letter-spacing: 0.04em; }}
.ui-lead {{ margin: 0; font-size: 16px; line-height: 1.7; color: {TEXT_MUTED}; }}
.ui-note {{ background: {NOTE_BG}; border: 1px solid {NOTE_BORDER}; border-radius: 12px; padding: 24px 28px;
           display: flex; flex-direction: column; gap: 8px; }}
.ui-note h2 {{ margin: 0; font-size: 18px; font-weight: 700; color: {NOTE_TITLE}; }}
.ui-note p {{ margin: 0; font-size: 15px; line-height: 1.7; color: {NOTE_TEXT}; }}
.ui-footer {{ border-top: 1px solid {BORDER}; margin-top: 48px; padding-top: 24px; display: flex;
             flex-direction: column; gap: 6px; font-size: 13px; line-height: 1.7; color: {TEXT_MUTED}; }}
.ui-footer p {{ margin: 0; }}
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
    if eyebrow:
        st.html(f'<p class="ui-eyebrow">{escape(eyebrow)}</p>')
    st.title(title)
    if lead:
        st.html(f'<p class="ui-lead">{escape(lead)}</p>')


def card_container(key: str):
    """有互動元件的卡片：with card_container("controls"): ...（CSS 依 key 前綴套白底、邊框與內距）。"""
    return st.container(key=CARD_KEY_PREFIX + key)


def footer_html(lines: tuple[str, ...] | None = None) -> str:
    """頁尾：免責聲明集中在這裡；資料來源與日期放第二行，最後接 GitHub 連結。"""
    lines = lines or footer_lines()
    *head, last = [escape(x) for x in lines]
    link = f'<a href="{REPO_URL}" target="_blank">方法與原始碼（GitHub）</a>'
    body = "".join(f"<p>{x}</p>" for x in head) + f"<p>{last}｜{link}</p>"
    return f'<footer class="ui-footer">{body}</footer>'


def footer(lines: tuple[str, ...] | None = None) -> None:
    st.html(footer_html(lines))
