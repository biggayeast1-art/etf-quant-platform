"""ETF 篩選器網頁（第一版）。

這個檔案只負責「顯示」；所有計算都在 src/screener/table.py，方便測試。
啟動：.venv\\Scripts\\python -m streamlit run app/main.py
"""

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

# 讓 streamlit 找得到專案根目錄底下的 src 套件
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.screener.table import currency_view, filter_and_sort, load_screener  # noqa: E402

YEAR_OPTIONS = [3, 5, 10, 15, 20]
SORT_OPTIONS = {
    "年化報酬": "annual_return",
    "年化波動": "annual_volatility",
    "最大回撤": "max_drawdown",
    "代號": "ticker",
    "類別": "category",
}


@st.cache_data(show_spinner="計算中…")
def cached_screener(years: int):
    """同一個期間只算一次；切換幣別、類別、排序都不會重算。"""
    return load_screener(years)


st.set_page_config(page_title="ETF 篩選器", layout="wide")
st.title("美股 ETF 篩選器")
st.caption("以台灣投資人視角比較美股 ETF：同一段期間、可切換美元／新台幣計價")

# ---------- 控制項 ----------
col1, col2, col3 = st.columns([1, 1, 2])
with col1:
    years = st.selectbox("期間（年）", YEAR_OPTIONS, index=YEAR_OPTIONS.index(10))
with col2:
    currency_label = st.radio("計價幣別", ["新台幣", "美元"], horizontal=True)
    currency = "TWD" if currency_label == "新台幣" else "USD"

result = cached_screener(years)
view = currency_view(result.table, currency).reset_index()

with col3:
    all_categories = list(dict.fromkeys(view["category"]))  # 保留清單裡的順序
    categories = st.multiselect("類別（不選＝全部）", all_categories)

col4, col5, _ = st.columns([1, 1, 2])
with col4:
    sort_label = st.selectbox("排序依據", list(SORT_OPTIONS))
with col5:
    ascending = st.radio("排序方向", ["由高到低", "由低到高"], horizontal=True) == "由低到高"

table = filter_and_sort(view, categories, SORT_OPTIONS[sort_label], ascending)

# ---------- 期間說明與資料不足提醒 ----------
st.markdown(
    f"**比較期間：{result.start:%Y-%m-%d} ～ {result.end:%Y-%m-%d}（{years} 年）**　"
    "所有 ETF 都用這同一段期間計算。結束日取匯率與價格都有資料的最後一天。"
)
short = table[~table["sufficient"]]
if not short.empty:
    st.warning(
        f"{len(short)} 檔 ETF 的資料未涵蓋整段期間，指標留空、排在最後，"
        f"不會改用較短的期間計算（原因見備註欄）：{'、'.join(short['ticker'])}"
    )

# ---------- 表格 ----------
display = pd.DataFrame(
    {
        "代號": table["ticker"],
        "名稱": table["name"],
        "類別": table["category"],
        "年化報酬": table["annual_return"] * 100,
        "年化波動": table["annual_volatility"] * 100,
        "最大回撤": table["max_drawdown"] * 100,
        "回撤期間": [
            f"{p:%Y-%m-%d} → {t:%Y-%m-%d}" if pd.notna(p) and pd.notna(t) else ""
            for p, t in zip(table["mdd_peak"], table["mdd_trough"])
        ],
        "備註": table["note"],
    }
)
percent = st.column_config.NumberColumn(format="%.2f%%")
st.dataframe(
    display,
    hide_index=True,
    width="stretch",
    height=35 * (len(display) + 1) + 3,
    column_config={"年化報酬": percent, "年化波動": percent, "最大回撤": percent},
)
st.caption(f"共 {len(display)} 檔。計價幣別：{currency_label}。也可以直接點表頭排序。")

if st.button("重新讀取資料"):
    cached_screener.clear()
    st.rerun()

# ---------- 底部說明 ----------
st.divider()
st.markdown(
    """
**說明**
- 資料來源：ETF 價格來自 Yahoo Finance（yfinance）；美元兌新台幣匯率來自 FRED 序列 DEXTAUS（聯準會 H.10 紐約中午匯率）。
- 報酬使用還原權值價格，**假設配息全額再投入、未扣股息預扣稅**（台灣投資人實際須預扣 30%），也未計手續費與匯差，實際報酬會較低。
- 新台幣報酬 = (1 + 美元報酬) × (1 + 匯率變動) − 1。年化報酬以日曆天換算；年化波動 = 日報酬標準差 × √252。
- ETF 清單是以「今天還存在、規模夠大」的 ETF 挑選，有**倖存者偏差**：已下市或表現差而被淘汰的 ETF 不在比較範圍內。
- 本頁僅供學習與研究，**不構成任何投資建議**。
"""
)
