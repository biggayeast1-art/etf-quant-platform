"""回測結果：每日淨值、持股、交易紀錄、配息紀錄、入金紀錄，以及完整設定（可重現）。

報酬怎麼算（2-3）：
    - 有資金進出，所以統一用 TWR（單位淨值）算總報酬、年化、波動、回撤，期間從第一筆入金日開始；
      XIRR 另外列出（src/metrics/cashflow.py 有完整說明）。
    - 新台幣：入金以「投入的新台幣」計，換匯價差會反映在報酬裡。
      美元：入金以「換到的美元」計，換匯價差是新台幣這一側才有的成本，不影響美元報酬。
    - 帳面 vs 變現後：帳面淨值用收盤價、中間匯率估值；變現後假設期末全部賣出，
      扣賣出手續費（一般下單）、滑價，以及換回新台幣的匯差（fx_spread_sell）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from src.backtest.config import BacktestConfig
from src.metrics.cashflow import twr_metrics, unit_values, xirr

TRADE_COLUMNS = [
    "date", "ticker", "side", "shares", "price", "fill_price", "value",
    "commission", "slippage", "tax", "fx_twd", "reason",
]
DIVIDEND_COLUMNS = [
    "date", "ticker", "shares_held", "per_share", "gross", "tax", "net",
    "tax_rate", "fx_twd", "reinvested_shares",
]
PAYMENT_COLUMNS = ["date", "amount_twd", "transferred"]  # 投資人每月付款（transferred：當天是否匯進帳戶）
DEPOSIT_COLUMNS = ["date", "amount_twd", "fx_twd", "rate_used", "amount_acct", "fx_cost_twd", "deposit_fee_twd"]
CURRENCY_COLUMNS = {"USD": ("nav", "amount_acct"), "TWD": ("nav_twd", "amount_twd")}


@dataclass
class BacktestResult:
    strategy_name: str
    config: BacktestConfig
    daily: pd.DataFrame  # index=date：cash、holdings、nav、fx_twd、nav_twd
    positions: pd.DataFrame  # index=date，每欄一檔的股數（收盤後）
    trades: pd.DataFrame  # TRADE_COLUMNS；reason：target／reinvest／dca
    dividends: pd.DataFrame  # DIVIDEND_COLUMNS
    deposits: pd.DataFrame  # DEPOSIT_COLUMNS
    final_prices: dict[str, float] = field(default_factory=dict)  # 最後一天的收盤估值價（變現用）
    # 投資人每月付款的日期與金額（定期定額才有）。contribution_interval = 1 時每一筆都當天匯入，和 deposits 相同
    payments: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=PAYMENT_COLUMNS))

    # ---------- 基本 ----------
    def _columns(self, currency: str) -> tuple[str, str]:
        if currency not in CURRENCY_COLUMNS:
            raise ValueError(f"currency 必須是 USD 或 TWD，收到 {currency!r}")
        if currency == "USD" and self.config.account_currency == "TWD":
            # 台股帳戶的資產以新台幣計價，「美元報酬」沒有對應的現金流；途徑比較一律用新台幣
            raise ValueError("新台幣帳戶只提供新台幣報酬（currency='TWD'）")
        return CURRENCY_COLUMNS[currency]

    def flows(self, currency: str = "TWD") -> pd.Series:
        """每筆入金（新台幣或換到的美元），index 為入金日。"""
        _, amount = self._columns(currency)
        return self.deposits.set_index("date")[amount]

    def nav(self, currency: str = "TWD") -> pd.Series:
        col, _ = self._columns(currency)
        return self.daily[col]

    @property
    def total_invested_twd(self) -> float:
        return float(self.deposits["amount_twd"].sum())

    # ---------- TWR（單位淨值） ----------
    def pre_flow(self, currency: str = "TWD") -> pd.Series:
        """入金那一刻（入金前）的帳戶價值；新台幣用入金時的中間匯率換算。"""
        pre = self.daily["pre_flow"].dropna()
        return pre if currency == "USD" else pre * self.daily["flow_fx"].reindex(pre.index)

    def unit_values(self, currency: str = "TWD") -> pd.Series:
        return unit_values(self.nav(currency).dropna(), self.flows(currency), self.pre_flow(currency))

    def metrics(self, currency: str = "TWD") -> dict:
        """TWR 總報酬、年化、波動、最大回撤（皆從單位淨值算，期間從第一筆入金日起）。"""
        return twr_metrics(self.nav(currency).dropna(), self.flows(currency), self.pre_flow(currency))

    def total_return(self, currency: str = "USD") -> float:
        """時間加權總報酬（TWR）。單筆投入時就等於「期末 ÷ 投入 − 1」。"""
        return self.metrics(currency)["twr"]

    # ---------- 變現 ----------
    def liquidation_value(self, currency: str = "TWD") -> float:
        """期末全部賣出後實拿：每檔扣滑價、交易稅與賣出手續費（一般下單，和引擎的賣出相同），新台幣再扣換回的匯差。"""
        cfg = self.config
        self._columns(currency)
        acct = float(self.daily["cash"].iloc[-1])
        last = self.positions.iloc[-1] if not self.positions.empty else pd.Series(dtype=float)
        for ticker, shares in last.items():
            if shares <= 0:
                continue
            value = shares * self.final_prices[ticker] * (1 - cfg.slippage_bps / 10_000)
            tax = value * cfg.sell_tax_rate
            acct += value - tax - min(cfg.commission.fee(value), value - tax)
        if currency == "USD":
            return acct
        return acct * float(self.daily["fx_twd"].iloc[-1]) * (1 - cfg.fx_spread_sell)

    # ---------- XIRR ----------
    def xirr(self, currency: str = "TWD", liquidate: bool = False) -> float:
        """金額加權年報酬率。liquidate=False 為帳面（期末淨值）；True 為變現後（扣賣出成本與換回匯差）。"""
        flows = self.flows(currency)
        end_date = self.daily.index[-1]
        end_value = self.liquidation_value(currency) if liquidate else float(self.nav(currency).iloc[-1])
        dates = list(flows.index) + [end_date]
        amounts = list(-flows.to_numpy()) + [end_value]
        return xirr(dates, amounts)

    # ---------- 成本 ----------
    def cost_summary(self) -> dict[str, float]:
        """各項成本合計，以新台幣計（各筆用發生當時的匯率換算）。

        交易稅與入金費用是 3-2 新增的項目，只在有發生時列出（美元帳戶的回測工具不會多出 0 的列）。"""
        t, d = self.trades, self.dividends
        out = {
            "commission_twd": float((t["commission"] * t["fx_twd"]).sum()),
            "slippage_twd": float((t["slippage"] * t["fx_twd"]).sum()),
            "fx_spread_twd": float(self.deposits["fx_cost_twd"].sum()),
            "withholding_tax_twd": float((d["tax"] * d["fx_twd"]).sum()),
        }
        transaction_tax = float((t["tax"] * t["fx_twd"]).sum())
        deposit_fees = float(self.deposits["deposit_fee_twd"].sum())
        if transaction_tax:
            out["transaction_tax_twd"] = transaction_tax
        if deposit_fees:
            out["deposit_fee_twd"] = deposit_fees
        return out

    # ---------- 換手率（2-4） ----------
    def turnover(self) -> dict[str, float]:
        """年化換手率 = min(買進總額, 賣出總額) ÷ 平均淨值 ÷ 年數（美國共同基金的定義，美元計）。

        取買賣較小的一邊：入金帶來的買進不算換手（只買不賣的入金再平衡換手率為 0）。
        平均淨值與年數都從第一筆入金日起算（與 TWR 一致）。
        """
        start = self.deposits["date"].iloc[0]
        nav = self.daily.loc[start:, "nav"]
        t = self.trades
        buys = float(t.loc[t["side"] == "buy", "value"].sum())
        sells = float(t.loc[t["side"] == "sell", "value"].sum())
        years = (nav.index[-1] - start).days / 365.25
        avg_nav = float(nav.mean())
        annual = min(buys, sells) / avg_nav / years if years > 0 and avg_nav > 0 else 0.0
        return {"buys": buys, "sells": sells, "avg_nav": avg_nav, "years": years, "turnover": annual}

    # ---------- 風險調整指標（2-6） ----------
    def risk_metrics(
        self,
        currency: str = "USD",
        benchmark: BacktestResult | None = None,
        rf_twd: float | None = None,
        dtb3: pd.Series | None = None,
        cp: pd.Series | None = None,
    ) -> dict:
        """Sharpe、Sortino、Calmar、最長回本、alpha／beta（相對 benchmark，同幣別），全部用單位淨值。

        無風險利率：美元用 DTB3；新台幣預設用商業本票 31～90 天（延後一個月，含少量信用風險，見 src/data/rates.py），
        指定 rf_twd（年化有效利率，例如 0.0）時改用固定利率。dtb3／cp 可傳入已載入的資料（不傳就讀本地檔）。
        年化報酬沿用 metrics() 的 TWR 年化（從第一筆入金日起算），與其他報告一致。
        """
        from src.data.rates import constant_rf, twd_rf, usd_rf
        from src.metrics.cashflow import _with_base
        from src.metrics.risk import calmar_ratio, risk_metrics

        def rf_for(index: pd.DatetimeIndex) -> pd.Series:
            if currency == "USD":
                return usd_rf(index, dtb3)
            return twd_rf(index, cp) if rf_twd is None else constant_rf(index, rf_twd)

        units = _with_base(self.unit_values(currency))
        bench = _with_base(benchmark.unit_values(currency)) if benchmark is not None else None
        out = risk_metrics(
            units, rf_for(units.index), self.daily.index, bench, rf_for(bench.index) if bench is not None else None
        )
        out["cagr"] = self.metrics(currency)["twr_annualized"]
        out["calmar"] = calmar_ratio(out["cagr"], out["max_drawdown"])
        if currency == "USD":
            out["rf_label"] = "DTB3"
        else:
            out["rf_label"] = "商業本票 31～90 天" if rf_twd is None else f"固定 {rf_twd:.2%}"
        return out
