"""策略介面、買進持有與定期定額策略。

策略只做一件事：在 t 日收盤後，看著「截至 t 日」的資料與目前持倉，決定 t+1 要做什麼。
下單、成交、配息、入金都由引擎負責，策略不碰現金與股數，也拿不到未來資料。

on_day() 回傳三種之一：
    dict {代號: 權重}   目標權重：把整個帳戶調整到這個權重（會有賣有買）；
                        權重 >= 0、總和 <= 1，剩下的留在現金；沒列到的持股視為出清
    CashBuy({代號: 比例}) 只用「現金」照比例買進，不賣任何持股（定期定額用，手續費用 dca_commission）
    CashBuy({代號: 目標權重}, to_target=True)
                        只用現金買、不賣，但優先補「低於目標」的部位（入金再平衡，手續費用一般下單）
    KeepTargets({代號: 權重}, keep)
                        部分調整（2-7）：keep 裡的持股股數完全不動，其餘部位用「淨值 − 保留部位市值」照權重分配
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

    to_target=True（入金再平衡）：weights 是整個帳戶的目標權重。成交當下，引擎用實際現金與成交價計算
    每檔「目標金額 − 目前市值」的缺口，先補缺口（現金不夠就依缺口比例分配），補滿後剩下的現金照權重分配。
    放在引擎做，是因為策略在 t 日收盤還不知道 t+1 實際換到多少美元、成交價是多少。
    手續費用一般下單：券商定期定額是「每檔固定金額」的扣款計畫，做不到每月依偏離改變分配，實務上是手動下單。
    """

    weights: dict[str, float]
    to_target: bool = False


@dataclass(frozen=True)
class KeepTargets:
    """只動「要換的」部位：keep 裡的持股股數不動；沒列在 weights 的其他持股出清；
    weights 中不在 keep 的標的，分配「淨值 − keep 部位市值」（依彼此的權重比例）。

    用途：動能「不重設等權重」——選股沒變的部位任其漂移，只把被換掉的賣掉、買進新入選的。
    若用一般目標權重，策略在 t 日收盤算出「維持現狀」的權重，到 t+1 開盤價格已變，
    繼續持有的部位會被微調，產生不該有的小額交易。金額在成交當下才算，原因同 CashBuy(to_target=True)。
    與目標權重相同，新指令會取代待執行的配息再投入：保留部位的配息現金併入預算、分給新買進的標的
    （若這次只賣不買，配息現金留在帳上直到下一張單；動能策略只有「可入選標的不足」時才會發生）。
    """

    weights: dict[str, float]
    keep: frozenset[str] = frozenset()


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


PERIOD_FREQ = {"M": "M", "Q": "Q", "Y": "Y"}
PERIOD_LABEL = {"M": "每月", "Q": "每季", "Y": "每年"}


class Rebalance:
    """固定比例再平衡（2-4）。三種方式：

    every="M"/"Q"/"Y"  定期：明天是新的一月／季／年的第一個交易日 → 今天收盤發出目標權重，明天完整再平衡
    band=0.05          偏離門檻：任一檔 |目前權重 − 目標| > band（絕對百分點）→ 隔天完整再平衡
    cash_flow=True     入金再平衡（定期定額用，需搭配 band）：只在入金前一天檢查；
                       估算「新現金全部補給偏低部位」之後若仍有一檔偏離超過 band → 完整再平衡（會賣出），
                       否則只用新現金補缺口、不賣（CashBuy to_target）。兩次入金之間不檢查偏離，
                       月中大跌要等下次入金才處理。

    規則：
    - 偏離的分母只算「持股市值」，不含現金：閒置現金（例如保守門檻下累積的入金）是入金時點造成的，
      不是資產配置的偏離，不可觸發再平衡。
    - 門檻觸發時，若需要的交易金額 < view.min_trade_usd（引擎反正不會成交），不觸發；
      否則會每天發出做不到的單（還會每天取消配息再投入）。
    - 定期定額模式下（cash_flow=False），入金日剛好是再平衡日或門檻觸發日：以完整再平衡為準，
      新現金一併納入目標權重；其他入金日照目標比例買新現金（CashBuy，等同一般定期定額）。
    - 第一天帳上有現金 → 照目標權重建倉。
    - 定期再平衡日一律發出目標（不看偏離大小），金額太小的調整由引擎的門檻略過。
    權重總和必須是 1（再平衡的對象是全部資產）。不看內部狀態，只看 view 與持倉：同一物件重跑結果相同。
    """

    def __init__(
        self,
        weights: dict[str, float],
        every: str | None = None,
        band: float | None = None,
        cash_flow: bool = False,
    ) -> None:
        self.weights = _normalize(weights)
        if abs(sum(self.weights.values()) - 1) > 1e-9 or any(w < 0 for w in self.weights.values()):
            raise ValueError(f"再平衡的權重必須 >= 0 且總和為 1：{self.weights}")
        if every is not None and every not in PERIOD_FREQ:
            raise ValueError(f"every 只能是 M、Q、Y：{every}")
        if band is not None and band <= 0:
            raise ValueError("band 必須 > 0")
        if cash_flow and (band is None or every is not None):
            raise ValueError("入金再平衡（cash_flow）需要 band，且不可同時設定 every")
        if every is None and band is None:
            raise ValueError("至少要設定 every 或 band（不再平衡請用 BuyAndHold／DollarCostAveraging）")
        self.every, self.band, self.cash_flow = every, band, cash_flow
        parts = []
        if every:
            parts.append(f"{PERIOD_LABEL[every]}再平衡")
        if band:
            parts.append(("入金再平衡" if cash_flow else "門檻再平衡") + f" ±{band:.0%}")
        self.name = "、".join(parts) + " " + _label(self.weights)

    # ---------- 判斷 ----------
    def _values(self, view: MarketView, portfolio: Portfolio) -> dict[str, float]:
        """各檔持股市值（今天收盤，缺價用最近收盤），含目標以外的持股（目標權重 0）。"""
        names = sorted(set(self.weights) | set(portfolio.held()))  # 排序：加總順序固定（集合順序隨程序而變）
        return {t: portfolio.shares.get(t, 0.0) * view.last_close(t) if portfolio.shares.get(t, 0.0) > 0 else 0.0
                for t in names}

    def _max_drift(self, values: dict[str, float]) -> tuple[float, float]:
        """回傳 (最大權重偏離, 該偏離需要的交易金額)；分母只算持股市值。"""
        held = sum(values.values())
        if held <= 0:
            return 0.0, 0.0
        drift = max(abs(v / held - self.weights.get(t, 0.0)) for t, v in values.items())
        return drift, drift * held

    def _period_ends_today(self, view: MarketView) -> bool:
        nxt = view.next_date
        if nxt is None:
            return False
        freq = PERIOD_FREQ[self.every]
        return view.today.to_period(freq) != nxt.to_period(freq)

    def _band_hit(self, drift: float, trade: float, view: MarketView) -> bool:
        return self.band is not None and drift > self.band + 1e-12 and trade >= view.min_trade_usd

    def _drift_after_cash(self, values: dict[str, float], cash: float) -> tuple[float, float]:
        """估算：新現金依缺口分配（與引擎 to_target 相同規則）後的最大偏離與需要的交易金額。"""
        total = cash + sum(values.values())
        if total <= 0:
            return 0.0, 0.0
        names = sorted(self.weights)
        gaps = {t: max(self.weights[t] * total - values.get(t, 0.0), 0.0) for t in names}
        gap_sum = sum(gaps.values())
        after = dict(values)
        for t in names:
            if gap_sum >= cash:
                add = cash * gaps[t] / gap_sum if gap_sum > 0 else 0.0
            else:
                add = gaps[t] + (cash - gap_sum) * self.weights[t]
            after[t] = after.get(t, 0.0) + add
        return self._max_drift(after)

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | CashBuy | None:
        if view.is_first_day and portfolio.cash_usd > 0 and not portfolio.held():
            return dict(self.weights)
        values = self._values(view, portfolio)

        if self.cash_flow:
            if not view.contribution_tomorrow:
                return None  # 兩次入金之間不檢查偏離
            cash = portfolio.cash_usd + view.expected_contribution_usd
            drift, trade = self._drift_after_cash(values, cash)
            if self._band_hit(drift, trade, view):
                return dict(self.weights)  # 新現金補不回來：完整再平衡（會賣出），新現金一併納入
            return CashBuy(dict(self.weights), to_target=True)

        due = self.every is not None and self._period_ends_today(view)
        if not due and self.band is not None:
            due = self._band_hit(*self._max_drift(values), view)
        if due and (portfolio.held() or portfolio.cash_usd > 0 or view.contribution_tomorrow):
            return dict(self.weights)  # 完整再平衡；入金日新現金也一併納入目標權重
        if view.contribution_tomorrow:
            return CashBuy(dict(self.weights))  # 一般定期定額：新現金照目標比例買
        return None
