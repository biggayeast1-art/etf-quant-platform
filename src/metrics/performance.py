"""基本績效指標：年化報酬、年化波動、最大回撤。

輸入統一用「價值序列」：以日期為索引的價格或淨值（例如 price_usd、price_twd）。
同一組函式丟美元序列就得到美元指標，丟新台幣序列就得到新台幣指標，不用寫兩套。

假設（要寫清楚，換算方式不同數字就會不同）：
    年化報酬：沿用 returns.annualize()，以日曆天換算年數（365.25 天 / 年）。
    年化波動：日報酬標準差 × √252。
        - 252 = 美股一年大約的交易日數。
        - 標準差用樣本標準差（ddof=1）。
        - 假設每個日報酬的間隔相同；若中間有日期因匯率對不到而被排除，
          那一天的報酬會涵蓋兩個交易日，這種情況很少，影響可忽略。
    最大回撤：從「之前的最高點」跌到之後最低點的最大跌幅，以負數表示（−0.25 = 跌 25%）。

執行方式（在專案根目錄）：
    .venv\\Scripts\\python -m src.metrics.performance SPY QQQ --years 10
"""

from __future__ import annotations

import argparse
import math
from dataclasses import dataclass

import pandas as pd

from src.metrics.returns import TwdReturns, annualize, twd_returns_for

TRADING_DAYS_PER_YEAR = 252


def _clean(values: pd.Series) -> pd.Series:
    values = values.dropna().sort_index()
    if len(values) < 2:
        raise ValueError("價值序列至少要有 2 筆資料")
    if (values <= 0).any():
        raise ValueError("價值序列必須大於 0")
    return values


def annualized_return(values: pd.Series) -> float:
    """年化報酬：期末 / 期初 − 1，再用 returns.annualize() 換算成每年。"""
    values = _clean(values)
    total = values.iloc[-1] / values.iloc[0] - 1
    return annualize(total, values.index[0], values.index[-1])


def annualized_volatility(values: pd.Series, periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    """年化波動：日報酬的樣本標準差 × √252。"""
    daily = _clean(values).pct_change().dropna()
    if len(daily) < 2:
        raise ValueError("至少要有 2 個日報酬才能算標準差（也就是 3 筆價值）")
    return daily.std(ddof=1) * math.sqrt(periods_per_year)


@dataclass
class Drawdown:
    """最大回撤的結果。

    max_drawdown: 最大跌幅（負數；0 代表從沒跌過）
    peak_date:    跌之前的最高點日期
    trough_date:  跌到最低的日期
    """

    max_drawdown: float
    peak_date: pd.Timestamp | None
    trough_date: pd.Timestamp | None


def max_drawdown(values: pd.Series) -> Drawdown:
    """最大回撤與發生期間。

    做法：每天記下「到今天為止的最高價」（running max），
    回撤 = 今天價格 / 歷史最高價 − 1，取最小值就是最大回撤；
    高點日期 = 最低點之前，價格最高的那天（同樣高的有好幾天時，取第一次達到的那天）。
    若同樣深的回撤發生不只一次，取最早的那一次。
    """
    values = _clean(values)
    running_max = values.cummax()
    drawdown = values / running_max - 1

    worst = drawdown.min()
    if worst == 0:
        return Drawdown(0.0, None, None)

    trough_date = drawdown.idxmin()
    peak_date = values.loc[:trough_date].idxmax()
    return Drawdown(float(worst), peak_date, trough_date)


def summarize(result: TwdReturns) -> pd.DataFrame:
    """對同一段期間，分別算美元與新台幣的三個指標，回傳兩列的表格。"""
    rows = {}
    for label, column in [("USD", "price_usd"), ("TWD", "price_twd")]:
        values = result.daily[column]
        dd = max_drawdown(values)
        rows[label] = {
            "annual_return": annualized_return(values),
            "annual_volatility": annualized_volatility(values),
            "max_drawdown": dd.max_drawdown,
            "mdd_peak": dd.peak_date,
            "mdd_trough": dd.trough_date,
        }
    # orient="index" 讓每個欄位保留自己的型態（.T 轉置會把數字和日期混成 object）
    return pd.DataFrame.from_dict(rows, orient="index")


def _format_period(peak, trough) -> str:
    if pd.isna(peak) or pd.isna(trough):
        return "（無回撤）"
    return f"（{peak:%Y-%m-%d} → {trough:%Y-%m-%d}）"


def main() -> None:
    parser = argparse.ArgumentParser(description="計算 ETF 的年化報酬、年化波動、最大回撤（美元與新台幣）")
    parser.add_argument("tickers", nargs="+", help="ETF 代號，例如 SPY QQQ")
    parser.add_argument("--years", type=int, default=10, help="往回看幾年，預設 10")
    args = parser.parse_args()

    start = (pd.Timestamp.today().normalize() - pd.DateOffset(years=args.years)).strftime("%Y-%m-%d")
    for ticker in args.tickers:
        result = twd_returns_for(ticker, start=start)
        table = summarize(result)
        s = result.summary()
        print(f"\n{ticker.upper()}  {s['start']:%Y-%m-%d} ~ {s['end']:%Y-%m-%d}"
              + (f"（{s['n_excluded']} 個交易日對不到匯率被排除）" if s["n_excluded"] else ""))
        for label, row in table.iterrows():
            print(f"  {label}  年化報酬 {row['annual_return']:>7.2%}  年化波動 {row['annual_volatility']:>7.2%}  "
                  f"最大回撤 {row['max_drawdown']:>8.2%}{_format_period(row['mdd_peak'], row['mdd_trough'])}")


if __name__ == "__main__":
    main()
