"""動能輪動（2-5）：每月持有「12-1 個月總報酬動能」前 N 名，等權重。

這是最容易出現前視偏誤與過度擬合的策略，所以：
    - 動能只用 view.history()（截至今天的收盤價與配息）計算，結構上拿不到未來資料；不使用 adj_close
      （Yahoo 的還原價是下載當天回溯計算的，策略自己算總報酬最清楚）。
    - 參數（回看 12 個月、跳過最近 1 個月、前 3 名、每月）在看結果前固定，不依結果調整；其他參數留給 2-7。

「12-1 動能」的實際窗口是 11 個月：
    決策日 = 第 t 月最後一個交易日收盤
    動能 = TR(第 t−1 月最後一個交易日) ÷ TR(第 t−12 月最後一個交易日) − 1
    也就是從「12 個月前的月底」到「上個月底」，最近一個月（第 t 月）完全不用（短期反轉效應）。
    SHY（絕對動能過濾的避險資產）用同一個窗口。

總報酬指數 TR（含配息）：每日報酬 = (收盤 P_t + 當天除息的每股配息 D_t) ÷ P_{t−1}，連乘。
    代表配息在除息日以收盤價再投入。只用收盤價會把每次配息當成下跌，低估高配息 ETF（例如 IEF、VNQ）。

動能以美元計算：標的池與 SHY 全部是美元資產，匯率對每一檔的影響相同，排名與「是否低於 SHY」都不受匯率影響。

入選資格：該檔「第一筆資料日 + 13 個月 <= 決策日」（依當時實際可得的資料）；
    「第一筆資料日」是我們下載的資料起點（日曆從 2000-01-03 開始），SPY、QQQ 實際上市更早，
    所以 2001-02 之前它們會被當成資料不足；只影響 2001 年以前的決策，報告的 10／20 年期間不受影響。
    窗口兩端的月底若剛好缺價，往前找最近的收盤價（最多 5 個交易日），找不到則當期不入選。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from src.backtest.market import MarketView
from src.backtest.portfolio import Portfolio
from src.backtest.strategy import KeepTargets

MAX_STALE_DAYS = 5


def _tr_values(close: np.ndarray, divs: np.ndarray) -> np.ndarray:
    """總報酬指數（numpy 版，與日曆等長；缺價日為 NaN，第一筆有效收盤 = 1）。

    成長率 = (P_t + D_t) / P_{t−1}，只在有價格的日子計算。
    缺價日的配息併入「下一個」有價格的日子（價格出現時才算入；第一筆有效收盤之前的配息不計）。
    """
    n = len(close)
    out = np.full(n, np.nan)
    valid = ~np.isnan(close)
    k = int(valid.sum())
    if k == 0:
        return out
    target = np.cumsum(valid) + ~valid  # 每一天的配息要算到第幾個有效日（1 起算）
    d = np.bincount(target, weights=np.nan_to_num(divs), minlength=k + 2)[1 : k + 1]
    cv = close[valid]
    growth = np.ones(k)
    growth[1:] = (cv[1:] + d[1:]) / cv[:-1]
    out[valid] = np.cumprod(growth)
    return out


def total_return_index(history: pd.DataFrame) -> pd.Series:
    """含配息的總報酬指數（第一筆有效收盤 = 1）。缺價日不計（該日的配息併入下一個有價格的日子）。"""
    tr = _tr_values(history["close"].to_numpy(float), history["dividends"].to_numpy(float))
    return pd.Series(tr, index=history.index).dropna()


def _month_codes(calendar: pd.DatetimeIndex) -> np.ndarray:
    return calendar.year.to_numpy() * 12 + calendar.month.to_numpy() - 1


def _value_at_month_end(tr: np.ndarray, codes: np.ndarray, month: pd.Period) -> float:
    """第 month 月最後一個交易日（日曆上）的 TR；當天缺價往前找最多 5 個交易日。"""
    code = month.year * 12 + month.month - 1
    pos = int(np.searchsorted(codes, code, side="right")) - 1
    if pos < 0 or codes[pos] != code:
        return np.nan
    window = tr[max(0, pos - MAX_STALE_DAYS) : pos + 1]
    ok = window[~np.isnan(window)]
    return float(ok[-1]) if len(ok) else np.nan


def momentum_score(
    history: pd.DataFrame, today: pd.Timestamp, lookback: int = 12, skip: int = 1, min_history_months: int = 13
) -> float:
    """截至 today（第 t 月的月底）的動能；資格不符或資料不足回傳 NaN。

    效能（2-7）：動能只需要窗口兩端的總報酬比值，所以總報酬只用「窗口起點前一個月月初」之後的歷史計算
    （比值與起算點無關），並用 numpy 計算（原本 pandas groupby／reindex 的額外負擔佔大部分時間）。
    但資格判斷一定用「完整歷史」的第一筆資料日：
    若用截取後的資料判斷，剛上市不滿 13 個月的 ETF 也會看起來「有 14 個月資料」而被誤判為有資格。
    """
    first = history["close"].first_valid_index()  # 完整歷史的第一筆（資格判斷用）
    if first is None or first + pd.DateOffset(months=min_history_months) > today:
        return np.nan
    month = today.to_period("M")
    window_start = (month - lookback - 1).start_time  # 多留一個月：月底缺價時往前找最多 5 個交易日
    cut = int(history.index.searchsorted(window_start))
    close = history["close"].to_numpy(float)[cut:]
    divs = history["dividends"].to_numpy(float)[cut:]
    codes = _month_codes(history.index[cut:])
    tr = _tr_values(close, divs)
    end = _value_at_month_end(tr, codes, month - skip)  # skip=0 時就是今天（history 只到今天）
    start = _value_at_month_end(tr, codes, month - lookback)
    if np.isnan(end) or np.isnan(start) or start <= 0:
        return np.nan
    return end / start - 1


@dataclass(frozen=True)
class Selection:
    """某個月底的選股結果（報告與測試用）。"""

    date: pd.Timestamp
    scores: dict[str, float]  # 有資格的標的 → 動能
    picks: tuple[str, ...]  # 依動能排序入選的前 N 名
    replaced: tuple[str, ...]  # 入選但動能低於 SHY、被換成 SHY 的
    safe_score: float  # SHY 的動能（沒開過濾為 NaN）
    weights: dict[str, float] = field(default_factory=dict)  # 最終目標權重（含 SHY）


class MomentumRotation:
    """每月最後一個交易日收盤決定、下個月第一個交易日成交，持有動能前 top_n 名，等權重（每月都調回等權重）。

    safe="SHY" 時啟用絕對動能過濾：入選標的動能低於 SHY（同一窗口）時，該位置改持有 SHY。
    可入選的標的不足 top_n 檔時，空位放現金（開啟過濾時放 SHY）。動能相同依代號排序，結果可重現。
    非月底的日子回傳 None。不使用內部狀態：同一物件重跑結果相同。

    reset=False（2-7「不重設等權重」）：用「帳戶目前實際持股」和新選股比較，只賣出被換掉的、
    買進新入選的（新部位平分「淨值 − 保留部位市值」），繼續入選的部位任其漂移、不交易；選股沒變就不下單。
    不重算上個月的選股（第一天沒有持股，必定建倉）。SHY 可能佔多個位置：個股一檔只佔一個位置，
    所以原本 SHY 的位置數 = top_n − 持有的非 SHY 檔數；位置數有變時 SHY 也一起重新分配。
    """

    def __init__(
        self,
        universe: list[str],
        top_n: int = 3,
        lookback: int = 12,
        skip: int = 1,
        safe: str | None = None,
        min_history_months: int = 13,
        reset: bool = True,
    ) -> None:
        self.universe = tuple(dict.fromkeys(t.upper() for t in universe))
        self.safe = safe.upper() if safe else None
        if self.safe in self.universe:
            raise ValueError("避險資產不可同時在標的池中")
        if not 1 <= top_n <= len(self.universe):
            raise ValueError("top_n 必須介於 1 與標的數之間")
        if not 0 <= skip < lookback:
            raise ValueError("必須 0 <= skip < lookback")
        self.top_n, self.lookback, self.skip, self.min_history_months = top_n, lookback, skip, min_history_months
        label = f"動能 {lookback}-{skip} 前 {top_n}"
        self.reset = reset
        self.name = label + (f"＋絕對動能（{self.safe}）" if self.safe else "") + ("" if reset else "（不重設權重）")

    @staticmethod
    def is_month_end(view: MarketView) -> bool:
        nxt = view.next_date
        return nxt is not None and nxt.to_period("M") != view.today.to_period("M")

    def _score(self, view: MarketView, ticker: str) -> float:
        return momentum_score(view.history(ticker), view.today, self.lookback, self.skip, self.min_history_months)

    def select(self, view: MarketView) -> Selection:
        missing = [t for t in (*self.universe, *([self.safe] if self.safe else [])) if t not in view.tickers]
        if missing:
            raise ValueError(f"標的池中的代號沒有價格資料：{missing}")
        scores = {t: self._score(view, t) for t in self.universe}
        scores = {t: s for t, s in scores.items() if not np.isnan(s)}
        ranked = sorted(scores, key=lambda t: (-scores[t], t))
        picks = tuple(ranked[: self.top_n])
        safe_score = self._score(view, self.safe) if self.safe else np.nan
        slot = 1.0 / self.top_n
        weights: dict[str, float] = {}
        replaced = []
        for t in picks:
            if self.safe and not np.isnan(safe_score) and scores[t] < safe_score:
                replaced.append(t)
                weights[self.safe] = weights.get(self.safe, 0.0) + slot
            else:
                weights[t] = weights.get(t, 0.0) + slot
        empty = self.top_n - len(picks)
        if empty and self.safe and not np.isnan(safe_score):
            weights[self.safe] = weights.get(self.safe, 0.0) + empty * slot
        return Selection(view.today, scores, picks, tuple(replaced), safe_score, weights)

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | KeepTargets | None:
        if not self.is_month_end(view):
            return None
        weights = dict(self.select(view).weights)  # 沒列到的持股由引擎出清；空權重 = 全部現金
        return weights if self.reset else self.keep_order(weights, portfolio.held())

    def keep_order(self, weights: dict[str, float], held: list[str]) -> KeepTargets | None:
        """不重設等權重：比較實際持股與新選股，回傳只換掉變動部位的指令；完全沒變回傳 None。"""
        held_set = set(held)
        target = {t for t, w in weights.items() if w > 0}
        keep = {t for t in held_set & target if t != self.safe}
        if self.safe and self.safe in held_set and self.safe in target:
            before = self.top_n - len(held_set - {self.safe})
            after = round(weights[self.safe] * self.top_n)
            if before == after:
                keep.add(self.safe)
        if keep == held_set == target:
            return None
        return KeepTargets(weights, frozenset(keep))
