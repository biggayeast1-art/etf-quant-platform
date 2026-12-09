"""回測設定：所有會影響結果的參數集中在一個物件，結果會附帶這份設定，方便重現。

frozen=True：建立後不能修改，避免回測跑到一半設定被改掉。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

EXECUTION_MODES = ("next_open", "next_close")

# reconcile 只在測試／對帳用：完全照 Yahoo 還原價公式，在除息日把配息以 (前一日收盤 − 每股配息)
# 的價格換成股數。這個價格實際上買不到，所以不可用在一般回測。
DIVIDEND_MODES = ("reinvest", "cash", "reconcile")

# 2-2 才實作的成本與稅；2-1 先留好參數，傳入非 0 值會報錯，避免「參數寫了卻沒扣」的誤導。
NOT_YET_SUPPORTED = ("commission_rate", "commission_min_usd", "slippage_bps", "fx_spread", "withholding_tax")


@dataclass(frozen=True)
class BacktestConfig:
    start: str | None = None  # 第 0 天（入金日）；None = 資料第一天
    end: str | None = None  # 最後一天；None = min(匯率最後一天, 價格最後一天)
    initial_capital_twd: float = 1_000_000.0

    execution: str = "next_open"  # t 日收盤決定，t+1 日開盤（或收盤）成交
    dividends: str = "reinvest"  # reinvest：次一交易日買回同一檔；cash：留在現金
    fractional: bool = True  # 允許零股（小數股數）；False 時只買整數股，餘額留在現金
    min_trade_usd: float = 100.0  # 低於此金額的買進或部分調整不執行（全部出清除外）
    max_missing_days: int = 5  # 持有中的 ETF 連續缺價超過幾個交易日就報錯

    # 成本與稅（2-2 實作）
    commission_rate: float = 0.0
    commission_min_usd: float = 0.0
    slippage_bps: float = 0.0
    fx_spread: float = 0.0
    withholding_tax: float = 0.0

    def __post_init__(self) -> None:
        if self.execution not in EXECUTION_MODES:
            raise ValueError(f"execution 必須是 {EXECUTION_MODES} 之一，收到 {self.execution!r}")
        if self.dividends not in DIVIDEND_MODES:
            raise ValueError(f"dividends 必須是 {DIVIDEND_MODES} 之一，收到 {self.dividends!r}")
        if self.initial_capital_twd <= 0:
            raise ValueError("initial_capital_twd 必須大於 0")
        if self.min_trade_usd < 0:
            raise ValueError("min_trade_usd 不可為負")
        if self.max_missing_days < 0:
            raise ValueError("max_missing_days 不可為負")
        for name in NOT_YET_SUPPORTED:
            if getattr(self, name) != 0:
                raise NotImplementedError(f"{name} 在 2-2 才支援，目前只能設為 0")

    def to_dict(self) -> dict:
        return asdict(self)
