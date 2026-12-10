"""三條途徑的價格資料：下載後的清理規則（3-2 資料檢查的結論，寫成程式才能測試、不會忘記）。

    途徑 1  VOO（主要）、SPY（敏感度）  紐約掛牌、美元計價、有配息（投資人層級預扣 30%）
    途徑 2  00646.TW 元大 S&P 500       台灣掛牌、新台幣計價、不配息（基金層級的稅已反映在價格）
    途徑 3  CSPX.L iShares Core S&P 500 倫敦掛牌、美元計價、累積型（基金層級的稅已反映在價格）

清理規則（皆在 tests/test_routes_data.py 鎖定）：
    - 00646：Yahoo 在掛牌前 8 天有成交量 0 的資料（價格在發行價 20 元附近，應是募集期間的淨值，不是成交價）
      → 從第一個成交量 > 0 的日子開始（2015-12-14，掛牌首日）。
    - CSPX：2010～2014 年成交稀少（大量成交量 0、收盤價連續不動、開高低收不一致）→ 只用 2015 年以後。
      2015 年後仍有少數幾天的開盤價在當日高低之外，所以途徑比較一律用收盤價成交（next_close）。
    - VOO：Yahoo 在 2013-10-24 有一筆錯誤的 0.5 分割；回測引擎本來就不讀 stock_splits，不受影響。
"""

from __future__ import annotations

import pandas as pd

ROUTE_TICKERS = {"route1": "VOO", "route1_alt": "SPY", "route2": "00646.TW", "route3": "CSPX.L"}
CSPX_RELIABLE_FROM = pd.Timestamp("2015-01-01")


def trim_pre_listing(df: pd.DataFrame) -> pd.DataFrame:
    """去掉第一筆有成交量之前的資料（掛牌前的假價格）。"""
    traded = df.index[df["volume"] > 0]
    if len(traded) == 0:
        raise ValueError("整段資料都沒有成交量")
    return df.loc[traded[0]:]


def clean_route_prices(ticker: str, df: pd.DataFrame) -> pd.DataFrame:
    """依標的套用 3-2 的清理規則；其他標的原樣回傳。"""
    if ticker == "00646.TW":
        return trim_pre_listing(df)
    if ticker == "CSPX.L":
        return df.loc[df.index >= CSPX_RELIABLE_FROM]
    return df


def load_route_prices(tickers: list[str]) -> dict[str, pd.DataFrame]:
    """從本地快取（沒有就下載到 data/prices）讀入並清理。"""
    from src.data.prices import get_prices

    return {t: clean_route_prices(t, get_prices(t)) for t in tickers}


def common_start(prices: dict[str, pd.DataFrame]) -> pd.Timestamp:
    """三條途徑都有資料的第一天（各自清理之後）。"""
    return max(df.index[0] for df in prices.values())
