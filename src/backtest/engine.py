"""回測引擎（逐日模擬）。

每個交易日 t 依序（PLAN 階段 2 設計）：
    1. 處理配息：依「t−1 收盤時」的持股計算（除息日當天才買進的股數領不到；當天賣出的仍領得到）
    2. 成交：執行 t−1 收盤決定的單；next_open 用 t 日開盤價，next_close 用 t 日收盤價
    3. 以 t 日收盤價記錄持股與淨值（美元、新台幣）
    4. 呼叫策略：只給它截至 t 日的資料（MarketView），產生 t+1 要執行的目標
第 0 天（起始日）只入金並呼叫策略，第 1 天才可能成交 → 訊號在 t 日收盤產生、最快 t+1 成交。

入金（2-3，定期定額）：
    - 第 0 天收盤入金 initial_capital_twd（可為 0），用當天已知匯率。
    - 回測期間內每月第一個交易日入金 monthly_contribution_twd：在成交「之前」入帳，
      匯率用成交當下已知的最近一筆（開盤成交只能用前一天的，收盤成交可用當天的），扣換匯價差。
      起始日剛好是月初時，該月的入金在第 0 天收盤入帳（隔天才能買），不會漏掉這個月。
    - 每次入金都記下「入金前一刻」的帳戶價值（持股以成交價估值），讓 TWR 能把當天切成入金前、入金後兩段精確計算。
    - 入金日是事先訂好的計畫，策略在前一天收盤可從 view.contribution_tomorrow 得知，
      所以定期定額策略能在入金當天就用新進來的錢買進（CashBuy）。
    - CashBuy(to_target=True)（2-4 入金再平衡）：用成交當下的現金與價格，先補低於目標的缺口，只買不賣，用一般手續費。
    - KeepTargets（2-7 不重設等權重）：keep 的持股股數不動，其餘目標分配「淨值 − keep 市值」；
      缺價保留到隔天時，當天已成交的部位也加入 keep，剩下的現金只給缺價的標的。

下單規則：
    - 目標權重以「成交價格」換算成股數；權重的分母是成交前一刻的帳戶淨值
      （缺價、不能交易的持股以最近收盤價估值）。
    - 先賣後買；賣出所得（扣成本後）可供當天買進。現金不足以支付全部買單「含成本」時，所有買單等比例縮小；
      不允許融資，現金不可為負。
    - 金額低於最低交易金額（config.min_trade_for(該組手續費)）的買進或部分調整不執行；「全部出清」不論金額一律執行。

成本與稅（2-2）：
    - 滑價：買進成交價 = 市價 × (1 + bps)，賣出成交價 = 市價 × (1 − bps)。
    - 手續費：依 CommissionSchedule（費率、最低、最高、每筆固定），每筆買賣都收，從現金扣。
      一般下單、配息再投入、調整持股用 config.commission；定期定額買進用 config.dca_commission。
      小額出清時手續費最多收到等於賣出金額（簡化：賣了拿不到錢，但現金不會變負）。
    - 換匯價差：入金時新台幣換美元，用 匯率 × (1 + fx_spread_buy) 換，美元變少。
      新台幣淨值（帳面）用中間價估值；「換回新台幣」的價差 fx_spread_sell 只在計算變現後報酬時扣。
    - 股息預扣稅：除息日入帳 = 股數 × 每股配息 × (1 − 該檔稅率)。
    - 某檔當天沒有成交價（缺價）時，該檔的單保留到下一個有價格的交易日；策略發出新目標就取代舊單。

配息模式：
    reinvest   配息先進現金，次一交易日買回同一檔（累積到「實際買進金額」達門檻才買；已不再持有就不買）。
               策略「新」目標執行的那天，以策略目標為準：之前累積與當天產生的再投入單全部取消
               （目標權重的分母已含配息現金；權重總和 < 1 時保留的現金不可被再投入花掉）。
    cash       配息留在現金。
    reconcile  只供對帳：完全照 Yahoo 還原價公式，在除息日把配息以 (前一日收盤 − 每股配息) 的價格換成股數。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from src.backtest.config import BacktestConfig, CommissionSchedule
from src.backtest.market import MarketData, MarketView, last_valid
from src.backtest.portfolio import Portfolio
from src.backtest.result import DEPOSIT_COLUMNS, DIVIDEND_COLUMNS, PAYMENT_COLUMNS, TRADE_COLUMNS, BacktestResult
from src.backtest.strategy import CashBuy, KeepTargets, Strategy

EPS = 1e-9


class _Engine:
    def __init__(self, strategy: Strategy, market: MarketData, config: BacktestConfig) -> None:
        self.strategy = strategy
        self.m = market
        self.cfg = config
        self.pf = Portfolio()
        self.pending_targets: dict[str, float] | None = None
        self.pending_keep: frozenset[str] = frozenset()  # KeepTargets：股數不動的持股
        self.pending_cash_buy: tuple[dict[str, float], bool] | None = None  # (權重, to_target)
        self.pending_fresh = False  # 待執行的單是策略剛發出的（True），還是缺價保留下來的舊單（False）
        self.min_trade_dca = config.min_trade_for(config.dca_commission)
        self.contribution_days: set[int] = set()  # 匯進帳戶的日子（contribution_interval = 1 時就是每月付款日）
        self.payment_log: list[dict] = []
        self._flow_today: tuple[float, float] | None = None  # (入金前一刻的美元價值, 入金用的中間匯率)
        self.pending_reinvest: dict[str, float] = {}
        self.min_trade = config.min_trade_for(config.commission)
        self.slip = config.slippage_bps / 10_000
        self.twd_account = config.account_currency == "TWD"
        self.trades: list[dict] = []
        self.deposits: list[dict] = []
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

    def _fx_mark(self, i: int) -> float:
        """估值用的匯率（帳戶幣別 → 新台幣）：t 日的匯率。新台幣帳戶固定為 1。

        估值是事後量測、不是決策，用時間最接近的匯率；所有美元途徑在同一天用同一個匯率，期末比較才公平。
        決策與成交（入金換匯、策略的入金估計）一律用 _fx_known／_fx_exec，不可前視。"""
        return 1.0 if self.twd_account else float(self.m.fx_close[i])

    def _fx_known(self, i: int) -> float:
        """t 日收盤時已知的匯率（倫敦、台灣收盤時當天的紐約中午匯率還沒公布 → 前一天以前）。新台幣帳戶固定為 1。"""
        return 1.0 if self.twd_account else float(self.m.fx_known[i])

    def _fx_exec(self, i: int) -> float:
        """成交（含入金）當下已知的匯率。新台幣帳戶固定為 1。"""
        return 1.0 if self.twd_account else float(self.m.execution_fx(i, self.cfg.execution))

    def _exec_price(self, ticker: str, i: int) -> float:
        return float(self.m.execution_price(ticker, i, self.cfg.execution))

    def _fill_price(self, price: float, side: str) -> float:
        """含滑價的成交價：買貴一點、賣便宜一點。"""
        return price * (1 + self.slip) if side == "buy" else price * (1 - self.slip)

    def _buy(
        self, i: int, ticker: str, shares: float, price: float, reason: str, schedule: CommissionSchedule | None = None
    ) -> None:
        fill = self._fill_price(price, "buy")
        value = shares * fill
        commission = (schedule or self.cfg.commission).fee(value)
        tax = value * self.cfg.buy_tax_rate  # 買進交易稅（印花稅），依成交金額計
        self.pf.shares[ticker] = self.pf.shares.get(ticker, 0.0) + shares
        self.pf.cash -= value + commission + tax
        self._record_trade(i, ticker, "buy", shares, price, fill, commission, reason, tax)

    def _sell(self, i: int, ticker: str, shares: float, price: float, reason: str) -> None:
        fill = self._fill_price(price, "sell")
        value = shares * fill
        tax = value * self.cfg.sell_tax_rate  # 交易稅（台股證交稅）：依成交金額計
        commission = min(self.cfg.commission.fee(value), value - tax)  # 手續費最多收到等於賣出金額（扣稅後）
        self.pf.shares[ticker] = self.pf.shares.get(ticker, 0.0) - shares
        if self.pf.shares[ticker] < EPS:
            self.pf.shares[ticker] = 0.0
        self.pf.cash += value - commission - tax
        self._record_trade(i, ticker, "sell", shares, price, fill, commission, reason, tax)

    def _record_trade(
        self, i: int, ticker: str, side: str, shares: float, price: float, fill: float, commission: float, reason: str,
        tax: float = 0.0,
    ) -> None:
        self.trades.append(
            {
                "date": self.m.dates[i],
                "ticker": ticker,
                "side": side,
                "shares": shares,
                "price": price,
                "fill_price": fill,
                "value": shares * fill,
                "commission": commission,
                "slippage": shares * abs(fill - price),
                "tax": tax,
                "fx_twd": self._fx_exec(i),
                "reason": reason,
            }
        )

    def _buy_scale(self, values: list[float], schedule: CommissionSchedule, cash: float | None = None) -> float:
        """所有買單同比例縮小的最大比例 s（0～1），使 Σ(s × 金額 × (1 + 買進交易稅率) + 手續費) <= 現金。

        手續費有最低、最高收費與固定金額，總成本和 s 不是比例關係，沒有簡單公式；但總成本隨 s 遞增，
        所以用二分搜尋：每次把範圍砍半，60 次後誤差小於 1e-18，結果固定、可重現。
        """
        def total(s: float) -> float:
            return sum(s * v * (1 + self.cfg.buy_tax_rate) + schedule.fee(s * v) for v in values)

        cash = self.pf.cash if cash is None else cash
        if total(1.0) <= cash:
            return 1.0
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2
            if total(mid) <= cash:
                lo = mid
            else:
                hi = mid
        return lo

    def _settle_cash(self) -> None:
        if self.pf.cash < -1e-6:
            raise AssertionError(f"現金變成負數：{self.pf.cash}")
        self.pf.cash = max(self.pf.cash, 0.0)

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
            tax = gross * self.cfg.tax_rate(t)
            net = gross - tax
            reinvested = 0.0
            if self.cfg.dividends == "reconcile":
                prev_close = self._mark_price(t, i - 1)
                reinvested = held * per_share / (prev_close - per_share)
                self.pf.shares[t] = held + reinvested
            else:
                self.pf.cash += net
                if self.cfg.dividends == "reinvest":
                    new_reinvest[t] = new_reinvest.get(t, 0.0) + net
            self.dividend_log.append(
                {
                    "date": self.m.dates[i],
                    "ticker": t,
                    "shares_held": held,
                    "per_share": per_share,
                    "gross": gross,
                    "tax": tax,
                    "net": net,
                    "tax_rate": self.cfg.tax_rate(t),
                    "fx_twd": self._fx_mark(i),
                    "reinvested_shares": reinvested,
                }
            )
        return new_reinvest

    # ---------- 2. 成交 ----------
    def _execute_targets(self, i: int, targets: dict[str, float], keep: frozenset[str] = frozenset()) -> dict[str, float]:
        """依目標權重調整持股，回傳因缺價無法成交、要保留到明天的部分。

        keep（KeepTargets）：這些持股不交易；其餘目標權重改成分配「淨值 − keep 部位市值」。
        """
        keep = frozenset(t for t in keep if self.pf.shares.get(t, 0.0) > 0)
        targets = {t: w for t, w in targets.items() if t not in keep}
        prices = {t: self._exec_price(t, i) for t in targets}
        tradable = sorted(t for t, p in prices.items() if not np.isnan(p))
        leftover = {t: w for t, w in targets.items() if t not in tradable}

        # 不能交易的持股估值：開盤成交時只能用前一日收盤（今天收盤價還沒出現，不可偷看）
        mark_day = i - 1 if self.cfg.execution == "next_open" else i
        mark = {t: self._mark_price(t, mark_day) for t in self.pf.held()}
        mark.update({t: prices[t] for t in tradable})
        nav = self.pf.nav(mark)  # 成交前一刻的淨值
        if keep:
            for t in sorted(keep):  # 保留部位：也用不偷看的估值（開盤成交用前一日收盤；當天可成交就用成交價）
                if t not in mark:
                    mark[t] = self._mark_price(t, mark_day)
            # sorted：集合的走訪順序每個程序不同（字串雜湊隨機），浮點數加總順序要固定，平行與單核心才逐位元相同
            budget = nav - sum(self.pf.shares[t] * mark[t] for t in sorted(keep))
            total = sum(w for w in targets.values() if w > 0)
            factor = budget / nav / total if total > 0 and nav > 0 else 0.0
            targets = {t: w * factor for t, w in targets.items()}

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
            if not full_exit and abs(delta) * price < self.min_trade:
                continue
            orders.append((t, delta))

        # 先賣後買
        for t, delta in orders:
            if delta < 0:
                self._sell(i, t, -delta, prices[t], "target")

        buys = [(t, d) for t, d in orders if d > 0]
        scale = self._buy_scale([d * self._fill_price(prices[t], "buy") for t, d in buys], self.cfg.commission)
        for t, delta in buys:
            delta *= scale
            if not self.cfg.fractional:
                delta = math.floor(delta + EPS)
            # 縮小後太小的單不買（例如只剩幾美元卻要付 10 美元手續費）；門檻 0 時照買
            if delta <= EPS or delta * prices[t] < self.min_trade:
                continue
            self._buy(i, t, delta, prices[t], "target")
        self._settle_cash()
        return leftover

    def _execute_reinvest(self, i: int) -> None:
        for t in sorted(self.pending_reinvest):
            amount = self.pending_reinvest[t]
            if self.pf.shares.get(t, 0.0) <= 0:  # 已經不持有，不買回；現金留著
                del self.pending_reinvest[t]
                continue
            price = self._exec_price(t, i)
            if np.isnan(price) or amount < EPS:
                continue  # 缺價：保留到下一個有價格的交易日
            # 再投入金額（含手續費）不超過累積的配息，也不超過現金
            budget = min(amount, self.pf.cash)
            value = budget * self._buy_scale([budget], self.cfg.commission, cash=budget)
            fill = self._fill_price(price, "buy")
            delta = value / fill
            if not self.cfg.fractional:
                delta = math.floor(delta + EPS)
            # 門檻看「實際買進金額」（扣手續費、整數股捨去之後），與目標單一致；
            # 手續費才不會超過金額的 max_commission_ratio
            if delta <= EPS or delta * fill < self.min_trade:
                continue  # 未達門檻：保留，繼續累積
            cash_before = self.pf.cash
            self._buy(i, t, delta, price, "reinvest")
            self.pending_reinvest[t] = amount - (cash_before - self.pf.cash)
            if self.pending_reinvest[t] < EPS or self.cfg.fractional:
                del self.pending_reinvest[t]
        self._settle_cash()

    def _execute_cash_buy(
        self, i: int, order: tuple[dict[str, float], bool]
    ) -> tuple[dict[str, float], bool] | None:
        """用現金買進，不賣任何持股。

        一般（to_target=False，定期定額）：現金照比例買，手續費與門檻用 dca_commission，交易原因 "dca"。
        入金再平衡（to_target=True）：先補低於目標的缺口，手續費與門檻用一般下單，交易原因 "cashflow"。
        任何一檔當天缺價時，整張單保留到下一個交易日（避免比例被打亂；極少發生）。
        低於門檻的不買，現金留著，下次入金時一起買（保守情境下會變成「幾個月才買一次」）。
        一般模式「全有或全無」：任一檔分到的金額未達門檻（或整數股捨去後為 0 股）就整張單都不買、現金繼續累積。
        否則多檔時比重大的那檔總是先達門檻、把現金花掉，比重小的那檔永遠買不到
        （提交前檢查發現：保守情境 60/40 定期定額 10 年完全沒買到 IEF）。
        """
        weights, to_target = order
        prices = {t: self._exec_price(t, i) for t in weights}
        if any(np.isnan(p) for p in prices.values()):
            return order
        budget = self.pf.cash
        tickers = sorted(t for t, w in weights.items() if w > 0)
        if to_target:
            values = self._gap_allocation(i, weights, prices, budget, tickers)
            schedule, min_trade, reason = self.cfg.commission, self.min_trade, "cashflow"
        else:
            values = [budget * weights[t] for t in tickers]
            schedule, min_trade, reason = self.cfg.dca_commission, self.min_trade_dca, "dca"
        scale = self._buy_scale(values, schedule)
        orders = []
        for t, value in zip(tickers, values):
            fill = self._fill_price(prices[t], "buy")
            delta = value * scale / fill
            if not self.cfg.fractional:
                delta = math.floor(delta + EPS)
            ok = delta > EPS and delta * fill >= min_trade
            if not ok and not to_target:
                return None  # 全有或全無：等現金累積到每一檔都達門檻
            if ok:
                orders.append((t, delta))
        for t, delta in orders:
            self._buy(i, t, delta, prices[t], reason, schedule)
        self._settle_cash()
        return None

    def _gap_allocation(
        self, i: int, weights: dict[str, float], prices: dict[str, float], cash: float, tickers: list[str]
    ) -> list[float]:
        """入金再平衡的現金分配（成交價估值，帳戶總值含現金）。

        總值 N = 現金 + 持股市值；缺口 = max(目標權重 × N − 目前市值, 0)。
        現金 <= 缺口合計：依缺口比例分配（兩檔時就是全部補給偏低的那檔）；
        現金 > 缺口合計：先補滿缺口，剩下的照目標權重分配（權重總和 < 1 時其餘留現金）。
        """
        mark_day = i - 1 if self.cfg.execution == "next_open" else i
        value = {}
        for t in sorted(set(self.pf.held()) | set(tickers)):  # 排序：加總順序固定（集合順序隨程序而變）
            price = prices.get(t, np.nan)
            if np.isnan(price):
                price = self._mark_price(t, mark_day)
            value[t] = self.pf.shares.get(t, 0.0) * price
        total = cash + sum(value.values())
        gaps = [max(weights[t] * total - value[t], 0.0) for t in tickers]
        gap_sum = sum(gaps)
        if gap_sum >= cash:
            return [cash * g / gap_sum for g in gaps] if gap_sum > 0 else [0.0] * len(tickers)
        rest = cash - gap_sum
        return [g + rest * weights[t] for g, t in zip(gaps, tickers)]

    def _value_at_execution(self, i: int) -> float:
        """成交那一刻（入金前）的帳戶美元價值：持股用成交價，缺價時用最近已知收盤（開盤時只能用前一天的）。"""
        mark_day = i - 1 if self.cfg.execution == "next_open" else i
        value = self.pf.cash
        for t in self.pf.held():
            price = self._exec_price(t, i)
            if np.isnan(price):
                price = self._mark_price(t, mark_day)
            value += self.pf.shares[t] * price
        return value

    # ---------- 3. 記錄 ----------
    def _record_day(self, i: int) -> None:
        mark = {t: self._mark_price(t, i) for t in self.pf.held()}
        holdings = self.pf.market_value(mark)
        nav = self.pf.cash + holdings
        fx = self._fx_mark(i)
        self.daily.append(
            {
                "date": self.m.dates[i],
                "cash": self.pf.cash,
                "holdings": holdings,
                "nav": nav,
                "fx_twd": fx,
                "nav_twd": nav * fx,
                # 入金日才有：入金前一刻的美元價值、入金用的中間匯率（TWR 精確切段用）
                "pre_flow": self._flow_today[0] if self._flow_today else np.nan,
                "flow_fx": self._flow_today[1] if self._flow_today else np.nan,
            }
        )
        self._flow_today = None
        self.positions.append({"date": self.m.dates[i], **{t: self.pf.shares[t] for t in self.pf.held()}})

    # ---------- 4. 策略 ----------
    def _ask_strategy(self, i: int, start_index: int) -> None:
        tomorrow = (i + 1) in self.contribution_days
        expected = 0.0
        if tomorrow:  # 估計值：用今天已知的匯率（實際入金用成交當下的匯率）
            net_twd = self._transfer_amount() - self.cfg.deposit_fee_twd
            expected = net_twd / (self._fx_known(i) * (1 + self.cfg.fx_spread_buy))
        view = MarketView(
            self.m, i, start_index, contribution_tomorrow=tomorrow,
            expected_contribution=expected, min_trade=self.min_trade,
        )
        order = self.strategy.on_day(view, self.pf.copy())
        if order is None:
            return
        is_cash_buy = isinstance(order, CashBuy)
        keep = frozenset(t.upper() for t in order.keep) if isinstance(order, KeepTargets) else frozenset()
        raw = order.weights if isinstance(order, (CashBuy, KeepTargets)) else order
        weights = {t.upper(): float(w) for t, w in raw.items()}
        unknown = [t for t in weights if t not in self.m.frames]
        if unknown:
            raise ValueError(f"策略要求的代號沒有價格資料：{unknown}")
        if any(w < 0 for w in weights.values()) or sum(weights.values()) > 1 + EPS:
            raise ValueError(f"權重必須 >= 0 且總和 <= 1：{weights}")
        # 新指令取代所有待執行的舊單（不論是目標權重還是現金買進）
        if is_cash_buy:
            self.pending_targets, self.pending_cash_buy = None, (weights, order.to_target)
        else:
            for t in self.pf.held():  # 沒列到的持股 = 出清
                weights.setdefault(t, 0.0)
            self.pending_targets, self.pending_cash_buy = weights, None
        self.pending_keep = keep
        self.pending_fresh = True

    # ---------- 入金 ----------
    def _deposit(self, i: int, amount_twd: float, fx: float, value_before: float) -> None:
        """新台幣入金：先扣每次入金的固定費用（匯款費），再換成帳戶幣別。

        美元帳戶：銀行賣美元給你的價格較高 → 用 匯率 × (1 + 價差) 換，同樣的新台幣換到較少美元。
        新台幣帳戶：fx = 1、價差 0，直接入帳。amount_twd 是投資人付出的全部新台幣（含費用），報酬以此計算。
        """
        if np.isnan(fx):
            raise ValueError(f"{self.m.dates[i].date()} 入金時沒有可用的匯率")
        fee = self.cfg.deposit_fee_twd
        if amount_twd <= fee:
            raise ValueError(f"每次入金 NT${amount_twd:,.0f} 不足以支付入金費用 NT${fee:,.0f}")
        if self._flow_today is None:  # 同一天多筆入金：以第一筆之前的價值為準
            self._flow_today = (value_before, fx)
        rate = fx * (1 + self.cfg.fx_spread_buy)
        acct = (amount_twd - fee) / rate
        self.pf.cash += acct
        self.deposits.append(
            {
                "date": self.m.dates[i],
                "amount_twd": amount_twd,
                "fx_twd": fx,
                "rate_used": rate,
                "amount_acct": acct,
                "fx_cost_twd": (amount_twd - fee) - acct * fx,  # 若用中間價可多換到的金額，以新台幣計
                "deposit_fee_twd": fee,
            }
        )

    def _transfer_amount(self) -> float:
        """一次匯款的新台幣（含匯款費）= 累積的 k 次每月付款。"""
        return self.cfg.monthly_contribution_twd * self.cfg.contribution_interval

    # ---------- 主迴圈 ----------
    def run(self) -> BacktestResult:
        i0, i1 = self.m.index_range(self.cfg.start, self.cfg.end)
        if self.cfg.monthly_contribution_twd > 0:
            months = self.m.dates.to_period("M")
            # 資料第一天無法判斷是不是月初（之前沒有交易日可比），保守視為不是
            starts_month = i0 > 0 and months[i0] != months[i0 - 1]
            payment_days = ([i0] if starts_month else []) + [
                i for i in range(i0 + 1, i1 + 1) if months[i] != months[i - 1]
            ]
            # 先存後匯：第 k、2k、… 次付款當天，把累積的 k 筆一起匯出（不能匯還沒存到的錢）
            k = self.cfg.contribution_interval
            transfer_days = {d for n, d in enumerate(payment_days) if (n + 1) % k == 0}
            self.contribution_days = {d for d in transfer_days if d != i0}
            starts_month = starts_month and i0 in transfer_days
            self.payment_log = [
                {"date": self.m.dates[d], "amount_twd": self.cfg.monthly_contribution_twd, "transferred": d in transfer_days}
                for d in payment_days
            ]
        else:
            starts_month = False

        # 第 0 天：以新台幣入金，用當天已知匯率（紐約中午，收盤時已知）換成美元
        if self.cfg.initial_capital_twd > 0:
            self._deposit(i0, self.cfg.initial_capital_twd, self._fx_known(i0), 0.0)
        if starts_month:  # 起始日就是月初：這個月的定期定額在第 0 天收盤入帳
            self._deposit(i0, self._transfer_amount(), self._fx_known(i0), 0.0)
        self._record_day(i0)
        self._ask_strategy(i0, i0)

        for i in range(i0 + 1, i1 + 1):
            new_reinvest = self._process_dividends(i)
            if i in self.contribution_days:  # 入金在成交之前，當天就能買
                fx = self._fx_exec(i)
                self._deposit(i, self._transfer_amount(), fx, self._value_at_execution(i))
            fresh = self.pending_fresh
            if fresh and (self.pending_targets is not None or self.pending_cash_buy is not None):
                # 策略「新」指令優先：目標權重的分母、現金買進的預算都已含配息現金
                self.pending_reinvest.clear()
                self.pending_fresh = False
            if self.pending_cash_buy is not None:
                self.pending_cash_buy = self._execute_cash_buy(i, self.pending_cash_buy)
            if self.pending_targets is not None:
                traded = set(self.pending_targets)
                leftover = self._execute_targets(i, self.pending_targets, self.pending_keep)
                if leftover and self.pending_keep:
                    # 部分調整遇到缺價：今天已成交的部位明天也不動，剩下的現金留給缺價的標的
                    self.pending_keep = self.pending_keep | frozenset(traded - set(leftover))
                self.pending_targets = leftover or None
            # 只剩缺價保留的舊單時，配息再投入照常執行，不可被一張卡住的單永遠擋住
            if self.pending_reinvest and not fresh:
                self._execute_reinvest(i)
            # 新目標執行的那天，當天的配息已含在目標權重的分母裡，不可再排入隔天的再投入
            if not fresh:
                for t, amount in new_reinvest.items():
                    self.pending_reinvest[t] = self.pending_reinvest.get(t, 0.0) + amount
            self._record_day(i)
            self._ask_strategy(i, i0)

        daily = pd.DataFrame(self.daily).set_index("date")
        positions = pd.DataFrame(self.positions).set_index("date").fillna(0.0)
        trades = _log_frame(self.trades, TRADE_COLUMNS)
        dividends = _log_frame(self.dividend_log, DIVIDEND_COLUMNS)
        deposits = _log_frame(self.deposits, DEPOSIT_COLUMNS)
        final_prices = {t: self._mark_price(t, i1) for t in self.pf.held()}
        payments = pd.DataFrame(self.payment_log, columns=PAYMENT_COLUMNS)
        payments["date"] = pd.to_datetime(payments["date"])
        payments["amount_twd"] = payments["amount_twd"].astype(float)
        payments["transferred"] = payments["transferred"].astype(bool)
        return BacktestResult(
            self.strategy.name, self.cfg, daily, positions, trades, dividends, deposits, final_prices, payments
        )


def _log_frame(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    """紀錄表：即使沒有任何紀錄（例如 GLD 不配息），欄位型別也固定（日期、文字、數字），後續計算才不會出錯。"""
    frame = pd.DataFrame(rows, columns=columns)
    for col in columns:
        if col == "date":
            frame[col] = pd.to_datetime(frame[col])
        elif col not in ("ticker", "side", "reason"):
            frame[col] = frame[col].astype(float)
    return frame


def run_backtest(strategy: Strategy, market: MarketData, config: BacktestConfig | None = None) -> BacktestResult:
    """執行回測。每次呼叫都從全新的帳戶開始，同一組輸入重跑結果完全相同。"""
    return _Engine(strategy, market, config or BacktestConfig()).run()


def compare(strategies: list[Strategy], market: MarketData, config: BacktestConfig) -> dict[str, BacktestResult]:
    """用「同一份設定」跑多個策略（例如策略 vs SPY 定期定額基準）。

    現金流屬於設定，所以每個策略的入金日期、金額、匯率在結構上必定相同；這裡再檢查一次。
    比較期間從第一筆入金日開始（各結果的 metrics() 本來就從第一筆入金日起算）。
    """
    results = {s.name: run_backtest(s, market, config) for s in strategies}
    if len(results) != len(strategies):
        raise ValueError("策略名稱重複")
    first = next(iter(results.values())).deposits
    for name, result in results.items():
        pd.testing.assert_frame_equal(result.deposits, first, obj=f"{name} 的入金紀錄")
    return results
