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
    - 先賣後買；賣出所得（扣成本後）可供當天買進。現金不足以支付全部買單「含成本」時，所有買單等比例縮小；
      不允許融資，現金不可為負。
    - 金額低於最低交易金額（config.effective_min_trade_usd）的買進或部分調整不執行；「全部出清」不論金額一律執行。

成本與稅（2-2）：
    - 滑價：買進成交價 = 市價 × (1 + bps)，賣出成交價 = 市價 × (1 − bps)。
    - 手續費：max(成交金額 × 費率, 最低收費)，每筆買賣（含配息再投入）都收，從現金扣。
      小額出清時手續費最多收到等於賣出金額（簡化：賣了拿不到錢，但現金不會變負）。
    - 換匯價差：入金時新台幣換美元，用 匯率 × (1 + 價差) 換，美元變少。
      新台幣淨值用中間價估值，沒有扣「換回新台幣」的價差。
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

from src.backtest.config import BacktestConfig
from src.backtest.market import MarketData, MarketView, last_valid
from src.backtest.portfolio import Portfolio
from src.backtest.result import DEPOSIT_COLUMNS, DIVIDEND_COLUMNS, TRADE_COLUMNS, BacktestResult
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
        self.min_trade = config.effective_min_trade_usd
        self.slip = config.slippage_bps / 10_000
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

    def _exec_price(self, ticker: str, i: int) -> float:
        return float(self.m.execution_price(ticker, i, self.cfg.execution))

    def _fill_price(self, price: float, side: str) -> float:
        """含滑價的成交價：買貴一點、賣便宜一點。"""
        return price * (1 + self.slip) if side == "buy" else price * (1 - self.slip)

    def _buy(self, i: int, ticker: str, shares: float, price: float, reason: str) -> None:
        fill = self._fill_price(price, "buy")
        value = shares * fill
        commission = self.cfg.commission(value)
        self.pf.shares[ticker] = self.pf.shares.get(ticker, 0.0) + shares
        self.pf.cash_usd -= value + commission
        self._record_trade(i, ticker, "buy", shares, price, fill, commission, reason)

    def _sell(self, i: int, ticker: str, shares: float, price: float, reason: str) -> None:
        fill = self._fill_price(price, "sell")
        value = shares * fill
        commission = min(self.cfg.commission(value), value)  # 手續費最多收到等於賣出金額
        self.pf.shares[ticker] = self.pf.shares.get(ticker, 0.0) - shares
        if self.pf.shares[ticker] < EPS:
            self.pf.shares[ticker] = 0.0
        self.pf.cash_usd += value - commission
        self._record_trade(i, ticker, "sell", shares, price, fill, commission, reason)

    def _record_trade(
        self, i: int, ticker: str, side: str, shares: float, price: float, fill: float, commission: float, reason: str
    ) -> None:
        self.trades.append(
            {
                "date": self.m.dates[i],
                "ticker": ticker,
                "side": side,
                "shares": shares,
                "price": price,
                "fill_price": fill,
                "value_usd": shares * fill,
                "commission_usd": commission,
                "slippage_usd": shares * abs(fill - price),
                "usd_twd": self.m.execution_fx(i, self.cfg.execution),
                "reason": reason,
            }
        )

    def _affordable_value(self, budget: float) -> float:
        """一筆買單在預算內（含手續費）最多能買多少金額：v + max(v × 費率, 最低收費) <= budget。"""
        if budget <= 0:
            return 0.0
        v = budget / (1 + self.cfg.commission_rate)  # 費率適用的情況
        if v * self.cfg.commission_rate >= self.cfg.commission_min_usd:
            return v
        return max(budget - self.cfg.commission_min_usd, 0.0)  # 最低收費適用的情況

    def _buy_scale(self, values: list[float]) -> float:
        """所有買單同比例縮小的最大比例 s（0～1），使 Σ(s × 金額 + 手續費) <= 現金。

        手續費有最低收費，總成本和 s 不是比例關係，沒有簡單公式；但總成本隨 s 遞增，
        所以用二分搜尋：每次把範圍砍半，60 次後誤差小於 1e-18，結果固定、可重現。
        """
        def total(s: float) -> float:
            return sum(s * v + self.cfg.commission(s * v) for v in values)

        cash = self.pf.cash_usd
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
            tax = gross * self.cfg.tax_rate(t)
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
                    "tax_rate": self.cfg.tax_rate(t),
                    "usd_twd": self.m.fx_close[i],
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
            if not full_exit and abs(delta) * price < self.min_trade:
                continue
            orders.append((t, delta))

        # 先賣後買
        for t, delta in orders:
            if delta < 0:
                self._sell(i, t, -delta, prices[t], "target")

        buys = [(t, d) for t, d in orders if d > 0]
        scale = self._buy_scale([d * self._fill_price(prices[t], "buy") for t, d in buys])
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
            value = self._affordable_value(min(amount, self.pf.cash_usd))
            fill = self._fill_price(price, "buy")
            delta = value / fill
            if not self.cfg.fractional:
                delta = math.floor(delta + EPS)
            # 門檻看「實際買進金額」（扣手續費、整數股捨去之後），與目標單一致；
            # 手續費才不會超過金額的 max_commission_ratio
            if delta <= EPS or delta * fill < self.min_trade:
                continue  # 未達門檻：保留，繼續累積
            cash_before = self.pf.cash_usd
            self._buy(i, t, delta, price, "reinvest")
            self.pending_reinvest[t] = amount - (cash_before - self.pf.cash_usd)
            if self.pending_reinvest[t] < EPS or self.cfg.fractional:
                del self.pending_reinvest[t]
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

    # ---------- 入金 ----------
    def _deposit(self, i: int, amount_twd: float, fx: float) -> None:
        """新台幣換美元：銀行賣美元給你的價格較高 → 用 匯率 × (1 + 價差) 換，同樣的新台幣換到較少美元。"""
        rate = fx * (1 + self.cfg.fx_spread)
        usd = amount_twd / rate
        self.pf.cash_usd += usd
        self.deposits.append(
            {
                "date": self.m.dates[i],
                "amount_twd": amount_twd,
                "usd_twd": fx,
                "rate_used": rate,
                "amount_usd": usd,
                "fx_cost_twd": amount_twd - usd * fx,  # 若用中間價可多換到的美元，以新台幣計
            }
        )

    # ---------- 主迴圈 ----------
    def run(self) -> BacktestResult:
        i0, i1 = self.m.index_range(self.cfg.start, self.cfg.end)

        # 第 0 天：以新台幣入金，用當天已知匯率（紐約中午）換成美元
        fx0 = self.m.fx_close[i0]
        if np.isnan(fx0):
            raise ValueError(f"起始日 {self.m.dates[i0].date()} 沒有可用的匯率")
        self._deposit(i0, self.cfg.initial_capital_twd, fx0)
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
        return BacktestResult(self.strategy.name, self.cfg, daily, positions, trades, dividends, deposits)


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
