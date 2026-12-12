"""全站共用的文字（頁尾）。

頁尾出現在每一頁，所以不放資料日期：各頁的資料期間不同（規劃工具用固定的研究結束日、回測工具用最新下載的價格），
放在頁尾會讓人以為有錯；日期留在各頁自己的說明裡。
"""

from __future__ import annotations

REPO_URL = "https://github.com/biggayeast1-art/etf-quant-platform"

DATA_DISCLAIMER = "以上是過去資料的整理，不代表未來的結果，也不構成投資建議。成本與稅率是目前的假設，套用在過去的資料上。"
NOT_ADVICE = ("本站為個人學習作品，作者不是證券投資顧問，內容不構成任何有價證券的推介或買賣建議；"
              "作者與文中提到的 ETF 及其發行商沒有任何關係。")
DISCLAIMER = DATA_DISCLAIMER + NOT_ADVICE  # 頁尾第一行；規劃工具在兩句之間插入通膨說明（見 planner.PLANNING_FOOTER）
SOURCES = "資料：Yahoo Finance（ETF 價格）、FRED（匯率 DEXTAUS、美元利率 DTB3）、中央銀行（商業本票利率）、元大投信（00646 淨值）"
FOOTER_LINES = (DISCLAIMER, SOURCES)  # 第二行後面由畫面接上「｜方法與原始碼（GitHub）」連結
