"""回測用的市場資料：價格、配息、匯率，全部對齊到同一份交易日曆。

MarketData  引擎看得到全部資料（它需要知道每天的成交價）。
MarketView  交給策略的「唯讀視窗」：只看得到截至今天的資料，結構上拿不到未來。

設計重點：
    - 交易日曆以 SPY 的交易日為準（PLAN 設計決定），其他 ETF 對到這份日曆，缺的日子為 NaN（中途缺價）。
    - 用原始價格 open／close（yfinance 已回溯做分割調整）＋ dividends，不用 adj_close。
      stock_splits 欄位刻意不讀：價格與配息都已調整過，再處理一次股數會被重複調整。
    - 結束日 = min(匯率最後一天, 日曆最後一天)，與篩選器相同。
    - 匯率兩種「已知」版本（FRED 是紐約中午報價）：
        fx_close[i]   = t 日或之前最近的匯率；16:00 收盤時已知 → next_close 成交、收盤估值使用
        fx_before[i]  = t 日「之前」最近的匯率；09:30 開盤時當天中午的匯率還沒出來 → next_open 成交使用
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.data.fx import align_fx_to_dates

PRICE_COLUMNS = ("open", "close", "dividends")


def _align_to_calendar(df: pd.DataFrame, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    missing = [c for c in PRICE_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"價格資料缺少欄位：{missing}")
    df = df.sort_index()
    out = df[["open", "close"]].reindex(calendar)

    # 配息：除息日若不在日曆上（極少見），歸到下一個交易日，不可默默丟掉；
    # 日曆開始之前的配息則丟掉（否則 searchsorted 會把它們全部堆到第一天）
    divs = df["dividends"].fillna(0.0)
    divs = divs[(divs > 0) & (divs.index >= calendar[0])]
    out["dividends"] = 0.0
    if not divs.empty:
        pos = calendar.searchsorted(divs.index)  # 第一個 >= 除息日的交易日
        keep = pos < len(calendar)
        sums = pd.Series(divs.to_numpy()[keep]).groupby(pos[keep]).sum()
        out.iloc[sums.index.to_numpy(), out.columns.get_loc("dividends")] = sums.to_numpy()
    return out


class MarketData:
    def __init__(
        self,
        prices: dict[str, pd.DataFrame],
        fx: pd.Series,
        calendar_ticker: str = "SPY",
        fx_same_day: bool = True,
    ) -> None:
        """calendar_ticker：用哪一檔的交易日當日曆（3-2：台灣掛牌用 00646.TW、倫敦掛牌用 CSPX.L）。

        fx_same_day：該交易所收盤時，當天的匯率是否已經公布。匯率是紐約中午的報價（FRED DEXTAUS），
        美國收盤（紐約 16:00）已知 → True；倫敦收盤（紐約 11:30）、台灣收盤（紐約前一晚）還不知道 → False，
        這時「收盤時已知的匯率」只能用前一天以前的，不可前視。
        """
        if calendar_ticker not in prices:
            raise ValueError(f"交易日曆用的 {calendar_ticker} 不在價格資料中")
        fx = fx.dropna()
        if fx.empty:
            raise ValueError("沒有匯率資料")

        calendar = pd.DatetimeIndex(prices[calendar_ticker]["close"].dropna().index).sort_values()
        calendar = calendar[calendar <= fx.index.max()]
        if len(calendar) < 2:
            raise ValueError("交易日不足兩天，無法回測")
        self.dates = calendar
        self.calendar_ticker = calendar_ticker

        self.frames = {t.upper(): _align_to_calendar(df, calendar) for t, df in prices.items()}
        self.tickers = tuple(sorted(self.frames))
        # numpy 陣列給引擎逐日讀取（比每天用 .loc 快很多）
        self.open = {t: f["open"].to_numpy(float) for t, f in self.frames.items()}
        self.close = {t: f["close"].to_numpy(float) for t, f in self.frames.items()}
        self.dividends = {t: f["dividends"].to_numpy(float) for t, f in self.frames.items()}

        self.fx_close = align_fx_to_dates(fx, calendar)["usd_twd"].to_numpy(float)
        # 往前一個日曆天再找「當天或之前」= 嚴格早於 t 日的匯率
        self.fx_before = align_fx_to_dates(fx, calendar - pd.Timedelta(days=1))["usd_twd"].to_numpy(float)
        self.fx_same_day = fx_same_day
        # 收盤時已知的匯率：收盤成交、第 0 天入金、策略的入金估計用這個（估值是事後量測，用 fx_close）
        self.fx_known = self.fx_close if fx_same_day else self.fx_before

    def index_range(self, start: str | None, end: str | None) -> tuple[int, int]:
        """回測期間在日曆上的 (起始位置, 結束位置)，兩端都包含。起始日為第一個 >= start 的交易日。"""
        i0 = 0 if start is None else int(self.dates.searchsorted(pd.Timestamp(start)))
        i1 = len(self.dates) - 1 if end is None else int(self.dates.searchsorted(pd.Timestamp(end), side="right")) - 1
        if i0 >= len(self.dates) or i1 - i0 < 1:
            raise ValueError(f"期間 {start} ~ {end} 內的交易日不足兩天")
        return i0, i1

    def execution_price(self, ticker: str, i: int, execution: str) -> float:
        return (self.open if execution == "next_open" else self.close)[ticker][i]

    def execution_fx(self, i: int, execution: str) -> float:
        """成交當下已知的匯率：開盤只能用前一天以前的；收盤用收盤時已知的（美國收盤 = 當天，其他市場 = 前一天以前）。"""
        return self.fx_before[i] if execution == "next_open" else self.fx_known[i]


class MarketView:
    """策略看到的唯讀視窗：只包含截至 today（第 i 個交易日收盤）的資料。

    可以看到回測起始日之前的歷史（之後的動能策略需要暖機資料），但絕對看不到 today 之後。
    """

    def __init__(
        self,
        market: MarketData,
        i: int,
        start_index: int,
        contribution_tomorrow: bool = False,
        expected_contribution: float = 0.0,
        min_trade: float = 0.0,
    ) -> None:
        self._market = market
        self._i = i
        self._start = start_index
        self._contribution_tomorrow = contribution_tomorrow
        self._expected_contribution = expected_contribution
        self._min_trade = min_trade

    @property
    def today(self) -> pd.Timestamp:
        return self._market.dates[self._i]

    @property
    def is_first_day(self) -> bool:
        return self._i == self._start

    @property
    def contribution_tomorrow(self) -> bool:
        """下一個交易日是否有入金（帳戶的入金計畫事先就訂好，像券商定期定額的扣款日，不涉及未來價格）。"""
        return self._contribution_tomorrow

    @property
    def expected_contribution(self) -> float:
        """明天預計入金的美元金額（估計值，只供決策）：新台幣金額 ÷ (今天已知匯率 × (1 + 換匯價差))。
        實際入金用成交當下的匯率，會略有不同。明天沒有入金時為 0。"""
        return self._expected_contribution

    @property
    def min_trade(self) -> float:
        """一般下單的最低交易金額（低於此金額的調整引擎不會執行）。策略可用來避免發出做不到的單。"""
        return self._min_trade

    @property
    def next_date(self) -> pd.Timestamp | None:
        """下一個交易日（資料的交易日曆；沒有下一天時為 None）。

        交易所休市日事先公告，知道「明天是哪一天」不涉及未來價格。
        簡化：少數臨時休市（例如 2012 年颶風 Sandy 停市兩天）事先不可知，這裡等於提前知道了；
        只影響這幾天的「下一個交易日是否跨月／跨季」判斷，影響極小。
        """
        nxt = self._i + 1
        return self._market.dates[nxt] if nxt < len(self._market.dates) else None

    @property
    def tickers(self) -> tuple[str, ...]:
        return self._market.tickers

    def history(self, ticker: str) -> pd.DataFrame:
        """截至今天的 open／close／dividends（複本，策略改了也不影響引擎）。"""
        return self._market.frames[ticker].iloc[: self._i + 1].copy()

    def close(self, ticker: str) -> float:
        return float(self._market.close[ticker][self._i])

    def last_close(self, ticker: str) -> float:
        """截至今天最近一個有價格的收盤價（今天缺價時往前找；完全沒有則 NaN）。"""
        return last_valid(self._market.close[ticker], self._i, self._i)[0]


def load_market(tickers: list[str], calendar_ticker: str = "SPY", fx_same_day: bool = True) -> MarketData:
    """從本地快取（沒有就下載）載入價格與匯率。"""
    from src.data.fx import get_fx
    from src.data.prices import get_prices

    names = sorted({t.upper() for t in tickers} | {calendar_ticker})
    prices = {t: get_prices(t) for t in names}
    return MarketData(prices, get_fx(), calendar_ticker=calendar_ticker, fx_same_day=fx_same_day)


def last_valid(values: np.ndarray, i: int, max_back: int) -> tuple[float, int]:
    """往回找最近一個非 NaN 的值，回傳 (值, 往回了幾天)。超過 max_back 天回傳 (NaN, 天數)。"""
    for back in range(max_back + 1):
        j = i - back
        if j < 0:
            break
        if not np.isnan(values[j]):
            return float(values[j]), back
    return float("nan"), max_back + 1
