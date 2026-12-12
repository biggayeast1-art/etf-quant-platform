"""網站入口（3-4 起）：頂部導覽列五項——首頁、規劃工具、回測工具、ETF 篩選器、研究方法（下拉：研究結論、穩健性檢查）。

各頁面在 app/views/；計算邏輯在 src/（方便測試），頁面只負責顯示；共用樣式在 app/ui.py。
啟動：.venv\\Scripts\\python -m streamlit run app/main.py
"""

import sys
from pathlib import Path

import streamlit as st

# 讓 streamlit 找得到專案根目錄底下的 src、app 套件
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.ui import FOOTER_STATE_KEY, apply_style, footer  # noqa: E402  （要先把專案根目錄加進 sys.path）

VIEWS = Path(__file__).resolve().parent / "views"
SITE_TITLE = "美股 ETF 研究室｜台灣投資人視角"

st.set_page_config(page_title=SITE_TITLE, layout="wide")
apply_style()
pages = {
    # 空白分組名稱：頂部導覽列直接顯示頁名；「研究方法」分組在頂部會變成下拉選單
    "": [
        st.Page(VIEWS / "home.py", title="首頁", default=True),
        st.Page(VIEWS / "planning.py", title="規劃工具"),
        st.Page(VIEWS / "backtest.py", title="回測工具"),
        st.Page(VIEWS / "screener.py", title="ETF 篩選器"),
    ],
    "研究方法": [
        st.Page(VIEWS / "findings.py", title="研究結論"),
        st.Page(VIEWS / "robustness.py", title="穩健性檢查"),
    ],
}
st.session_state.pop(FOOTER_STATE_KEY, None)  # 上一頁設定的頁尾文字不帶到這一頁
st.navigation(pages, position="top").run()
footer()
