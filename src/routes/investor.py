"""投資人層：每月付款、每 k 個月才匯一次（3-2 補充情境：海外券商「每月存新台幣、每季／每年匯一次」）。

兩個日期要分清楚：
    投資人付款日  每月第一個交易日（該途徑市場的日曆），每次 NT$1 萬 → 這是投資人的現金流。
    匯款入帳日    每 k 次付款匯一次（先存後匯：第 k、2k…次付款當天把累積的 k 筆匯出），扣一次匯款費。
還沒匯出的新台幣是「待匯現金」：放在台灣的銀行，預設不計利息（保守）；敏感度可設固定年利率
（年複利、按日曆天數折算：每過 n 天乘上 (1 + 年利率)^(n / 365)）。利息留在銀行，不跟著匯出，期末計入財富。

投資人財富 = 券商帳戶新台幣淨值 + 待匯現金。
    XIRR（主要數字）：現金流 = 每月付款的日期與金額；期末價值 = 帳戶變現後 + 待匯現金。閒置、匯款費都反映在裡面。
    投資人層級 TWR：用每日財富、每月付款切段（同 src/metrics/cashflow.py 的切段法）。
        付款那一刻的財富 = 帳戶價值（匯款日用引擎記錄的入金前一刻價值；其他日子帳戶沒有資金進出，用收盤淨值）
                         + 付款前的待匯現金。待匯現金報酬為 0（或固定利率），所以閒置會拖低 TWR。
    帳戶層級 TWR（引擎原本的 result.metrics）：現金流是匯款入帳，只衡量券商帳戶裡的錢，不含閒置的損失，不拿來比較。
k = 1 且利率 0 時沒有待匯現金，投資人層級與帳戶層級完全相同（測試鎖定）。
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from src.backtest.result import BacktestResult
from src.metrics.cashflow import twr_metrics, unit_values, xirr

DAYS_PER_YEAR_INTEREST = 365  # 銀行計息慣例（XIRR、年化報酬沿用 365.25，見 cashflow.py）


@dataclass
class InvestorView:
    wealth: pd.Series  # 每日投資人財富（新台幣）= 帳戶新台幣淨值 + 待匯現金
    pending: pd.Series  # 每日收盤後的待匯現金（含利息）
    flows: pd.Series  # 投資人付款（新台幣），index 為付款日
    pre_flow: pd.Series  # 付款那一刻（付款前）的財富，index 為付款日
    liquidation: float  # 期末變現後的財富 = 帳戶變現後 + 待匯現金
    interest: float = 0.0  # 待匯現金累積的利息合計

    def unit_values(self) -> pd.Series:
        return unit_values(self.wealth, self.flows, self.pre_flow)

    def metrics(self) -> dict:
        return twr_metrics(self.wealth, self.flows, self.pre_flow)

    def xirr(self, liquidate: bool = True) -> float:
        end = self.liquidation if liquidate else float(self.wealth.iloc[-1])
        dates = list(self.flows.index) + [self.wealth.index[-1]]
        return xirr(dates, list(-self.flows.to_numpy()) + [end])


def investor_view(result: BacktestResult, pending_rate: float = 0.0) -> InvestorView:
    """從一次回測（帳戶層）建立投資人層。沒有每月付款（單筆投入）時，投資人層就是帳戶層。"""
    if pending_rate < 0:
        raise ValueError("待匯現金利率不可為負")
    daily = result.daily
    account = daily["nav_twd"]
    deposits = result.deposits
    payments = result.payments
    cfg = result.config

    if payments.empty:  # 單筆投入：投資人付款 = 入帳
        flows = result.flows("TWD")
        pre = result.pre_flow("TWD")
        zero = pd.Series(0.0, index=daily.index)
        return InvestorView(account.copy(), zero, flows, pre, result.liquidation_value("TWD"))

    transfer = deposits.groupby("date")["amount_twd"].sum()  # 匯出的新台幣（含匯款費）；含期初單筆
    initial = float(cfg.initial_capital_twd)
    paid = payments.groupby("date")["amount_twd"].sum()
    flows = paid.copy()
    if initial > 0:
        first = daily.index[0]
        flows.loc[first] = flows.get(first, 0.0) + initial
        flows = flows.sort_index()
    engine_pre = result.pre_flow("TWD")  # 匯款日：帳戶入金前一刻的價值（新台幣）

    pending_after, pre_values, interest_total = [], {}, 0.0
    balance, prev_date = 0.0, None
    for date in daily.index:
        if prev_date is not None and balance > 0 and pending_rate > 0:
            grown = balance * (1 + pending_rate) ** ((date - prev_date).days / DAYS_PER_YEAR_INTEREST)
            interest_total += grown - balance
            balance = grown
        if date in flows.index:
            account_before = float(engine_pre[date]) if date in engine_pre.index else float(account[date])
            pre_values[date] = account_before + balance
        balance += float(flows.get(date, 0.0)) - float(transfer.get(date, 0.0))
        if balance < -1e-6:
            raise AssertionError(f"{date.date()} 匯出的金額超過已存的新台幣：{balance}")
        balance = max(balance, 0.0)
        pending_after.append(balance)
        prev_date = date

    pending = pd.Series(pending_after, index=daily.index)
    return InvestorView(
        wealth=account + pending,
        pending=pending,
        flows=flows,
        pre_flow=pd.Series(pre_values).sort_index(),
        liquidation=result.liquidation_value("TWD") + float(pending.iloc[-1]),
        interest=interest_total,
    )
