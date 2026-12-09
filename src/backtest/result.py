"""回測結果：每日淨值、持股、交易紀錄、配息紀錄，以及完整設定（可重現）。"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from src.backtest.config import BacktestConfig

TRADE_COLUMNS = ["date", "ticker", "side", "shares", "price", "value_usd", "usd_twd", "reason"]
DIVIDEND_COLUMNS = ["date", "ticker", "shares_held", "per_share", "gross_usd", "tax_usd", "net_usd", "reinvested_shares"]


@dataclass
class BacktestResult:
    strategy_name: str
    config: BacktestConfig
    daily: pd.DataFrame  # index=date：cash_usd、holdings_usd、nav_usd、usd_twd、nav_twd
    positions: pd.DataFrame  # index=date，每欄一檔的股數（收盤後）
    trades: pd.DataFrame  # TRADE_COLUMNS
    dividends: pd.DataFrame  # DIVIDEND_COLUMNS

    def total_return(self, currency: str = "USD") -> float:
        col = {"USD": "nav_usd", "TWD": "nav_twd"}[currency]
        nav = self.daily[col].dropna()
        return float(nav.iloc[-1] / nav.iloc[0] - 1)
