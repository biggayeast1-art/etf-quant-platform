"""全站共用文字（src/web/site.py）與共用樣式元件（app/ui.py）。"""

from app.ui import card_html, footer_html, note_html, strong
from src.web.site import DISCLAIMER, FOOTER_LINES, REPO_URL


def test_footer_text_matches_design():
    """設計圖的頁尾文字逐字照用；頁尾不放資料日期（各頁資料期間不同）。"""
    assert DISCLAIMER == ("以上是過去資料的整理，不代表未來的結果，也不構成投資建議。成本與稅率是目前的假設，套用在過去的資料上。"
                          "本站為個人學習作品，作者不是證券投資顧問，內容不構成任何有價證券的推介或買賣建議；"
                          "作者與文中提到的 ETF 及其發行商沒有任何關係。")
    html = footer_html(FOOTER_LINES)
    assert "<p>資料：Yahoo Finance（ETF 價格）、FRED（匯率 DEXTAUS、美元利率 DTB3）、中央銀行（商業本票利率）、元大投信（00646 淨值）｜<a " in html
    assert REPO_URL in html and "方法與原始碼（GitHub）" in html and "截至" not in html


def test_footer_accepts_page_lines():
    html = footer_html(("第一行", "第二行", "第三行"))
    assert html.count("<p>") == 3 and "<p>第三行｜<a " in html


def test_ui_html_escapes_text():
    html = card_html("A&B <x>", "每月 " + strong("17.6 個百分點"))
    assert "A&amp;B &lt;x&gt;" in html
    assert '<strong class="ui-strong">17.6 個百分點</strong>' in html
    assert "&lt;script&gt;" in note_html("提醒", "<script>")


def test_css_has_no_angle_brackets_inside_style():
    """CSS 註解裡若寫了「<p>」之類的字，st.html 的 HTML 清理會把它當成標籤，整段樣式失效（3-4 實際發生過）。"""
    from app.ui import CSS

    inner = CSS.strip().removeprefix("<style>").removesuffix("</style>")
    assert "<" not in inner


def test_highlighted_numbers_do_not_wrap():
    """重點數字（例如「84～97%」）不可在卡片裡被拆成兩行。"""
    import re

    from app.ui import CSS

    rule = re.search(r"^\.ui-strong \{([^}]*)\}", CSS, re.MULTILINE)
    assert rule and "white-space: nowrap" in rule.group(1)


def test_readme_disclaimer_matches_site_footer():
    """README 的免責聲明要和網站頁尾一字不差。"""
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    assert f"## 免責聲明\n{DISCLAIMER}" in readme
