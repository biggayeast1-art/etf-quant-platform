"""風險調整指標（2-6）：Sharpe、Sortino、Calmar、最長回本時間、alpha／beta，以及顯著性檢定。

輸入一律是「單位淨值」序列（有入金的策略用 TWR 單位淨值，單筆投入就是淨值 ÷ 本金），
無風險報酬用 src/data/rates.py 依日曆天累計的「每段期間」報酬。

定義：
    超額報酬 e_t = r_t − rf_t（r_t = 單位淨值的日報酬）
    Sharpe  = 平均(e) × 252 ÷ (標準差(e, ddof=1) × √252)
              用算術平均；表上的年化報酬是幾何平均（CAGR），兩者不同是正常的，波動越大差越多。
    Sortino = 平均(e) × 252 ÷ (下檔偏差 × √252)
              下檔偏差 = √( Σ min(e_t, 0)² ÷ N )，N = 全部天數：超額報酬為正的日子記 0、但仍算在 N 裡。
              常見錯誤是只拿「下跌的日子」算標準差，那會忽略「多數日子在漲」這件事（手算測試對照兩種）。
    Calmar  = 年化報酬（CAGR）÷ |最大回撤|，用全期間（傳統定義只看最近 36 個月）。
    最長回本時間 = 從創新高到「重新站回該高點」的最長日曆天數；期末仍低於高點的，算到期末並標示未回本。

Alpha／beta（相對 SPY 的「單因子」alpha）：
    月超額報酬回歸：(策略 − rf) = α + β × (基準 − rf) + 誤差，最小平方法；α 年化 = 月 α × 12，附標準誤、t 值、R²。
    用月報酬：EFA、EEM 持有的股票在美股開盤前已在當地收盤，美國掛牌 ETF 每天反映的資訊時間不一致；
    匯率是紐約中午報價，也和收盤時間不同。這些時間差會讓日報酬回歸的 beta 偏低（非同步交易偏誤），月報酬影響很小。
    標準誤用傳統 OLS 公式，假設殘差獨立同分配（沒有做自相關修正）。
    多資產策略（60/40、等權重、動能）的 alpha 包含債券、黃金等資產本身的報酬，不等於選股能力。
    只用完整月份：頭尾不完整的月份丟掉（月底 = 交易日曆上每月最後一個交易日，且之後還有交易日）。

顯著性：
    Sharpe 標準誤（Lo, 2002，報酬獨立同分配）：每期 Sharpe 的 SE = √((1 + SR_p² / 2) ÷ T)，T = 期數。
        換成年化：SE_年 = √((1 + SR_年² / (2q)) ÷ 年數)，q = 每年期數。
        Sharpe 用日報酬估計 → q = 252。（若用年報酬估計則 q = 1，SE = √((1 + SR²/2) ÷ 年數)，較大。）
    兩個策略的 Sharpe 差異（Jobson-Korkie 檢定，Memmel 2003 修正），用月超額報酬、每期 Sharpe：
        z = (SR_1 − SR_2) ÷ √( (2 − 2ρ + ½(SR_1² + SR_2² − 2 SR_1 SR_2 ρ²)) ÷ T )，ρ = 兩者月超額報酬的相關係數。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from src.metrics.performance import TRADING_DAYS_PER_YEAR
from src.metrics.returns import annualize


def excess_returns(values: pd.Series, rf: pd.Series) -> pd.Series:
    """單位淨值 → 每日超額報酬（第一天沒有報酬）。rf 以 values 的日期為索引（rates.period_rf 的輸出）。"""
    r = values.pct_change().iloc[1:]
    rf = rf.reindex(r.index)
    if rf.isna().any():
        raise ValueError("無風險報酬有缺值")
    return r - rf


def sharpe_ratio(excess: pd.Series, periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    excess = pd.Series(excess)
    return float(excess.mean() * periods_per_year / (excess.std(ddof=1) * math.sqrt(periods_per_year)))


def downside_deviation(excess: pd.Series) -> float:
    """下檔偏差：全部天數都算進分母，正的超額報酬記 0。"""
    e = np.minimum(np.asarray(excess, float), 0.0)
    return float(np.sqrt(np.mean(e**2)))


def sortino_ratio(excess: pd.Series, periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    dd = downside_deviation(excess)
    return float(np.mean(excess) * periods_per_year / (dd * math.sqrt(periods_per_year))) if dd > 0 else math.inf


def calmar_ratio(cagr: float, max_dd: float) -> float:
    return cagr / abs(max_dd) if max_dd < 0 else math.inf


@dataclass(frozen=True)
class Recovery:
    days: int  # 日曆天
    peak: pd.Timestamp | None
    recovered: pd.Timestamp | None  # 重新站回高點的日期；None = 期末仍未回本
    trough: pd.Timestamp | None

    @property
    def is_recovered(self) -> bool:
        return self.recovered is not None


def longest_recovery(values: pd.Series) -> Recovery:
    """最長「高點 → 重新站回高點」的日曆天數。同樣長取最早的一段；從沒跌過回傳 0 天。"""
    values = values.dropna()
    best = Recovery(0, None, None, None)
    peak_date, peak_value = values.index[0], values.iloc[0]
    trough_date, trough_value = None, None
    for date, value in values.iloc[1:].items():
        if value >= peak_value:
            if trough_date is not None:  # 結束一段水下期間
                days = (date - peak_date).days
                if days > best.days:
                    best = Recovery(days, peak_date, date, trough_date)
            peak_date, peak_value, trough_date, trough_value = date, value, None, None
        elif trough_value is None or value < trough_value:
            trough_date, trough_value = date, value
    if trough_date is not None:  # 期末仍在水下
        days = (values.index[-1] - peak_date).days
        if days > best.days:
            best = Recovery(days, peak_date, None, trough_date)
    return best


# ---------- 月報酬與回歸 ----------

def complete_month_ends(calendar: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """交易日曆上每月最後一個交易日。

    日曆中間的月份：下一個交易日跨月就是月底。
    日曆最後一天：之後沒有交易日可比，用「下一個營業日（週一～週五）是否跨月」判斷——
    資料只到 12/4 的那個月不完整、不算；回測 end 剛好設在月底（例如 12/31）則算。
    （月底剛好遇到美國假日、營業日判斷不準的情況極少，影響只是多或少一個月。）
    """
    calendar = pd.DatetimeIndex(calendar)
    months = calendar.to_period("M")
    last_is_end = (calendar[-1] + pd.offsets.BDay(1)).to_period("M") != months[-1]
    is_end = np.r_[months[1:] != months[:-1], last_is_end]
    return calendar[is_end]


def monthly_excess(values: pd.Series, rf: pd.Series, calendar: pd.DatetimeIndex) -> pd.Series:
    """完整月份的月超額報酬：月底單位淨值的報酬 − 當月每段期間無風險報酬連乘。"""
    ends = complete_month_ends(calendar)
    ends = ends[(ends >= values.index[0]) & (ends <= values.index[-1])]
    month_values = values.reindex(ends)
    if month_values.isna().any():
        raise ValueError("月底日期沒有單位淨值")
    growth = (1 + rf.reindex(values.index).fillna(0.0)).cumprod()  # rf 累積指數（第一天 NaN 記 0）
    rf_month = growth.reindex(ends).pct_change()
    r_month = month_values.pct_change()
    return (r_month - rf_month).iloc[1:]


@dataclass(frozen=True)
class Regression:
    alpha: float  # 每期（月）
    beta: float
    se_alpha: float
    se_beta: float
    r2: float
    n: int

    @property
    def t_alpha(self) -> float:
        # 完美擬合（例如 SPY 對自己回歸）時標準誤是浮點誤差等級，直接相除會得到沒有意義的 t 值
        if self.se_alpha < 1e-12:
            return 0.0 if abs(self.alpha) < 1e-12 else math.copysign(math.inf, self.alpha)
        return self.alpha / self.se_alpha

    @property
    def alpha_annual(self) -> float:
        return self.alpha * 12

    @property
    def se_alpha_annual(self) -> float:
        return self.se_alpha * 12


def ols(y: pd.Series, x: pd.Series) -> Regression:
    """y = α + β x + 誤差，傳統 OLS 標準誤（殘差變異數用 n − 2）。"""
    df = pd.concat([pd.Series(y, name="y"), pd.Series(x, name="x")], axis=1).dropna()
    n = len(df)
    if n < 3:
        raise ValueError("回歸至少要 3 筆資料")
    X = np.column_stack([np.ones(n), df["x"].to_numpy()])
    yv = df["y"].to_numpy()
    coef, *_ = np.linalg.lstsq(X, yv, rcond=None)
    resid = yv - X @ coef
    ssr = float(resid @ resid)
    sst = float(((yv - yv.mean()) ** 2).sum())
    if ssr < 1e-24 * max(sst, 1e-300):  # 完美擬合：殘差只剩浮點誤差 → 視為 0
        ssr = 0.0
    s2 = ssr / (n - 2)
    cov = s2 * np.linalg.inv(X.T @ X)
    r2 = 1 - ssr / sst if sst > 0 else 1.0
    return Regression(float(coef[0]), float(coef[1]), float(np.sqrt(cov[0, 0])), float(np.sqrt(cov[1, 1])), r2, n)


# ---------- 顯著性 ----------

def sharpe_standard_error(sharpe_annual: float, years: float, periods_per_year: int = TRADING_DAYS_PER_YEAR) -> float:
    """Lo (2002) 獨立同分配下的年化 Sharpe 標準誤。"""
    return math.sqrt((1 + sharpe_annual**2 / (2 * periods_per_year)) / years)


def sharpe_difference_test(excess_1: pd.Series, excess_2: pd.Series) -> float:
    """Jobson-Korkie（Memmel 2003 修正）z 值：SR_1 − SR_2 是否顯著不為 0。輸入同期間的每期超額報酬（月）。"""
    df = pd.concat([pd.Series(excess_1), pd.Series(excess_2)], axis=1).dropna()
    t = len(df)
    a, b = df.iloc[:, 0], df.iloc[:, 1]
    sr1, sr2 = a.mean() / a.std(ddof=1), b.mean() / b.std(ddof=1)
    rho = float(np.corrcoef(a, b)[0, 1])
    var = (2 - 2 * rho + 0.5 * (sr1**2 + sr2**2 - 2 * sr1 * sr2 * rho**2)) / t
    if var <= 0:
        return 0.0 if abs(sr1 - sr2) < 1e-12 else math.inf * np.sign(sr1 - sr2)
    return float((sr1 - sr2) / math.sqrt(var))


# ---------- 組合 ----------

def risk_metrics(
    values: pd.Series,
    rf: pd.Series,
    calendar: pd.DatetimeIndex,
    benchmark: pd.Series | None = None,
    benchmark_rf: pd.Series | None = None,
) -> dict:
    """values：單位淨值（可含「入金前一刻 = 1.0」的基準點）；rf：以 values 日期為索引的每段期間無風險報酬。
    benchmark：同幣別、同期間的基準單位淨值（alpha／beta 與 Sharpe 差異檢定用）。"""
    from src.metrics.performance import annualized_volatility, max_drawdown

    values = values.dropna()
    excess = excess_returns(values, rf)
    start, end = values.index[0], values.index[-1]
    years = (end - start).days / 365.25
    cagr = annualize(values.iloc[-1] / values.iloc[0] - 1, start, end)
    mdd = max_drawdown(values).max_drawdown
    sr = sharpe_ratio(excess)
    se = sharpe_standard_error(sr, years)
    rec = longest_recovery(values)
    out = {
        "cagr": cagr,
        "volatility": annualized_volatility(values),
        "max_drawdown": mdd,
        "recovery_days": rec.days,
        "recovered": rec.is_recovered,
        "recovery_peak": rec.peak,
        "sharpe": sr,
        "sharpe_se": se,
        "sharpe_ci": (sr - 1.96 * se, sr + 1.96 * se),
        "sortino": sortino_ratio(excess),
        "calmar": calmar_ratio(cagr, mdd),
        "years": years,
    }
    if benchmark is not None:
        y = monthly_excess(values, rf, calendar)
        x = monthly_excess(benchmark.dropna(), rf if benchmark_rf is None else benchmark_rf, calendar)
        reg = ols(y, x)
        out.update(
            {
                "alpha": reg.alpha_annual,
                "alpha_se": reg.se_alpha_annual,
                "alpha_t": reg.t_alpha,
                "beta": reg.beta,
                "r2": reg.r2,
                "months": reg.n,
                "sharpe_diff_z": sharpe_difference_test(y, x),
            }
        )
    return out
