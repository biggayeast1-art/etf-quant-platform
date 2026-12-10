"""3-3 代理序列：用 SPY（2000 年起）推估三條途徑在實際資料開始之前的價格，給結果範圍工具的長年期使用。

為什麼需要：CSPX 2015 年、00646 2015-12 才有可靠資料，VOO 2010-09 才成立；SPY 從 2000 年就有。

三條代理序列（都從 SPY 的收盤價與配息出發，差異只在「股息稅在哪一層扣、扣多少」與「每年的費用差」）：
    途徑 1（VOO）    SPY 加回費用率差（SPY 0.0945% − VOO 0.03%），仍是配息型 → 引擎在投資人層級預扣 30%
    途徑 3（CSPX）   累積型：股息在基金內扣 15% 後於除息日以收盤價再投入；加回費用率差（SPY − CSPX 0.07%）
    途徑 2（00646）  累積型、新台幣計價：股息在基金內扣 30% 再投入；加回 VOO 的費用率差，
                     再扣「00646 淨值比 VOO（扣 30%）每年落後 0.60 個百分點」（nav_gap.py 在 2015-12～2026-11 量到的），
                     最後乘上當天的匯率換成新台幣（00646 T 日淨值跟美國 T 日收盤同步，見 nav_gap.py）

每年的差距一律用「連續複利」（對數）表示：第 t 天乘上 exp(g × 天數 ÷ 365.25)，和 nav_gap.py 的拆解同一個單位。

限制（頁面要說明）：
    - 途徑 2 的 0.60 是在重疊期間量出來的（校準），所以重疊期間的「年化差距」接近 0 是設計使然；
      真正的驗證是逐年差距與追蹤誤差。早期 00646 規模小、費率級距較高，實際落後可能更多。
    - 代理序列沒有溢折價（途徑 2）與倫敦收盤時點（途徑 3），短期的差距主要來自這兩項。
    - 費用率是今天的數字（SPY、VOO 為二手來源，見 docs/ROUTES_VERIFICATION.md 第 2 節），套用到過去。
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from src.data.fx import align_fx_to_dates
from src.routes.nav_gap import in_twd, total_return_index

SPY_TER = 0.000945
VOO_TER = 0.0003
CSPX_TER = 0.0007
US_WITHHOLDING = 0.30  # 美國對非居民（台灣基金、台灣個人）的股息預扣稅
IRELAND_WITHHOLDING = 0.15  # 愛爾蘭基金適用美愛租稅協定
ROUTE2_FUND_DRAG = 0.0060  # 00646 淨值比 VOO（扣 30%）每年落後（連續複利），nav_gap.py 2015-12-14～2026-11-27
DAYS_PER_YEAR = 365.25


def growth_factor(index: pd.DatetimeIndex, annual_rate: float) -> np.ndarray:
    """每一天相對第一天的連續複利因子 exp(g × 天數 ÷ 365.25)。g > 0 表示每年多賺、g < 0 表示每年少賺。"""
    days = (index - index[0]).days.to_numpy(float)
    return np.exp(annual_rate * days / DAYS_PER_YEAR)


def fee_adjusted(df: pd.DataFrame, annual_gap: float) -> pd.DataFrame:
    """配息型：開盤、收盤、配息都乘上同一個因子。殖利率不變，含息報酬每年多 annual_gap（連續複利）。"""
    f = growth_factor(df.index, annual_gap)
    out = pd.DataFrame(index=df.index)
    for col in ("open", "close"):
        out[col] = df[col].to_numpy(float) * f
    out["dividends"] = df["dividends"].fillna(0.0).to_numpy(float) * f
    return out


def accumulating(df: pd.DataFrame, tax_rate: float, annual_gap: float) -> pd.DataFrame:
    """累積型：股息扣 tax_rate 後在除息日以收盤價再投入，價格本身就是含息報酬，不再配息。

    收盤 = 第一天收盤 × 含息報酬指數 × 費用因子；開盤用原始的「開盤 ÷ 收盤」比例換算（途徑比較用收盤成交，開盤只是備用欄位）。
    """
    index = total_return_index(df["close"], df["dividends"], tax_rate).to_numpy(float)
    close = float(df["close"].iloc[0]) * index * growth_factor(df.index, annual_gap)
    out = pd.DataFrame(index=df.index)
    out["open"] = close * (df["open"] / df["close"]).to_numpy(float)
    out["close"] = close
    out["dividends"] = 0.0
    return out


def to_twd(df: pd.DataFrame, fx: pd.Series) -> pd.DataFrame:
    """美元價格乘上當天（或之前最近一天）的匯率，換成新台幣計價。"""
    rate = align_fx_to_dates(fx, df.index)["usd_twd"].to_numpy(float)
    if np.isnan(rate).any():
        raise ValueError("部分日期沒有可用的匯率")
    out = df.copy()
    out["open"] = df["open"].to_numpy(float) * rate
    out["close"] = df["close"].to_numpy(float) * rate
    return out


def proxy_prices(spy: pd.DataFrame, fx: pd.Series) -> dict[str, pd.DataFrame]:
    """三條途徑的代理價格，key 與實際標的相同，可以直接交給 compare.run_route。"""
    spy = spy[["open", "close", "dividends"]].dropna(subset=["close"])
    return {
        "VOO": fee_adjusted(spy, SPY_TER - VOO_TER),
        "CSPX.L": accumulating(spy, IRELAND_WITHHOLDING, SPY_TER - CSPX_TER),
        "00646.TW": to_twd(accumulating(spy, US_WITHHOLDING, SPY_TER - VOO_TER - ROUTE2_FUND_DRAG), fx),
    }


# ---------- 重疊期間驗證 ----------
def tracking(proxy: pd.Series, actual: pd.Series, start: str, end: str) -> dict:
    """代理序列和實際序列（同一幣別、都是含息報酬水準）在 [start, end] 的差距。各自用自己的交易日，不互相補值。

    annual_gap      年化差距（連續複利）= ln(代理期末 ÷ 期初) ÷ 年數 − 實際的同一數字；正值 = 代理序列高估
    tracking_error  月報酬差距（對數）的標準差 × √12：短期的偏離有多大
    year_min／max   完整日曆年的差距（對數，不年化）最小、最大
    """
    proxy = proxy.dropna().loc[start:end]
    actual = actual.dropna().loc[start:end]
    s = max(proxy.index[0], actual.index[0])
    e = min(proxy.index[-1], actual.index[-1])
    proxy, actual = proxy.loc[s:e], actual.loc[s:e]
    years = (e - s).days / DAYS_PER_YEAR

    def log_total(x: pd.Series) -> float:
        return math.log(float(x.iloc[-1]) / float(x.iloc[0]))

    monthly = pd.DataFrame({
        "proxy": np.log(proxy.groupby(proxy.index.to_period("M")).last()).diff(),
        "actual": np.log(actual.groupby(actual.index.to_period("M")).last()).diff(),
    }).dropna()
    yearly = pd.DataFrame({
        "proxy": np.log(proxy.groupby(proxy.index.year).last()).diff(),
        "actual": np.log(actual.groupby(actual.index.year).last()).diff(),
    }).dropna()
    # 完整年度：有前一年底的值（所以第一年不算），而且年底在期間內（期末在 12/28 之後才算最後一年完整）
    ends_in_december = e.month == 12 and e.day >= 28
    full_years = [y for y in yearly.index if s.year < y and (y < e.year or ends_in_december)]
    year_gap = (yearly["proxy"] - yearly["actual"]).loc[full_years]
    return {
        "start": s,
        "end": e,
        "years": years,
        "annual_gap": (log_total(proxy) - log_total(actual)) / years,
        "tracking_error": float((monthly["proxy"] - monthly["actual"]).std() * math.sqrt(12)),
        "year_min": float(year_gap.min()) if len(year_gap) else float("nan"),
        "year_max": float(year_gap.max()) if len(year_gap) else float("nan"),
        "n_years": len(year_gap),
    }


def validation_table(spy: pd.DataFrame, actual: dict[str, pd.DataFrame], nav: pd.DataFrame, fx: pd.Series,
                     end: str) -> pd.DataFrame:
    """重疊期間：代理序列 vs 實際（新台幣、含息、投資人成本之前）。途徑 1 兩邊都用「股息扣 30% 再投入」的報酬指數。"""
    proxies = proxy_prices(spy, fx)
    voo = actual["VOO"]
    rows = [
        ("途徑 1：VOO（扣 30% 再投入）",
         in_twd(total_return_index(proxies["VOO"]["close"], proxies["VOO"]["dividends"], US_WITHHOLDING), fx),
         in_twd(total_return_index(voo["close"], voo["dividends"], US_WITHHOLDING), fx)),
        ("途徑 3：CSPX", in_twd(proxies["CSPX.L"]["close"], fx), in_twd(actual["CSPX.L"]["close"].dropna(), fx)),
        ("途徑 2：00646 淨值", proxies["00646.TW"]["close"], nav["nav"]),
        ("途徑 2：00646 市價", proxies["00646.TW"]["close"], nav["price"]),
    ]
    out = []
    for label, p, a in rows:
        start = str(a.dropna().index[0].date())
        out.append({"比較": label, **tracking(p, a, start, end)})
    return pd.DataFrame(out)


def backtest_check(prices: dict[str, pd.DataFrame], proxies: dict[str, pd.DataFrame], fx: pd.Series,
                   start: str, end: str) -> pd.DataFrame:
    """同一期間、同樣的成本與現金流，分別用實際價格與代理價格跑 3-2 的途徑回測，比較投資人層級 XIRR（變現後）。
    這是頁面上要寫的「推估誤差」：代理序列放進完整的成本與稅之後，跟實際差多少。"""
    from src.routes.compare import MODES, default_routes, run_route
    from src.routes.investor import investor_view

    rows = []
    for mode, label in MODES.items():
        for route in default_routes():
            actual = investor_view(run_route(route, mode, prices, fx, start, end)).xirr()
            proxy = investor_view(run_route(route, mode, proxies, fx, start, end)).xirr()
            rows.append({"方案": label, "途徑": route.label, "XIRR（實際）": actual, "XIRR（代理）": proxy,
                         "代理 − 實際（pp）": (proxy - actual) * 100})
    return pd.DataFrame(rows)
