"""有資金進出（定期定額）時的報酬：TWR（時間加權）與 XIRR（金額加權）。

為什麼不能直接用帳戶淨值？
    定期定額每月入金，帳戶淨值會因為「存錢」而上升。直接拿淨值算報酬、回撤，
    會把入金誤認為賺錢，也會掩蓋下跌（跌的同時剛好入金，淨值看起來沒跌）。

TWR（time-weighted return，時間加權報酬）：衡量「策略本身」
    入金日把當天切成兩段，在「入金那一刻」估一次帳戶價值 P（入金前、持股用成交價）：
        r_t = (P ÷ 昨日淨值) × (今日淨值 ÷ (P + 入金)) − 1
        第一段：舊的錢從昨天收盤到入金那一刻；第二段：全部的錢從入金那一刻到今天收盤。
    昨日淨值為 0（第一筆入金）時第一段視為 1。沒有入金的日子就是 今日淨值 ÷ 昨日淨值 − 1。
    為什麼要切段（提交前檢查發現）：若把入金當成「一早就進來、賺整天的報酬」，
    但錢其實到開盤（或收盤）才買進，入金當天的報酬會被這筆尚未投入的現金稀釋；
    10 年定期定額下，SPY 的單位淨值因此偏離 adj_close 路徑 3.4%，最大回撤也被低估。
    沒提供 P 時（例如外部資料），退回「入金視為一早進來」的近似。
    把每天的 (1 + r_t) 連乘得到「單位淨值」：等於一個從頭到尾不加減碼的人，每 1 元變成多少。
    入金多少、什麼時候入金，都不影響 TWR → 適合比較策略。

XIRR（金額加權報酬）：衡量「投資人實際的年報酬率」
    把每筆入金當作流出（負）、期末淨值當作流入（正），找出讓淨現值 = 0 的年利率 x：
        Σ 金額_i ÷ (1 + x)^(年數_i) = 0，年數_i = (日期_i − 第一筆日期) ÷ 365.25 天
    錢多的時候漲跌影響大、錢少的時候影響小 → 反映投資人真正的經驗。
    天數基準用 365.25 天，與專案其他年化計算一致（單筆投入時 XIRR 會等於年化報酬）；
    Excel 的 XIRR 用 365 天，所以和 Excel 算的結果會有極小差距。

年化報酬、波動、最大回撤一律用單位淨值序列計算（PLAN 設計審查補充）。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.metrics.performance import Drawdown, annualized_volatility, max_drawdown
from src.metrics.returns import annualize

DAYS_PER_YEAR = 365.25


def twr_daily_returns(nav: pd.Series, flows: pd.Series, pre_flow: pd.Series | None = None) -> pd.Series:
    """每日 TWR 報酬，從第一筆入金日開始（之前淨值為 0、沒有報酬可言）。

    nav:      每日收盤淨值
    flows:    入金金額，index 為入金日（同一天多筆會加總）
    pre_flow: 入金那一刻（入金前）的帳戶價值，index 為入金日；None 則視為一早入金（近似）
    """
    flows = flows.groupby(level=0).sum()
    missing = flows.index.difference(nav.index)
    if len(missing):
        raise ValueError(f"入金日沒有淨值資料，無法計算：{list(missing)}")
    flows = flows.reindex(nav.index, fill_value=0.0)
    if (flows > 0).sum() == 0:
        raise ValueError("沒有任何入金")
    first = flows[flows > 0].index[0]
    prev = nav.shift(1).fillna(0.0)
    if pre_flow is None:
        pre = prev.copy()  # 近似：入金前一刻的價值 = 昨日淨值
    else:
        pre = pre_flow.reindex(nav.index).where(flows > 0).fillna(prev)
    first_leg = (pre / prev).where(prev > 0, 1.0)  # 舊的錢：昨日收盤 → 入金那一刻
    second_leg = nav / (pre + flows)  # 全部的錢：入金那一刻 → 今日收盤
    r = first_leg * second_leg - 1
    return r.loc[first:]


def unit_values(nav: pd.Series, flows: pd.Series, pre_flow: pd.Series | None = None) -> pd.Series:
    """單位淨值：第一筆入金「之前」視為 1.0，之後每天乘上 (1 + r_t)。index 從第一筆入金日開始。"""
    return (1 + twr_daily_returns(nav, flows, pre_flow)).cumprod()


def _with_base(units: pd.Series) -> pd.Series:
    """在單位淨值最前面補上「入金前一刻 = 1.0」，第一天的損益（例如換匯價差）才算得進波動與回撤。"""
    base = pd.Series([1.0], index=[units.index[0] - pd.Timedelta(days=1)])
    return pd.concat([base, units])


def twr_metrics(nav: pd.Series, flows: pd.Series, pre_flow: pd.Series | None = None) -> dict:
    """TWR 總報酬、年化報酬、年化波動、最大回撤，全部從單位淨值算。期間從第一筆入金日起。"""
    units = unit_values(nav, flows, pre_flow)
    total = float(units.iloc[-1] - 1)
    series = _with_base(units)
    dd: Drawdown = max_drawdown(series)
    peak = dd.peak_date
    if peak is not None and peak < units.index[0]:
        peak = units.index[0]  # 高點是「入金前一刻」的 1.0 → 以第一筆入金日表示
    return {
        "start": units.index[0],
        "end": units.index[-1],
        "twr": total,
        "twr_annualized": annualize(total, units.index[0], units.index[-1]),
        "volatility": annualized_volatility(series),
        "max_drawdown": dd.max_drawdown,
        "mdd_peak": peak,
        "mdd_trough": dd.trough_date,
    }


def xirr(dates: pd.DatetimeIndex | list, amounts: list[float] | np.ndarray) -> float:
    """金額加權年報酬率：解 Σ 金額_i ÷ (1 + x)^(年數_i) = 0。

    amounts：投入為負、取回（或期末價值）為正，至少要有一正一負。
    用二分搜尋：只要所有投入都在取回之前（定期定額正是如此），淨現值隨 x 遞減、只有一個解。
    """
    dates = pd.DatetimeIndex(dates)
    amounts = np.asarray(amounts, dtype=float)
    if len(dates) != len(amounts) or len(amounts) < 2:
        raise ValueError("日期與金額數量需相同，且至少兩筆")
    if not ((amounts < 0).any() and (amounts > 0).any()):
        raise ValueError("現金流至少要有一筆投入（負）與一筆取回（正）")
    years = np.asarray((dates - dates.min()) / pd.Timedelta(days=DAYS_PER_YEAR), dtype=float)

    def npv(rate: float) -> float:
        return float(np.sum(amounts / (1 + rate) ** years))

    lo, hi = -0.9999, 1.0
    while npv(hi) > 0:  # 報酬很高時把上界往上推
        hi *= 2
        if hi > 1e6:
            raise ValueError("XIRR 無法收斂")
    if npv(lo) < 0:
        raise ValueError("XIRR 無解（虧損幾乎 100%）")
    for _ in range(200):
        mid = (lo + hi) / 2
        if npv(mid) > 0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2
