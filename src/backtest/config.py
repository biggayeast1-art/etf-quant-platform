"""回測設定：所有會影響結果的參數集中在一個物件，結果會附帶這份設定，方便重現。

frozen=True：建立後不能修改，避免回測跑到一半設定被改掉。

成本預設值是「保守假設」（PLAN 設計決定），還沒指定實際券商；
台灣複委託的手續費近年多有折扣，之後選定券商再把數字換掉重跑。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass

EXECUTION_MODES = ("next_open", "next_close")

# reconcile 只在測試／對帳用：完全照 Yahoo 還原價公式，在除息日把配息以 (前一日收盤 − 每股配息)
# 的價格換成股數。這個價格實際上買不到，所以不可用在一般回測，也不可搭配成本或稅。
DIVIDEND_MODES = ("reinvest", "cash", "reconcile")

COST_FIELDS = ("commission_rate", "commission_min_usd", "slippage_bps", "fx_spread", "withholding_tax")


@dataclass(frozen=True)
class BacktestConfig:
    start: str | None = None  # 第 0 天（入金日）；None = 資料第一天
    end: str | None = None  # 最後一天；None = min(匯率最後一天, 價格最後一天)
    initial_capital_twd: float = 1_000_000.0

    execution: str = "next_open"  # t 日收盤決定，t+1 日開盤（或收盤）成交
    dividends: str = "reinvest"  # reinvest：次一交易日買回同一檔；cash：留在現金
    fractional: bool = True  # 允許零股（小數股數）；False 時只買整數股，餘額留在現金
    max_missing_days: int = 5  # 持有中的 ETF 連續缺價超過幾個交易日就報錯

    # ---- 成本（保守假設值）----
    commission_rate: float = 0.0025  # 手續費率 0.25%
    commission_min_usd: float = 10.0  # 每筆最低手續費
    slippage_bps: float = 5.0  # 滑價，每邊 5 bps（0.05%）：買貴一點、賣便宜一點
    fx_spread: float = 0.002  # 新台幣換美元時的換匯價差 0.2%

    # ---- 稅 ----
    # 美國對非居民的股息預扣稅。債券 ETF 的「利息相關配息」依美國稅法可能免扣，
    # 但各券商實務處理不同（有些仍照 30% 扣），所以預設保守全部 30%，需要時逐檔覆寫，例如 {"BND": 0.0}。
    # 傳入 dict 即可；建立時會轉成排序好的 ((代號, 稅率), ...)，讓設定真正不可修改、也能 hash（之後網頁快取需要）。
    withholding_tax: float = 0.30
    withholding_tax_by_ticker: Mapping[str, float] | tuple[tuple[str, float], ...] = ()

    # ---- 最低交易金額 ----
    # None = 由成本推算：門檻 = 最低手續費 ÷ max_commission_ratio（預設 10 ÷ 1% = 1,000 美元），
    # 確保每筆交易的手續費不超過金額的 1%。指定數字就直接用該數字。
    min_trade_usd: float | None = None
    max_commission_ratio: float = 0.01

    def __post_init__(self) -> None:
        if self.execution not in EXECUTION_MODES:
            raise ValueError(f"execution 必須是 {EXECUTION_MODES} 之一，收到 {self.execution!r}")
        if self.dividends not in DIVIDEND_MODES:
            raise ValueError(f"dividends 必須是 {DIVIDEND_MODES} 之一，收到 {self.dividends!r}")
        if self.initial_capital_twd <= 0:
            raise ValueError("initial_capital_twd 必須大於 0")
        if self.min_trade_usd is not None and self.min_trade_usd < 0:
            raise ValueError("min_trade_usd 不可為負")
        if self.max_commission_ratio <= 0:
            raise ValueError("max_commission_ratio 必須大於 0")
        if self.max_missing_days < 0:
            raise ValueError("max_missing_days 不可為負")
        for name in COST_FIELDS:
            if getattr(self, name) < 0:
                raise ValueError(f"{name} 不可為負")
        overrides = dict(self.withholding_tax_by_ticker)
        normalized = tuple(sorted((str(t).upper(), float(r)) for t, r in overrides.items()))
        if len({t for t, _ in normalized}) != len(normalized):
            raise ValueError(f"withholding_tax_by_ticker 有重複代號：{overrides}")
        for name, rate in [("withholding_tax", self.withholding_tax), *normalized]:
            if not 0 <= rate <= 1:
                raise ValueError(f"預扣稅率必須在 0～1 之間：{name} = {rate}")
        # 代號統一大寫（frozen 物件要用 object.__setattr__ 才能在建立時修正）
        object.__setattr__(self, "withholding_tax_by_ticker", normalized)
        if self.dividends == "reconcile" and (self.has_costs or any(r for _, r in normalized)):
            raise ValueError("reconcile 對帳模式只能搭配成本 0、稅 0")

    @property
    def has_costs(self) -> bool:
        return any(getattr(self, name) != 0 for name in COST_FIELDS)

    @property
    def effective_min_trade_usd(self) -> float:
        if self.min_trade_usd is not None:
            return self.min_trade_usd
        return self.commission_min_usd / self.max_commission_ratio

    def tax_rate(self, ticker: str) -> float:
        return dict(self.withholding_tax_by_ticker).get(ticker.upper(), self.withholding_tax)

    def commission(self, value_usd: float) -> float:
        """一筆成交金額的手續費 = max(金額 × 費率, 最低收費)；金額 0 不收。"""
        if value_usd <= 0:
            return 0.0
        return max(value_usd * self.commission_rate, self.commission_min_usd)

    def to_dict(self) -> dict:
        return asdict(self)


# 無成本、無稅、無門檻：對帳與「成本拆解」的基準
ZERO_COSTS = dict(
    commission_rate=0.0,
    commission_min_usd=0.0,
    slippage_bps=0.0,
    fx_spread=0.0,
    withholding_tax=0.0,
    min_trade_usd=0.0,
)
