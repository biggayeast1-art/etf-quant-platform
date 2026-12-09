"""新台幣報酬計算：把美元報酬與匯率變動，用複利關係合成新台幣報酬。

核心公式（複利，不可相加）：
    (1 + r_twd) = (1 + r_usd) × (1 + r_fx)

    r_usd = 美元價格日報酬 = price_usd_t / price_usd_{t-1} − 1
    r_fx  = 匯率變動       = usd_twd_t / usd_twd_{t-1} − 1
            （usd_twd = 1 美元換多少新台幣；r_fx > 0 代表美元升值、對台灣投資人有利）
    r_twd = 新台幣報酬     = price_twd_t / price_twd_{t-1} − 1，其中 price_twd = price_usd × usd_twd

手算例子：美元報酬 +10%、匯率 +5% → 1.10 × 1.05 − 1 = 15.5%（不是 15%）。
多出來的 0.5% 是「交叉項」r_usd × r_fx：美元賺到的那 10% 也跟著匯率升值了 5%。

「匯率影響」的定義：
    fx_effect = r_twd − r_usd = r_fx × (1 + r_usd)
    意思是「同一段期間，用新台幣算比用美元算多（或少）賺了多少百分點」，已包含交叉項。
    純粹的匯率變動則看 r_fx。累積版本同理（cum_fx_effect = cum_twd − cum_usd）。

匯率對不到的日期：
    不默默丟掉，也不自己補值。對齊規則沿用 fx.align_fx_to_dates()（只往過去找、最多 7 天），
    對不到的日期列在 TwdReturns.excluded_dates，呼叫端一定看得到。
    這些日期會從計算中排除，下一個有匯率的交易日的報酬會涵蓋被跳過的期間，
    所以價格的漲跌不會遺失，累積報酬仍然等於「期末 / 期初 − 1」。

執行方式（在專案根目錄）：
    .venv\\Scripts\\python -m src.metrics.returns SPY --years 10
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

import pandas as pd

from src.data.fx import align_fx_to_dates, get_fx
from src.data.prices import get_prices


@dataclass
class TwdReturns:
    """新台幣報酬的計算結果。

    daily 欄位：
        price_usd, usd_twd, fx_date, price_twd   計算用的價格與匯率
        r_usd, r_fx, r_twd, fx_effect            日報酬（第一列為 NaN，因為沒有前一天）
        cum_usd, cum_fx, cum_twd, cum_fx_effect  從第一天起算的累積報酬（第一列為 0）
    excluded_dates: 因為對不到匯率而被排除的交易日
    """

    daily: pd.DataFrame
    excluded_dates: pd.DatetimeIndex

    @property
    def n_excluded(self) -> int:
        return len(self.excluded_dates)

    def summary(self) -> dict:
        """整段期間的累積報酬摘要。"""
        last = self.daily.iloc[-1]
        return {
            "start": self.daily.index[0],
            "end": self.daily.index[-1],
            "n_days": len(self.daily),
            "n_excluded": self.n_excluded,
            "cum_usd": last["cum_usd"],
            "cum_fx": last["cum_fx"],
            "cum_twd": last["cum_twd"],
            "cum_fx_effect": last["cum_fx_effect"],
        }


def compute_twd_returns(
    price_usd: pd.Series,
    fx: pd.Series,
    max_stale_days: int = 7,
) -> TwdReturns:
    """計算美元報酬、匯率變動與新台幣報酬（日報酬＋累積報酬）。

    price_usd: 美元價格，index 為交易日（建議用 adj_close，已含配息再投入）
    fx:        usd_twd 匯率（1 美元 = 多少新台幣），index 為匯率日期
    """
    price_usd = price_usd.dropna().sort_index()
    if price_usd.empty:
        raise ValueError("price_usd 沒有資料")

    aligned = align_fx_to_dates(fx, price_usd.index, max_stale_days=max_stale_days)
    df = pd.DataFrame(
        {
            "price_usd": price_usd.to_numpy(),
            "usd_twd": aligned["usd_twd"].to_numpy(),
            "fx_date": aligned["fx_date"].to_numpy(),
        },
        index=price_usd.index,
    )

    missing = df["usd_twd"].isna()
    excluded_dates = df.index[missing]
    df = df[~missing].copy()
    if len(df) < 2:
        raise ValueError(f"有匯率的交易日少於 2 天，無法計算報酬（排除了 {len(excluded_dates)} 天）")

    df["price_twd"] = df["price_usd"] * df["usd_twd"]

    # 日報酬：三者都用同一組交易日計算，所以複利關係會精確成立
    df["r_usd"] = df["price_usd"].pct_change()
    df["r_fx"] = df["usd_twd"].pct_change()
    df["r_twd"] = df["price_twd"].pct_change()
    df["fx_effect"] = df["r_twd"] - df["r_usd"]

    # 累積報酬：以第一天為基準，等同「當天價格 / 第一天價格 − 1」
    df["cum_usd"] = df["price_usd"] / df["price_usd"].iloc[0] - 1
    df["cum_fx"] = df["usd_twd"] / df["usd_twd"].iloc[0] - 1
    df["cum_twd"] = df["price_twd"] / df["price_twd"].iloc[0] - 1
    df["cum_fx_effect"] = df["cum_twd"] - df["cum_usd"]

    return TwdReturns(daily=df, excluded_dates=excluded_dates)


def twd_returns_for(
    ticker: str,
    start: str,
    end: str | None = None,
    price_column: str = "adj_close",
) -> TwdReturns:
    """方便用的入口：直接用代號與期間計算新台幣報酬（資料來自 get_prices / get_fx）。"""
    prices = get_prices(ticker, start=start, end=end)
    return compute_twd_returns(prices[price_column], get_fx())


def annualize(total_return: float, start: pd.Timestamp, end: pd.Timestamp) -> float:
    """把累積報酬換算成年化報酬（以日曆天計算年數）。"""
    years = (end - start) / pd.Timedelta(days=365.25)
    return (1 + total_return) ** (1 / years) - 1


def main() -> None:
    parser = argparse.ArgumentParser(description="計算 ETF 的美元報酬、匯率影響與新台幣報酬")
    parser.add_argument("ticker", help="ETF 代號，例如 SPY")
    parser.add_argument("--years", type=int, default=10, help="往回看幾年，預設 10")
    args = parser.parse_args()

    start = (pd.Timestamp.today().normalize() - pd.DateOffset(years=args.years)).strftime("%Y-%m-%d")
    result = twd_returns_for(args.ticker, start=start)
    s = result.summary()

    print(f"{args.ticker.upper()}  {s['start']:%Y-%m-%d} ~ {s['end']:%Y-%m-%d}（{s['n_days']} 個交易日）")
    if s["n_excluded"]:
        ex = result.excluded_dates
        # 被排除的日期不一定連續，所以寫「最早／最晚」而不是區間
        print(f"  注意：{s['n_excluded']} 個交易日對不到匯率而被排除（最早 {ex[0]:%Y-%m-%d}，最晚 {ex[-1]:%Y-%m-%d}）")
    for label, key in [("美元累積報酬", "cum_usd"), ("匯率變動", "cum_fx"), ("新台幣累積報酬", "cum_twd")]:
        print(f"  {label:<8} {s[key]:>9.2%}   年化 {annualize(s[key], s['start'], s['end']):>7.2%}")
    print(f"  匯率影響（台幣 − 美元） {s['cum_fx_effect'] * 100:>+8.2f} 個百分點")


if __name__ == "__main__":
    main()
