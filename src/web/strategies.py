"""回測工具可選的策略：網頁上的選項 → 回測引擎的策略物件。

「策略 × 投入方式 × 成交時點」每一種可選組合都列在 COMBINATIONS，
tests/test_web_combinations.py 逐一跑不變量與未來資料擾動測試；沒列在這裡的組合網頁上選不到。

不開放的組合：動能「不重設權重」＋定期定額。不重設模式在選股沒變時不下單，
每月新入金的現金會一直閒置（合成資料測試中期末現金占淨值近 8 成），結果沒有意義。
"""

from __future__ import annotations

from dataclasses import dataclass

from src.backtest.momentum import MomentumRotation
from src.backtest.momentum_report import POOL, SAFE
from src.backtest.robustness_report import BONDS as GRID_BONDS
from src.backtest.robustness_report import LOOKBACKS, RESETS, SKIPS, TOPS
from src.backtest.strategy import BuyAndHold, DollarCostAveraging, Rebalance

KINDS = ("single", "weights", "momentum")
REBALANCE = {"none": "買進持有（不再平衡）", "M": "每月再平衡", "Q": "每季再平衡", "Y": "每年再平衡", "band": "偏離超過門檻才再平衡"}
MODES = ("lump", "dca")
EXECUTIONS = ("next_open", "next_close")
BONDS = ("IEF", "TLT")
WEIGHT_TOLERANCE = 1e-6


@dataclass(frozen=True)
class StrategySpec:
    """網頁表單的策略選項（frozen：可 hash，當快取鍵）。

    single / weights：weights = ((代號, 權重), ...)，rebalance 見 REBALANCE，band 為偏離門檻（0.01～0.20）
    momentum：lookback／skip／top_n／bond（IEF 或 TLT）／reset／absolute（絕對動能，用 SHY）
    """

    kind: str
    weights: tuple[tuple[str, float], ...] = ()
    rebalance: str = "none"
    band: float = 0.05
    lookback: int = 12
    skip: int = 1
    top_n: int = 3
    bond: str = "IEF"
    reset: bool = True
    absolute: bool = False

    @property
    def variant(self) -> str:
        """COMBINATIONS 用的子類型。"""
        if self.kind == "momentum":
            return "reset" if self.reset else "keep"
        return self.rebalance

    @property
    def grid_key(self) -> tuple | None:
        """對應 2-7 參數網格的組合；不在網格內（例如開了絕對動能）回傳 None。"""
        if self.kind != "momentum" or self.absolute:
            return None
        inside = (self.lookback in LOOKBACKS and self.skip in SKIPS and self.top_n in TOPS
                  and self.bond in GRID_BONDS and self.reset in RESETS)
        return (self.lookback, self.skip, self.top_n, self.bond, self.reset) if inside else None


# 每一種可選組合（策略類型, 子類型, 投入方式）；成交時點兩種都開放
COMBINATIONS: tuple[tuple[str, str, str], ...] = tuple(
    [("single", "none", m) for m in MODES]
    + [("weights", r, m) for r in REBALANCE for m in MODES]
    + [("momentum", "reset", m) for m in MODES]
    + [("momentum", "keep", "lump")]
)


def momentum_pool(bond: str, pool: list[str] | None = None) -> list[str]:
    """動能標的池：2-5 的 9 檔，債券可換成 TLT（同 2-7 網格）。"""
    base = list(pool or POOL)
    return [bond if t == "IEF" else t for t in base]


def validate(spec: StrategySpec, mode: str, tickers: list[str] | None = None) -> None:
    """不合法或沒開放的選項直接報錯（網頁上顯示錯誤訊息，不跑回測）。"""
    if spec.kind not in KINDS:
        raise ValueError(f"未知的策略類型：{spec.kind}")
    if mode not in MODES:
        raise ValueError(f"未知的投入方式：{mode}")
    if spec.kind == "momentum" and not spec.reset and mode == "dca":
        raise ValueError("動能「不重設權重」不能搭配定期定額：選股沒變時不下單，新入金會一直閒置")
    if spec.kind in ("single", "weights"):
        if not spec.weights:
            raise ValueError("請至少選一檔 ETF")
        names = [t for t, _ in spec.weights]
        if len(set(names)) != len(names):
            raise ValueError("ETF 重複")
        if tickers is not None and (unknown := sorted(set(names) - set(tickers))):
            raise ValueError(f"只能選現有 ETF 清單內的代號：{unknown}")
        if any(w <= 0 for _, w in spec.weights):
            raise ValueError("每檔權重必須大於 0")
        if abs(sum(w for _, w in spec.weights) - 1) > WEIGHT_TOLERANCE:
            raise ValueError(f"權重總和必須是 100%（目前 {sum(w for _, w in spec.weights):.2%}）")
        if spec.kind == "single" and (len(spec.weights) != 1 or spec.rebalance != "none"):
            raise ValueError("單一 ETF 只能買進持有")
        if spec.rebalance not in REBALANCE:
            raise ValueError(f"未知的再平衡方式：{spec.rebalance}")
        if spec.rebalance == "band" and not 0.01 <= spec.band <= 0.20:
            raise ValueError("偏離門檻必須介於 1% 與 20%")
    else:
        if spec.bond not in BONDS:
            raise ValueError(f"債券只能選 {BONDS}")
        if not 1 <= spec.top_n <= len(POOL) - 1:
            raise ValueError(f"持有檔數必須介於 1 與 {len(POOL) - 1}")
        if not 0 <= spec.skip < spec.lookback <= 12:
            raise ValueError("必須 0 ≤ 跳過月數 < 回看月數 ≤ 12")
    if (spec.kind, spec.variant, mode) not in COMBINATIONS:  # 最後一道關卡：沒列在清單（沒有測試）的組合一律拒絕
        raise ValueError(f"沒有開放的組合：{spec.kind}／{spec.variant}／{mode}")


def build(spec: StrategySpec, mode: str, pool: list[str] | None = None, safe: str = SAFE):
    """選項 → 策略物件。pool / safe 只給測試用合成資料替換代號。"""
    validate(spec, mode)
    total = sum(w for _, w in spec.weights)
    weights = {t: w / total for t, w in spec.weights}  # 驗證時容許 1e-6 的誤差（例如百分比換算），這裡調成剛好 1
    if spec.kind in ("single", "weights"):
        if spec.rebalance == "none":
            return DollarCostAveraging(weights) if mode == "dca" else BuyAndHold(weights)
        if spec.rebalance == "band":
            return Rebalance(weights, band=spec.band)
        return Rebalance(weights, every=spec.rebalance)
    return MomentumRotation(
        momentum_pool(spec.bond, pool), top_n=spec.top_n, lookback=spec.lookback, skip=spec.skip,
        safe=safe if spec.absolute else None, reset=spec.reset,
    )


def strategy_tickers(spec: StrategySpec) -> list[str]:
    """回測需要載入價格的代號。"""
    if spec.kind == "momentum":
        return momentum_pool(spec.bond) + ([SAFE] if spec.absolute else [])
    return [t for t, _ in spec.weights]
