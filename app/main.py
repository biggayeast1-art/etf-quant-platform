"""網站入口（2-8 起為多頁網站）：分成「工具」與「研究結論」兩類頁面。

各頁面在 app/views/；計算邏輯在 src/（方便測試），頁面只負責顯示。
啟動：.venv\\Scripts\\python -m streamlit run app/main.py
"""

import sys
from pathlib import Path

import streamlit as st

# 讓 streamlit 找得到專案根目錄底下的 src 套件
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

VIEWS = Path(__file__).resolve().parent / "views"

st.set_page_config(page_title="美股 ETF 量化平台（台灣投資人視角）", layout="wide")
pages = {
    "工具": [
        st.Page(VIEWS / "screener.py", title="ETF 篩選器", default=True),
        st.Page(VIEWS / "backtest.py", title="回測工具"),
        st.Page(VIEWS / "planning.py", title="投資規劃（結果範圍與途徑）"),
    ],
    "研究結論": [
        st.Page(VIEWS / "findings.py", title="研究結論"),
        st.Page(VIEWS / "robustness.py", title="穩健性檢查"),
    ],
}
st.navigation(pages).run()
