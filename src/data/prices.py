"""ETF 歷史價格抓取模組。

資料來源：Yahoo Finance（透過 yfinance 套件）。
每檔 ETF 存成一個 CSV：data/prices/{TICKER}.csv

欄位說明：
    open, high, low, close  原始價格（yfinance 已做分割調整，但「未」做配息調整）
    adj_close               還原權值價格（分割＋配息都調整），算報酬率用這欄
    volume                  成交量
    dividends               當日除息的每股配息（美元），之後算股息預扣稅會用到
    stock_splits            當日分割比例（0 代表沒有分割）

為什麼同時保留 close、adj_close 和 dividends？
    adj_close 假設配息「全額」再投入，但台灣投資人實際只拿到扣掉 30% 預扣稅後的配息。
    保留原始 close 與 dividends，階段 2 的回測就能自己算「稅後」報酬，而不是被 adj_close 綁死。

執行方式（在專案根目錄）：
    .venv\\Scripts\\python -m src.data.prices SPY QQQ VTI
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
import yfinance as yf

# 專案根目錄 = 本檔案往上三層（src/data/prices.py -> 專案根目錄）
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "prices"
DEFAULT_START = "2000-01-01"

# yfinance 原始欄位名稱 -> 本專案統一使用的 snake_case 名稱
COLUMN_MAP = {
    "Open": "open",
    "High": "high",
    "Low": "low",
    "Close": "close",
    "Adj Close": "adj_close",
    "Volume": "volume",
    "Dividends": "dividends",
    "Stock Splits": "stock_splits",
}
REQUIRED_COLUMNS = list(COLUMN_MAP.values())


def fetch_prices(ticker: str, start: str = DEFAULT_START, end: str | None = None) -> pd.DataFrame:
    """從 Yahoo Finance 下載單一 ETF 的日線資料，回傳清理後的 DataFrame。

    end 為 None 代表抓到最新一天。注意 yfinance 的 end 是「不包含」當天。
    """
    raw = yf.Ticker(ticker).history(
        start=start,
        end=end,
        auto_adjust=False,  # False 才會同時拿到原始 Close 與 Adj Close
        actions=True,       # 一併拿配息與分割資料
    )
    if raw.empty:
        raise ValueError(f"抓不到 {ticker} 的資料，請確認代號是否正確或網路是否正常")
    return clean_prices(raw)


def clean_prices(raw: pd.DataFrame) -> pd.DataFrame:
    """把 yfinance 的原始資料整理成統一格式。

    這個函式不連網路，所以可以用假資料做單元測試。
    """
    df = raw.rename(columns=COLUMN_MAP)

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"資料缺少必要欄位：{missing}")
    df = df[REQUIRED_COLUMNS].copy()

    # 日期索引：去掉時區（yfinance 會帶美東時區），只保留日期
    index = pd.to_datetime(df.index)
    if index.tz is not None:
        index = index.tz_localize(None)
    df.index = index.normalize()
    df.index.name = "date"

    df = df.sort_index()
    df = df[~df.index.duplicated(keep="last")]  # 同一天重複時保留最後一筆
    df = df.dropna(subset=["adj_close"])         # 沒有還原價的列沒法算報酬，直接丟掉

    df[["dividends", "stock_splits"]] = df[["dividends", "stock_splits"]].fillna(0.0)

    if (df["adj_close"] <= 0).any():
        raise ValueError("adj_close 出現小於等於 0 的價格，資料可能有誤")
    return df


def save_prices(df: pd.DataFrame, ticker: str, data_dir: Path = DEFAULT_DATA_DIR) -> Path:
    """把價格存成 CSV，回傳檔案路徑。"""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / f"{ticker.upper()}.csv"
    df.to_csv(path)
    return path


def load_prices(ticker: str, data_dir: Path = DEFAULT_DATA_DIR) -> pd.DataFrame:
    """從本地 CSV 讀回價格；檔案不存在會丟出 FileNotFoundError。"""
    path = Path(data_dir) / f"{ticker.upper()}.csv"
    return pd.read_csv(path, index_col="date", parse_dates=["date"])


def get_prices(
    ticker: str,
    start: str = DEFAULT_START,
    end: str | None = None,
    data_dir: Path = DEFAULT_DATA_DIR,
    refresh: bool = False,
) -> pd.DataFrame:
    """取得價格的主要入口：本地有檔案就讀檔，沒有（或 refresh=True）才上網下載並存檔。

    之後回測、篩選器都呼叫這個函式，不用管資料是從哪來的。
    快取一律存完整歷史（DEFAULT_START 起），回傳時才依 start/end 切片；
    否則第一次只要求近幾年時，會把不完整的資料存成快取，之後的長期比較就會被誤判為「資料不足」。
    """
    path = Path(data_dir) / f"{ticker.upper()}.csv"
    if path.exists() and not refresh:
        df = load_prices(ticker, data_dir)
    else:
        df = fetch_prices(ticker, start=DEFAULT_START)
        save_prices(df, ticker, data_dir)
    # 回傳時依 start/end 切片（快取檔可能比要求的期間更長）
    # end 和 yfinance 一致採「不包含」
    mask = df.index >= pd.Timestamp(start)
    if end is not None:
        mask &= df.index < pd.Timestamp(end)
    return df[mask]


def main() -> None:
    # 刻意不提供 --start/--end：這裡存的是快取，必須是完整歷史，需要較短期間時用 get_prices() 切片
    parser = argparse.ArgumentParser(description="下載 ETF 還原權值歷史價格（2000 年起完整歷史）到 data/prices/")
    parser.add_argument("tickers", nargs="+", help="ETF 代號，例如 SPY QQQ VTI")
    args = parser.parse_args()

    for ticker in args.tickers:
        df = fetch_prices(ticker, start=DEFAULT_START)
        path = save_prices(df, ticker)
        n_div = int((df["dividends"] > 0).sum())
        print(
            f"{ticker.upper():<5} {len(df):>5} 筆  "
            f"{df.index[0]:%Y-%m-%d} ~ {df.index[-1]:%Y-%m-%d}  "
            f"配息 {n_div} 次  -> {path.relative_to(PROJECT_ROOT)}"
        )


if __name__ == "__main__":
    main()
