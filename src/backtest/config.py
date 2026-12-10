"""回測設定：所有會影響結果的參數集中在一個物件，結果會附帶這份設定，方便重現。

frozen=True：建立後不能修改，避免回測跑到一半設定被改掉。

成本有三組情境，一行切換（見檔案最下方）：
    MAINSTREAM_COSTS     預設，2026 年台灣複委託主流優惠（一般 0.1% 無最低；定期定額 0.1% 最高 1 美元）
    CONSERVATIVE_COSTS   保守情境（0.25%、最低 10 美元），原 2-2 的預設
    ZERO_COSTS           無成本，對帳與成本拆解的基準
例如：BacktestConfig(**CONSERVATIVE_COSTS, start="2016-12-01")
台灣券商的優惠很多是限時活動，換成自己券商的費率見 README。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field

EXECUTION_MODES = ("next_open", "next_close")
ACCOUNT_CURRENCIES = ("USD", "TWD")  # 帳戶幣別：複委託／海外券商 = USD；台股帳戶（台灣掛牌 ETF）= TWD

# reconcile 只在測試／對帳用：完全照 Yahoo 還原價公式，在除息日把配息以 (前一日收盤 − 每股配息)
# 的價格換成股數。這個價格實際上買不到，所以不可用在一般回測，也不可搭配成本或稅。
DIVIDEND_MODES = ("reinvest", "cash", "reconcile")


@dataclass(frozen=True)
class CommissionSchedule:
    """一組手續費設定，可表達大部分券商的收費方式。金額單位是帳戶幣別（美元帳戶 = 美元，台股帳戶 = 新台幣）。

    一筆手續費 = min(max(金額 × 費率, 最低收費), 最高收費) + 每筆固定金額
    例：0.1% 無最低             CommissionSchedule(rate=0.001)
        0.1%、最高 1 美元        CommissionSchedule(rate=0.001, max_fee=1.0)
        0.25%、最低 10 美元      CommissionSchedule(rate=0.0025, min_fee=10.0)
        每筆固定 1.99 美元       CommissionSchedule(rate=0.0, fixed_fee=1.99)
    """

    rate: float = 0.0
    min_fee: float = 0.0
    max_fee: float | None = None  # None = 不設上限
    fixed_fee: float = 0.0

    def __post_init__(self) -> None:
        if self.rate < 0 or self.min_fee < 0 or self.fixed_fee < 0:
            raise ValueError(f"手續費參數不可為負：{self}")
        if self.max_fee is not None and self.max_fee < self.min_fee:
            raise ValueError(f"最高收費不可低於最低收費：{self}")

    def fee(self, value: float) -> float:
        """一筆成交金額的手續費；金額 0 不收。"""
        if value <= 0:
            return 0.0
        fee = max(value * self.rate, self.min_fee)
        if self.max_fee is not None:
            fee = min(fee, self.max_fee)
        return fee + self.fixed_fee

    @property
    def is_zero(self) -> bool:
        return self.rate == 0 and self.min_fee == 0 and self.fixed_fee == 0

    @property
    def per_trade_floor(self) -> float:
        """每筆至少要付多少（最低收費＋固定金額）：用來推算最低交易門檻。"""
        floor = self.min_fee if self.max_fee is None else min(self.min_fee, self.max_fee)
        return floor + self.fixed_fee


MAINSTREAM_REGULAR = CommissionSchedule(rate=0.001)
MAINSTREAM_DCA = CommissionSchedule(rate=0.001, max_fee=1.0)
CONSERVATIVE_SCHEDULE = CommissionSchedule(rate=0.0025, min_fee=10.0)
NO_COMMISSION = CommissionSchedule()


@dataclass(frozen=True)
class BacktestConfig:
    start: str | None = None  # 第 0 天；None = 資料第一天
    end: str | None = None  # 最後一天；None = min(匯率最後一天, 價格最後一天)

    # ---- 現金流（屬於帳戶，不屬於策略：策略與基準共用同一份設定，現金流在結構上保證相同）----
    initial_capital_twd: float = 1_000_000.0  # 第 0 天入金
    monthly_contribution_twd: float = 0.0  # 每月第一個交易日入金；定期定額模式見 DCA_DEFAULTS
    # 每幾次「每月付款」才匯進帳戶一次（3-2：海外券商每季 = 3、每年 = 12）。投資人仍每月付款，
    # 還沒匯出的新台幣留在帳戶外（src/routes/investor.py 處理）；匯款金額 = k × 每月金額，每次扣一次 deposit_fee_twd。
    contribution_interval: int = 1

    execution: str = "next_open"  # t 日收盤決定，t+1 日開盤（或收盤）成交
    # 帳戶幣別（3-2）：USD = 入金時新台幣換美元；TWD = 台股帳戶，入金不換匯（換匯價差必須是 0）
    account_currency: str = "USD"
    dividends: str = "reinvest"  # reinvest：次一交易日買回同一檔；cash：留在現金
    fractional: bool = True  # 允許零股（小數股數）；False 時只買整數股，餘額留在現金
    max_missing_days: int = 5  # 持有中的 ETF 連續缺價超過幾個交易日就報錯

    # ---- 成本（預設：2026 主流）----
    commission: CommissionSchedule = field(default=MAINSTREAM_REGULAR)  # 一般下單、配息再投入、調整持股
    dca_commission: CommissionSchedule = field(default=MAINSTREAM_DCA)  # 定期定額買進
    slippage_bps: float = 5.0  # 滑價，每邊 5 bps（0.05%）：買貴一點、賣便宜一點
    fx_spread_buy: float = 0.002  # 新台幣換美元（入金）的換匯價差
    fx_spread_sell: float = 0.002  # 美元換回新台幣的換匯價差（只用在「變現後」報酬）
    sell_tax_rate: float = 0.0  # 賣出時的交易稅（台股證交稅 0.1% = 0.001），每筆賣出與期末變現都扣
    buy_tax_rate: float = 0.0  # 買進時的交易稅（英國印花稅 SDRT 0.5%；倫敦掛牌 ETF 依 HMRC 免徵，預設 0，只做敏感度）
    deposit_fee_twd: float = 0.0  # 每次入金的固定費用（新台幣，例如海外券商的國際匯款費），在換匯前扣

    # ---- 稅 ----
    # 美國對非居民的股息預扣稅。債券 ETF 的「利息相關配息」依美國稅法可能免扣，
    # 但各券商實務處理不同（有些仍照 30% 扣），所以預設保守全部 30%，需要時逐檔覆寫，例如 {"BND": 0.0}。
    # 傳入 dict 即可；建立時會轉成排序好的 ((代號, 稅率), ...)，讓設定真正不可修改、也能 hash（之後網頁快取需要）。
    withholding_tax: float = 0.30
    withholding_tax_by_ticker: Mapping[str, float] | tuple[tuple[str, float], ...] = ()

    # ---- 最低交易金額 ----
    # None = 由成本推算，每組手續費各自算：門檻 = (最低收費 + 每筆固定) ÷ max_commission_ratio，
    # 確保每筆交易的手續費不超過金額的 1%（無最低收費時門檻為 0）。指定數字就兩組都用該數字。
    min_trade: float | None = None
    max_commission_ratio: float = 0.01

    def __post_init__(self) -> None:
        if self.execution not in EXECUTION_MODES:
            raise ValueError(f"execution 必須是 {EXECUTION_MODES} 之一，收到 {self.execution!r}")
        if self.account_currency not in ACCOUNT_CURRENCIES:
            raise ValueError(f"account_currency 必須是 {ACCOUNT_CURRENCIES} 之一，收到 {self.account_currency!r}")
        if self.account_currency == "TWD" and (self.fx_spread_buy or self.fx_spread_sell):
            raise ValueError("新台幣帳戶不換匯：fx_spread_buy、fx_spread_sell 必須是 0")
        if not 0 <= self.sell_tax_rate < 1 or not 0 <= self.buy_tax_rate < 1:
            raise ValueError("sell_tax_rate、buy_tax_rate 必須在 0～1 之間")
        if self.deposit_fee_twd < 0:
            raise ValueError("deposit_fee_twd 不可為負")
        if not isinstance(self.contribution_interval, int) or self.contribution_interval < 1:
            raise ValueError("contribution_interval 必須是 >= 1 的整數")
        if self.dividends not in DIVIDEND_MODES:
            raise ValueError(f"dividends 必須是 {DIVIDEND_MODES} 之一，收到 {self.dividends!r}")
        if self.initial_capital_twd < 0 or self.monthly_contribution_twd < 0:
            raise ValueError("入金金額不可為負")
        if self.initial_capital_twd == 0 and self.monthly_contribution_twd == 0:
            raise ValueError("initial_capital_twd 與 monthly_contribution_twd 至少要有一個大於 0")
        if self.min_trade is not None and self.min_trade < 0:
            raise ValueError("min_trade 不可為負")
        if self.max_commission_ratio <= 0:
            raise ValueError("max_commission_ratio 必須大於 0")
        if self.max_missing_days < 0:
            raise ValueError("max_missing_days 不可為負")
        for name in ("slippage_bps", "fx_spread_buy", "fx_spread_sell"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} 不可為負")
        for name in ("commission", "dca_commission"):
            if not isinstance(getattr(self, name), CommissionSchedule):
                raise TypeError(f"{name} 必須是 CommissionSchedule")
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
        return (
            not self.commission.is_zero
            or not self.dca_commission.is_zero
            or any(getattr(self, n) != 0 for n in ("slippage_bps", "fx_spread_buy", "fx_spread_sell", "withholding_tax",
                                                   "sell_tax_rate", "buy_tax_rate", "deposit_fee_twd"))
        )

    def min_trade_for(self, schedule: CommissionSchedule) -> float:
        """某組手續費對應的最低交易金額。"""
        if self.min_trade is not None:
            return self.min_trade
        return schedule.per_trade_floor / self.max_commission_ratio

    def tax_rate(self, ticker: str) -> float:
        return dict(self.withholding_tax_by_ticker).get(ticker.upper(), self.withholding_tax)

    def to_dict(self) -> dict:
        return asdict(self)


# ---- 成本情境組：BacktestConfig(**CONSERVATIVE_COSTS, ...) 一行切換 ----
MAINSTREAM_COSTS = dict(
    commission=MAINSTREAM_REGULAR,
    dca_commission=MAINSTREAM_DCA,
    slippage_bps=5.0,
    fx_spread_buy=0.002,
    fx_spread_sell=0.002,
    withholding_tax=0.30,
    min_trade=None,
)
CONSERVATIVE_COSTS = {**MAINSTREAM_COSTS, "commission": CONSERVATIVE_SCHEDULE, "dca_commission": CONSERVATIVE_SCHEDULE}
ZERO_COSTS = dict(
    commission=NO_COMMISSION,
    dca_commission=NO_COMMISSION,
    slippage_bps=0.0,
    fx_spread_buy=0.0,
    fx_spread_sell=0.0,
    withholding_tax=0.0,
    min_trade=0.0,
)
COST_PRESETS = {"mainstream": MAINSTREAM_COSTS, "conservative": CONSERVATIVE_COSTS, "zero": ZERO_COSTS}

# 定期定額模式：期初 0、每月第一個交易日投入 NT$10,000
DCA_DEFAULTS = dict(initial_capital_twd=0.0, monthly_contribution_twd=10_000.0)
