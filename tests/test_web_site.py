"""全站共用文字（src/web/site.py）與共用樣式元件（app/ui.py）。"""

import json

from app.ui import card_html, footer_html, note_html, strong
from src.web.site import DISCLAIMER, REPO_URL, footer_lines, price_end_date


def test_price_end_date_reads_manifest(tmp_path):
    (tmp_path / "ranges").mkdir()
    (tmp_path / "ranges" / "manifest.json").write_text(json.dumps({"end": "2026-11-27"}), encoding="utf-8")
    assert price_end_date(tmp_path) == "2026-11-27"
    assert footer_lines(tmp_path) == (DISCLAIMER, "資料：Yahoo Finance、FRED、元大投信、中央銀行｜價格截至 2026-11-27")


def test_footer_without_results_omits_date(tmp_path):
    assert price_end_date(tmp_path) is None
    assert footer_lines(tmp_path)[1] == "資料：Yahoo Finance、FRED、元大投信、中央銀行"


def test_footer_text_matches_design():
    """設計圖 home.dc.html 的頁尾文字逐字照用；全形標點。"""
    assert DISCLAIMER == "以上是過去資料的整理，不代表未來的結果，也不構成投資建議。成本與稅率是目前的假設，套用在過去的資料上。"
    html = footer_html(footer_lines())
    assert "價格截至 2026-11-27" in html and REPO_URL in html and "方法與原始碼（GitHub）" in html


def test_ui_html_escapes_text():
    html = card_html("A&B <x>", "每月 " + strong("17.6 個百分點"))
    assert "A&amp;B &lt;x&gt;" in html
    assert '<strong class="ui-strong">17.6 個百分點</strong>' in html
    assert "&lt;script&gt;" in note_html("提醒", "<script>")
