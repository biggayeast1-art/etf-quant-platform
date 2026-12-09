"""策略介面、買進持有與定期定額策略。

策略只做一件事：在 t 日收盤後，看著「截至 t 日」的資料與目前持倉，決定 t+1 要做什麼。
下單、成交、配息、入金都由引擎負責，策略不碰現金與股數，也拿不到未來資料。

on_day() 回傳三種之一：
    dict {代號: 權重}   目標權重：把整個帳戶調整到這個權重（會有賣有買）；
                        權重 >= 0、總和 <= 1，剩下的留在現金；沒列到的持股視為出清
    CashBuy({代號: 比例}) 只用「現金」照比例買進，不賣任何持股（定期定額用，手續費用 dca_commission）
    None                維持現狀，不下新單
策略只在需要調整的日子回傳指令，其他日子回傳 None。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from src.backtest.market import MarketView
from src.backtest.portfolio import Portfolio


@dataclass(frozen=True)
class CashBuy:
    """用現金照比例買進：例如 CashBuy({"SPY": 1.0}) = 把全部現金買 SPY。

    比例總和 <= 1，剩下的留在現金。定期定額的本意是「把新進來的錢買進去」，
    所以不能用目標權重（那會順便賣出、重新調整既有持股，變成再平衡策略）。
    """

    weights: dict[str, float]


class Strategy(Protocol):
    name: str

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | CashBuy | None: ...


def _normalize(weights: dict[str, float] | str) -> dict[str, float]:
    if isinstance(weights, str):
        weights = {weights: 1.0}
    return {t.upper(): float(w) for t, w in weights.items()}


def _label(weights: dict[str, float]) -> str:
    return "＋".join(f"{t} {w:.0%}" for t, w in weights.items())


class BuyAndHold:
    """第一天買進指定權重，之後永遠不動（配息依引擎設定處理）。

    不用「是否已經買過」的內部狀態，而是看 view.is_first_day：
    同一個策略物件重跑多次，結果也完全相同。
    """

    def __init__(self, weights: dict[str, float] | str = "SPY") -> None:
        self.weights = _normalize(weights)
        self.name = "買進持有 " + _label(self.weights)

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | None:
        return dict(self.weights) if view.is_first_day else None


class DollarCostAveraging:
    """定期定額：每次入金的當天，用現金照比例買進。

    入金日是帳戶設定（每月第一個交易日），事先就知道，所以前一個交易日收盤時
    view.contribution_tomorrow 為 True → 回傳 CashBuy，隔天（入金日）錢一進來就買。
    第一天若帳上已有現金（期初投入），也一起買進。其他日子回傳 None。
    """

    def __init__(self, weights: dict[str, float] | str = "SPY") -> None:
        self.weights = _normalize(weights)
        self.name = "定期定額 " + _label(self.weights)

    def on_day(self, view: MarketView, portfolio: Portfolio) -> CashBuy | None:
        if view.contribution_tomorrow or (view.is_first_day and portfolio.cash_usd > 0):
            return CashBuy(dict(self.weights))
        return None
