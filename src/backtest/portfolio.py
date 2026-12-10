"""帳戶狀態：現金（帳戶幣別）與各檔股數。

台灣投資人以新台幣入金：美元帳戶（複委託、海外券商）入金時換成美元，之後只持有美元；
新台幣帳戶（台股）不換匯（3-2）。新台幣淨值 = 帳戶淨值 × 當日匯率（新台幣帳戶為 1），由引擎每天記錄。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Portfolio:
    cash: float = 0.0
    shares: dict[str, float] = field(default_factory=dict)

    def held(self) -> list[str]:
        """目前有持股的代號（排序固定，確保每次執行順序一樣）。"""
        return sorted(t for t, s in self.shares.items() if s > 0)

    def market_value(self, prices: dict[str, float]) -> float:
        return sum(self.shares[t] * prices[t] for t in self.held())

    def nav(self, prices: dict[str, float]) -> float:
        """淨值 = 現金 + 持股市值。"""
        return self.cash + self.market_value(prices)

    def copy(self) -> Portfolio:
        return Portfolio(self.cash, dict(self.shares))
