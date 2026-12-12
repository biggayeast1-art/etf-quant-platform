"""回測工具、篩選器共用：開頁時準備價格、匯率、利率（src/data/sync.py），顯示等待說明與備份資料提醒。"""

import streamlit as st

from src.data.sync import SyncStatus, data_stamp, needs_download, sync_market_data

# 第一次開啟（沒有任何資料）的實測秒數：下載 24 檔價格＋匯率＋兩種利率，再算完頁面。
# 2026-12-12 本機實測（沒有 data/ 時開頁到算完）：回測工具 12.4～12.9 秒、篩選器 12.1～12.4 秒，取 13 秒。
# 2026-12-12 Streamlit Cloud 重啟後實測：回測工具從開網址到算完 14.0 秒（約 5 秒是 app 啟動，之後出現等待說明，下載與計算約 9 秒），和 13 秒接近，不改。
FIRST_LOAD_SECONDS = 13
WAIT_TEXT = f"正在下載最新價格資料，第一次開啟約需 {FIRST_LOAD_SECONDS} 秒"

# 價格全部下載失敗（本地也沒有檔案）時的說明（2026-12-12 使用者確認的文字）
_AFTER = ("價格資料來自 Yahoo Finance，短時間內請求太多時會被暫時限制，通常過幾分鐘再重新整理本頁就能恢復。"
          "首頁、規劃工具和研究方法使用事先算好的結果，不受影響。")
NO_PRICES_BACKTEST = "暫時下載不到價格資料，回測工具目前無法使用。" + _AFTER
NO_PRICES_SCREENER = "暫時下載不到價格資料，篩選器目前無法顯示。" + _AFTER


def ensure_market_data(tickers: list[str]) -> tuple[SyncStatus, str]:
    """資料缺少或超過一天：下載（顯示等待說明）；否則直接用現有檔案。回傳 (狀態, 資料版本戳記)。

    戳記是資料檔的最後修改時間，當作頁面計算快取的鍵：資料更新後自動重算。"""
    if needs_download(tickers):
        with st.spinner(WAIT_TEXT):
            status = sync_market_data(tickers)
    else:
        status = sync_market_data(tickers)  # 不會下載；仍檢查是否在用備份檔
    return status, data_stamp(tickers)


def no_prices(status: SyncStatus, tickers: list[str]) -> bool:
    """清單內每一檔都沒有價格檔：下載全部失敗（或從來沒下載過又不能連網路）。"""
    return len(status.failed_tickers) == len(tickers)


def show_backup_notice(status: SyncStatus) -> None:
    """有序列在用備份檔時，標示「使用備份資料，截至某日」。"""
    for label, last in status.backups.items():
        st.caption(f"{label}：使用備份資料，截至 {last}。")
