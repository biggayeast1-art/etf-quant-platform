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

MAX_STALE_DAYS = 5


def total_return_index(history: pd.DataFrame) -> pd.Series:
    """含配息的總報酬指數（第一筆有效收盤 = 1）。缺價日不計（該日的配息併入下一個有價格的日子）。"""
    close = history["close"]
    divs = history["dividends"].fillna(0.0)
    valid = close.notna()
    if not valid.any():
        return pd.Series(dtype=float)
    # 缺價日的配息累積到下一個有效日
    group = valid.cumsum()
    divs_on_valid = divs.groupby(group).sum()
    close_v = close[valid]
    d = pd.Series(divs_on_valid.loc[group[valid]].to_numpy(), index=close_v.index)
    growth = (close_v + d) / close_v.shift(1)
    growth.iloc[0] = 1.0
    return growth.cumprod()


def _value_at_month_end(tr: pd.Series, calendar: pd.DatetimeIndex, month: pd.Period) -> float:
    """第 month 月最後一個交易日（日曆上）的 TR；當天缺價往前找最多 5 個交易日。"""
    in_month = calendar[calendar.to_period("M") == month]
    if len(in_month) == 0:
        return np.nan
    end = in_month[-1]
    pos = calendar.get_loc(end)
    window = calendar[max(0, pos - MAX_STALE_DAYS) : pos + 1]
    values = tr.reindex(window).dropna()
    return float(values.iloc[-1]) if len(values) else np.nan


def momentum_score(
    history: pd.DataFrame, today: pd.Timestamp, lookback: int = 12, skip: int = 1, min_history_months: int = 13
) -> float:
    """截至 today（第 t 月的月底）的動能；資格不符或資料不足回傳 NaN。"""
    first = history["close"].first_valid_index()
    if first is None or first + pd.DateOffset(months=min_history_months) > today:
        return np.nan
    tr = total_return_index(history)
    calendar = history.index
    month = today.to_period("M")
    end = _value_at_month_end(tr, calendar, month - skip)  # skip=0 時就是今天（history 只到今天）
    start = _value_at_month_end(tr, calendar, month - lookback)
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
    """

    def __init__(
        self,
        universe: list[str],
        top_n: int = 3,
        lookback: int = 12,
        skip: int = 1,
        safe: str | None = None,
        min_history_months: int = 13,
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
        self.name = label + (f"＋絕對動能（{self.safe}）" if self.safe else "")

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

    def on_day(self, view: MarketView, portfolio: Portfolio) -> dict[str, float] | None:
        if not self.is_month_end(view):
            return None
        return dict(self.select(view).weights)  # 沒列到的持股由引擎出清；空權重 = 全部現金
