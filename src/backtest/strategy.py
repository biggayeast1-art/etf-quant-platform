"""策略介面與買進持有策略。

策略只做一件事：在 t 日收盤後，看著「截至 t 日」的資料與目前持倉，決定目標權重。
下單、成交、配息都由引擎負責，策略不碰現金與股數，也拿不到未來資料。

on_day() 回傳：
    dict {代號: 權重}  新的目標（權重 >= 0、總和 <= 1，剩下的留在現金；沒列到的持股視為出清）
    None              維持現狀，不下新單
"""

from __future__ import annotations

from typing import Protocol

from src.backtest.market import MarketView
from src.backtest.portfolio import Portfolio


class Strategy(Protocol):
    name: str

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | None: ...


class BuyAndHold:
    """第一天買進指定權重，之後永遠不動（配息依引擎設定處理）。

    不用「是否已經買過」的內部狀態，而是看 view.is_first_day：
    同一個策略物件重跑多次，結果也完全相同。
    """

    def __init__(self, weights: dict[str, float] | str = "SPY") -> None:
        if isinstance(weights, str):
            weights = {weights: 1.0}
        self.weights = {t.upper(): float(w) for t, w in weights.items()}
        self.name = "買進持有 " + "＋".join(f"{t} {w:.0%}" for t, w in self.weights.items())

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | None:
        return dict(self.weights) if view.is_first_day else None
