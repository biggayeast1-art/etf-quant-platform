"""00646 比 CSPX 少的報酬，拆成三段（3-2；拆解完成前，報告不可把整段差距寫成途徑 2 的年化成本）。

全部是「投資人成本之前」的報酬（不含手續費、滑價、換匯價差、證交稅），以新台幣計。
用「連續複利年化報酬」= ln(期末 ÷ 期初) ÷ 年數，三段可以直接相加、剛好等於總差距（一般的年化報酬不能相加）。

    總差距 = CSPX − 00646 市價
           = [CSPX − VOO（股息扣 30% 再投入）]     倫敦 UCITS 相對直接持有美國 ETF：股息稅 15% vs 30%、費用率、倫敦收盤時點
           + [VOO（扣 30%）− 00646 淨值]          00646 基金本身的落後：內扣費用（0.36%）、現金部位、交易成本、淨值匯率的時點
           + [00646 淨值 − 00646 市價]            期初、期末的溢折價（只跟這兩天有關，不是每年發生的成本）

時間對齊（用資料驗證過，見 tests/test_routes_nav_gap.py 的說明）：
    - 00646 日期 T 的淨值，跟美國 T 日收盤同步（日報酬相關 0.94）：淨值是台灣 T+1 日清晨才算得出來。
    - 00646 日期 T 的市價（台北 13:30），主要反映美國 T−1 日的收盤（相關 0.70）。
    → 官網的「折溢價」= T 日市價 ÷ T 日淨值 − 1，比的是兩個不同時點，裡面大部分是「台灣收盤後美國又漲跌多少」，
      不全是真正的溢價。所以期初、期末各移動 ±1 天，看這一段有多不穩定。
    - CSPX 倫敦收盤（紐約 11:30）、VOO 紐約收盤，匯率都用同一日的紐約中午匯率（這是量測，不是交易決策，用最接近的時點）。
"""

from __future__ import annotations

import math

import pandas as pd

from src.data.fx import align_fx_to_dates


def log_rate(start_value: float, end_value: float, years: float) -> float:
    """連續複利年化報酬：ln(期末 ÷ 期初) ÷ 年數。"""
    return math.log(end_value / start_value) / years


def total_return_index(close: pd.Series, dividends: pd.Series, tax_rate: float) -> pd.Series:
    """含息報酬指數：除息日把稅後股息以當日收盤價再投入。1 + r_t = (收盤_t + 股息_t × (1 − 稅率)) ÷ 收盤_{t−1}。"""
    div = dividends.reindex(close.index).fillna(0.0)
    growth = (close + div * (1 - tax_rate)) / close.shift(1)
    return growth.fillna(1.0).cumprod()


def in_twd(values: pd.Series, fx: pd.Series) -> pd.Series:
    rate = align_fx_to_dates(fx, values.index)["usd_twd"]
    if rate.isna().any():
        raise ValueError("部分日期沒有可用的匯率")
    return values * rate.to_numpy()


def _at(series: pd.Series, date: pd.Timestamp, side: str) -> pd.Timestamp:
    """series 在 date 當天或之後（start）／之前（end）的第一個日期。"""
    idx = series.dropna().index
    pos = idx.searchsorted(date, "left") if side == "start" else idx.searchsorted(date, "right") - 1
    if not 0 <= pos < len(idx):
        raise ValueError(f"{date.date()} 超出資料範圍")
    return idx[pos]


def decompose(
    nav: pd.DataFrame,
    cspx_close: pd.Series,
    voo: pd.DataFrame,
    fx: pd.Series,
    start: str,
    end: str,
    voo_tax: float = 0.30,
) -> dict:
    """回傳各段的年化報酬與差距（皆為連續複利年化，單位：小數；× 100 = 個百分點）。

    nav：00646 的 nav、price 欄（src/data/nav.py）；voo：close、dividends 欄（美元）。
    期初、期末用 00646 有淨值的日子（start 當天或之後、end 當天或之前）；其他標的用同一日期或之前最近的一天。
    """
    s = _at(nav["nav"], pd.Timestamp(start), "start")
    e = _at(nav["nav"], pd.Timestamp(end), "end")
    years = (e - s).days / 365.25

    cspx_twd = in_twd(cspx_close.dropna(), fx)
    voo_twd = in_twd(total_return_index(voo["close"], voo["dividends"], voo_tax), fx)

    def rate(series: pd.Series) -> float:
        a, b = _at(series, s, "end"), _at(series, e, "end")
        return log_rate(float(series[a]), float(series[b]), years)

    r_cspx, r_voo = rate(cspx_twd), rate(voo_twd)
    r_nav, r_price = rate(nav["nav"]), rate(nav["price"])
    prem_s = float(nav.loc[s, "price"] / nav.loc[s, "nav"] - 1)
    prem_e = float(nav.loc[e, "price"] / nav.loc[e, "nav"] - 1)
    return {
        "start": s,
        "end": e,
        "years": years,
        "cspx": r_cspx,
        "voo_net": r_voo,
        "nav_00646": r_nav,
        "price_00646": r_price,
        "premium_start": prem_s,
        "premium_end": prem_e,
        "gap_total": r_cspx - r_price,
        "gap_cspx_vs_voo": r_cspx - r_voo,
        "gap_fund_drag": r_voo - r_nav,
        "gap_premium": r_nav - r_price,  # = [ln(1 + 期初溢價) − ln(1 + 期末溢價)] ÷ 年數
    }


def premium_sensitivity(nav: pd.DataFrame, cspx_close: pd.Series, voo: pd.DataFrame, fx: pd.Series,
                        start: str, end: str) -> pd.DataFrame:
    """期初、期末各移動 −1／0／+1 個（00646 淨值的）交易日，看三段差距怎麼變。"""
    idx = nav["nav"].dropna().index
    s0, e0 = idx.searchsorted(pd.Timestamp(start)), idx.searchsorted(pd.Timestamp(end), "right") - 1
    rows = []
    for ds in (-1, 0, 1):
        for de in (-1, 0, 1):
            if not (0 <= s0 + ds < len(idx) and 0 <= e0 + de < len(idx)):
                continue
            d = decompose(nav, cspx_close, voo, fx, str(idx[s0 + ds].date()), str(idx[e0 + de].date()))
            rows.append({"期初移動": ds, "期末移動": de, **{k: d[k] for k in (
                "start", "end", "premium_start", "premium_end", "gap_total", "gap_cspx_vs_voo", "gap_fund_drag",
                "gap_premium")}})
    return pd.DataFrame(rows)
