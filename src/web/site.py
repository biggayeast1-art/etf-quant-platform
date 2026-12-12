"""全站共用的文字（頁尾）。

頁尾出現在每一頁，所以不放資料日期：各頁的資料期間不同（規劃工具用固定的研究結束日、回測工具用最新下載的價格），
放在頁尾會讓人以為有錯；日期留在各頁自己的說明裡。
"""

from __future__ import annotations

REPO_URL = "https://github.com/biggayeast1-art/etf-quant-platform"

DISCLAIMER = "以上是過去資料的整理，不代表未來的結果，也不構成投資建議。成本與稅率是目前的假設，套用在過去的資料上。"
SOURCES = "資料：Yahoo Finance、FRED、元大投信、中央銀行"
FOOTER_LINES = (DISCLAIMER, SOURCES)  # 第二行後面由畫面接上「｜方法與原始碼（GitHub）」連結
