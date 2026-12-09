"""回測結果：每日淨值、持股、交易紀錄、配息紀錄、入金紀錄，以及完整設定（可重現）。"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from src.backtest.config import BacktestConfig

TRADE_COLUMNS = [
    "date", "ticker", "side", "shares", "price", "fill_price", "value_usd",
    "commission_usd", "slippage_usd", "usd_twd", "reason",
]
DIVIDEND_COLUMNS = [
    "date", "ticker", "shares_held", "per_share", "gross_usd", "tax_usd", "net_usd",
    "tax_rate", "usd_twd", "reinvested_shares",
]
DEPOSIT_COLUMNS = ["date", "amount_twd", "usd_twd", "rate_used", "amount_usd", "fx_cost_twd"]


@dataclass
class BacktestResult:
    strategy_name: str
    config: BacktestConfig
    daily: pd.DataFrame  # index=date：cash_usd、holdings_usd、nav_usd、usd_twd、nav_twd
    positions: pd.DataFrame  # index=date，每欄一檔的股數（收盤後）
    trades: pd.DataFrame  # TRADE_COLUMNS
    dividends: pd.DataFrame  # DIVIDEND_COLUMNS
    deposits: pd.DataFrame  # DEPOSIT_COLUMNS

    def total_return(self, currency: str = "USD") -> float:
        """單筆投入的總報酬（2-3 加入定期定額後改用 TWR／XIRR）。

        TWD：以「投入的新台幣本金」為基準，所以換匯價差會反映在報酬裡。
        USD：以「換到的美元」為基準；換匯價差是新台幣這一側才有的成本，不影響美元報酬。
        """
        if len(self.deposits) != 1:
            raise NotImplementedError("有多筆入金時請用 TWR／XIRR（2-3）")
        if currency == "TWD":
            nav = self.daily["nav_twd"].dropna()
            return float(nav.iloc[-1] / self.deposits["amount_twd"].iloc[0] - 1)
        if currency == "USD":
            return float(self.daily["nav_usd"].iloc[-1] / self.deposits["amount_usd"].iloc[0] - 1)
        raise ValueError(f"currency 必須是 USD 或 TWD，收到 {currency!r}")

    def cost_summary(self) -> dict[str, float]:
        """各項成本合計，以新台幣計（各筆用發生當時的匯率換算）。"""
        t, d = self.trades, self.dividends
        return {
            "commission_twd": float((t["commission_usd"] * t["usd_twd"]).sum()),
            "slippage_twd": float((t["slippage_usd"] * t["usd_twd"]).sum()),
            "fx_spread_twd": float(self.deposits["fx_cost_twd"].sum()),
            "withholding_tax_twd": float((d["tax_usd"] * d["usd_twd"]).sum()),
        }
