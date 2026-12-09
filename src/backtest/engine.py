"""回測引擎（逐日模擬）。

每個交易日 t 依序（PLAN 階段 2 設計）：
    1. 處理配息：依「t−1 收盤時」的持股計算（除息日當天才買進的股數領不到；當天賣出的仍領得到）
    2. 成交：執行 t−1 收盤決定的單；next_open 用 t 日開盤價，next_close 用 t 日收盤價
    3. 以 t 日收盤價記錄持股與淨值（美元、新台幣）
    4. 呼叫策略：只給它截至 t 日的資料（MarketView），產生 t+1 要執行的目標
第 0 天（起始日）只入金並呼叫策略，第 1 天才可能成交 → 訊號在 t 日收盤產生、最快 t+1 成交。

下單規則：
    - 目標權重以「成交價格」換算成股數；權重的分母是成交前一刻的帳戶淨值
      （缺價、不能交易的持股以最近收盤價估值）。
    - 先賣後買；賣出所得可供當天買進。現金不足以支付全部買單時，所有買單等比例縮小；不允許融資。
    - 金額低於 min_trade_usd 的買進或部分調整不執行；「全部出清」不論金額一律執行。
    - 某檔當天沒有成交價（缺價）時，該檔的單保留到下一個有價格的交易日；策略發出新目標就取代舊單。

配息模式：
    reinvest   配息先進現金，次一交易日買回同一檔（累積到 min_trade_usd 才買；已不再持有就不買）。
               若當天有策略目標要執行，以策略目標為準，取消再投入單（目標權重的分母已含配息現金）。
    cash       配息留在現金。
    reconcile  只供對帳：完全照 Yahoo 還原價公式，在除息日把配息以 (前一日收盤 − 每股配息) 的價格換成股數。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from src.backtest.config import BacktestConfig
from src.backtest.market import MarketData, MarketView, last_valid
from src.backtest.portfolio import Portfolio
from src.backtest.result import DIVIDEND_COLUMNS, TRADE_COLUMNS, BacktestResult
from src.backtest.strategy import Strategy

EPS = 1e-9


class _Engine:
    def __init__(self, strategy: Strategy, market: MarketData, config: BacktestConfig) -> None:
        self.strategy = strategy
        self.m = market
        self.cfg = config
        self.pf = Portfolio()
        self.pending_targets: dict[str, float] | None = None
        self.pending_fresh = False  # pending_targets 是策略剛發出的（True），還是缺價保留下來的舊單（False）
        self.pending_reinvest: dict[str, float] = {}
        self.trades: list[dict] = []
        self.dividend_log: list[dict] = []
        self.daily: list[dict] = []
        self.positions: list[dict] = []

    # ---------- 價格工具 ----------
    def _mark_price(self, ticker: str, i: int) -> float:
        """估值用收盤價；缺價時用前一個有效收盤價，連續缺價超過上限就報錯。"""
        price, back = last_valid(self.m.close[ticker], i, self.cfg.max_missing_days)
        if math.isnan(price):
            raise ValueError(
                f"{ticker} 在 {self.m.dates[i].date()} 之前已連續缺價超過 {self.cfg.max_missing_days} 個交易日"
            )
        return price

    def _exec_price(self, ticker: str, i: int) -> float:
        return float(self.m.execution_price(ticker, i, self.cfg.execution))

    def _record_trade(self, i: int, ticker: str, delta: float, price: float, reason: str) -> None:
        self.trades.append(
            {
                "date": self.m.dates[i],
                "ticker": ticker,
                "side": "buy" if delta > 0 else "sell",
                "shares": abs(delta),
                "price": price,
                "value_usd": abs(delta) * price,
                "usd_twd": self.m.execution_fx(i, self.cfg.execution),
                "reason": reason,
            }
        )

    def _settle_cash(self) -> None:
        if self.pf.cash_usd < -1e-6:
            raise AssertionError(f"現金變成負數：{self.pf.cash_usd}")
        self.pf.cash_usd = max(self.pf.cash_usd, 0.0)

    # ---------- 1. 配息 ----------
    def _process_dividends(self, i: int) -> dict[str, float]:
        """回傳今天新產生、要在下一交易日再投入的金額。"""
        new_reinvest: dict[str, float] = {}
        for t in self.pf.held():  # 此時的持股 = t−1 收盤時的持股（今天還沒成交）
            per_share = self.m.dividends[t][i]
            if per_share <= 0:
                continue
            held = self.pf.shares[t]
            gross = held * per_share
            tax = gross * self.cfg.withholding_tax
            net = gross - tax
            reinvested = 0.0
            if self.cfg.dividends == "reconcile":
                prev_close = self._mark_price(t, i - 1)
                reinvested = held * per_share / (prev_close - per_share)
                self.pf.shares[t] = held + reinvested
            else:
                self.pf.cash_usd += net
                if self.cfg.dividends == "reinvest":
                    new_reinvest[t] = new_reinvest.get(t, 0.0) + net
            self.dividend_log.append(
                {
                    "date": self.m.dates[i],
                    "ticker": t,
                    "shares_held": held,
                    "per_share": per_share,
                    "gross_usd": gross,
                    "tax_usd": tax,
                    "net_usd": net,
                    "reinvested_shares": reinvested,
                }
            )
        return new_reinvest

    # ---------- 2. 成交 ----------
    def _execute_targets(self, i: int, targets: dict[str, float]) -> dict[str, float]:
        """依目標權重調整持股，回傳因缺價無法成交、要保留到明天的部分。"""
        prices = {t: self._exec_price(t, i) for t in targets}
        tradable = sorted(t for t, p in prices.items() if not np.isnan(p))
        leftover = {t: w for t, w in targets.items() if t not in tradable}

        # 不能交易的持股估值：開盤成交時只能用前一日收盤（今天收盤價還沒出現，不可偷看）
        mark_day = i - 1 if self.cfg.execution == "next_open" else i
        mark = {t: self._mark_price(t, mark_day) for t in self.pf.held()}
        mark.update({t: prices[t] for t in tradable})
        nav = self.pf.nav(mark)  # 成交前一刻的淨值

        orders: list[tuple[str, float]] = []
        for t in tradable:
            price = prices[t]
            current = self.pf.shares.get(t, 0.0)
            desired = targets[t] * nav / price
            if not self.cfg.fractional:
                desired = math.floor(desired + EPS)
            full_exit = targets[t] == 0 and current > 0
            delta = -current if full_exit else desired - current
            if abs(delta) < EPS:
                continue
            if not full_exit and abs(delta) * price < self.cfg.min_trade_usd:
                continue
            orders.append((t, delta))

        # 先賣後買
        for t, delta in orders:
            if delta < 0:
                self.pf.shares[t] = self.pf.shares.get(t, 0.0) + delta
                if self.pf.shares[t] < EPS:
                    self.pf.shares[t] = 0.0
                self.pf.cash_usd += -delta * prices[t]
                self._record_trade(i, t, delta, prices[t], "target")

        buys = [(t, d) for t, d in orders if d > 0]
        cost = sum(d * prices[t] for t, d in buys)
        scale = min(1.0, self.pf.cash_usd / cost) if cost > 0 else 1.0
        for t, delta in buys:
            delta *= scale
            if not self.cfg.fractional:
                delta = math.floor(delta + EPS)
            if delta <= EPS:
                continue
            self.pf.shares[t] = self.pf.shares.get(t, 0.0) + delta
            self.pf.cash_usd -= delta * prices[t]
            self._record_trade(i, t, delta, prices[t], "target")
        self._settle_cash()
        return leftover

    def _execute_reinvest(self, i: int) -> None:
        for t in sorted(self.pending_reinvest):
            amount = self.pending_reinvest[t]
            if self.pf.shares.get(t, 0.0) <= 0:  # 已經不持有，不買回；現金留著
                del self.pending_reinvest[t]
                continue
            price = self._exec_price(t, i)
            if np.isnan(price) or amount < max(self.cfg.min_trade_usd, EPS):
                continue  # 缺價或未達門檻：保留，繼續累積
            spend = min(amount, self.pf.cash_usd)
            delta = spend / price
            if not self.cfg.fractional:
                delta = math.floor(delta + EPS)
            if delta <= EPS:
                continue
            self.pf.shares[t] += delta
            self.pf.cash_usd -= delta * price
            self.pending_reinvest[t] = amount - delta * price
            if self.pending_reinvest[t] < EPS or self.cfg.fractional:
                del self.pending_reinvest[t]
            self._record_trade(i, t, delta, price, "reinvest")
        self._settle_cash()

    # ---------- 3. 記錄 ----------
    def _record_day(self, i: int) -> None:
        mark = {t: self._mark_price(t, i) for t in self.pf.held()}
        holdings = self.pf.market_value(mark)
        nav = self.pf.cash_usd + holdings
        fx = self.m.fx_close[i]
        self.daily.append(
            {
                "date": self.m.dates[i],
                "cash_usd": self.pf.cash_usd,
                "holdings_usd": holdings,
                "nav_usd": nav,
                "usd_twd": fx,
                "nav_twd": nav * fx,
            }
        )
        self.positions.append({"date": self.m.dates[i], **{t: self.pf.shares[t] for t in self.pf.held()}})

    # ---------- 4. 策略 ----------
    def _ask_strategy(self, i: int, start_index: int) -> None:
        view = MarketView(self.m, i, start_index)
        targets = self.strategy.on_day(view, self.pf.copy())
        if targets is None:
            return
        targets = {t.upper(): float(w) for t, w in targets.items()}
        unknown = [t for t in targets if t not in self.m.frames]
        if unknown:
            raise ValueError(f"策略要求的代號沒有價格資料：{unknown}")
        if any(w < 0 for w in targets.values()) or sum(targets.values()) > 1 + EPS:
            raise ValueError(f"目標權重必須 >= 0 且總和 <= 1：{targets}")
        for t in self.pf.held():  # 沒列到的持股 = 出清
            targets.setdefault(t, 0.0)
        self.pending_targets = targets
        self.pending_fresh = True

    # ---------- 主迴圈 ----------
    def run(self) -> BacktestResult:
        i0, i1 = self.m.index_range(self.cfg.start, self.cfg.end)

        # 第 0 天：以新台幣入金，用當天已知匯率（紐約中午）換成美元
        fx0 = self.m.fx_close[i0]
        if np.isnan(fx0):
            raise ValueError(f"起始日 {self.m.dates[i0].date()} 沒有可用的匯率")
        self.pf.cash_usd = self.cfg.initial_capital_twd / fx0
        self._record_day(i0)
        self._ask_strategy(i0, i0)

        for i in range(i0 + 1, i1 + 1):
            new_reinvest = self._process_dividends(i)
            fresh = self.pending_fresh
            if self.pending_targets is not None:
                if fresh:
                    self.pending_reinvest.clear()  # 策略「新」目標優先（分母已含配息現金）
                    self.pending_fresh = False
                leftover = self._execute_targets(i, self.pending_targets)
                self.pending_targets = leftover or None
            # 只剩缺價保留的舊單時，配息再投入照常執行，不可被一張卡住的單永遠擋住
            if self.pending_reinvest and not fresh:
                self._execute_reinvest(i)
            for t, amount in new_reinvest.items():
                self.pending_reinvest[t] = self.pending_reinvest.get(t, 0.0) + amount
            self._record_day(i)
            self._ask_strategy(i, i0)

        daily = pd.DataFrame(self.daily).set_index("date")
        positions = pd.DataFrame(self.positions).set_index("date").fillna(0.0)
        trades = pd.DataFrame(self.trades, columns=TRADE_COLUMNS)
        dividends = pd.DataFrame(self.dividend_log, columns=DIVIDEND_COLUMNS)
        return BacktestResult(self.strategy.name, self.cfg, daily, positions, trades, dividends)


def run_backtest(strategy: Strategy, market: MarketData, config: BacktestConfig | None = None) -> BacktestResult:
    """執行回測。每次呼叫都從全新的帳戶開始，同一組輸入重跑結果完全相同。"""
    return _Engine(strategy, market, config or BacktestConfig()).run()
