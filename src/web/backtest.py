"""回測工具頁的計算（不含 Streamlit，方便測試）：輸入 → 設定 → 回測 → 表格與提醒。

設計重點：
- 所有輸入是 frozen dataclass（可 hash）：網頁快取用輸入當鍵，同樣的輸入不重算。
- 策略與基準用「同一份設定」各跑一次：入金日期、金額、匯率完全相同，比較才公平。
- 基準自動決定：單筆投入 → SPY 買進持有；定期定額 → SPY 定期定額。
- 動能參數另外對照 2-7 的參數網格（預先算好的固定版本），提醒「挑參數」的過度配適風險。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import pandas as pd

from src.backtest.config import COST_PRESETS, MAINSTREAM_COSTS, BacktestConfig, CommissionSchedule
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData, MarketView
from src.backtest.momentum import MomentumRotation
from src.backtest.momentum_report import SAFE
from src.backtest.result import BacktestResult
from src.backtest.robustness_report import PREFIXED, combo_name
from src.backtest.strategy import BuyAndHold, DollarCostAveraging
from src.metrics.performance import max_drawdown
from src.metrics.risk import longest_recovery
from src.research.snapshot import Snapshot
from src.web.strategies import StrategySpec, build, momentum_pool, strategy_tickers, validate

BENCHMARK = "SPY"
SHORT_YEARS = 5  # 少於 5 年顯示提醒
SIGNIFICANCE_Z = 2.0
HINDSIGHT_WARNING = "如果是看過去表現才挑這檔 ETF 或這組權重，回測結果會偏高（後見之明偏誤）。"


def shows_hindsight_note(spec: StrategySpec) -> bool:
    """自選標的或權重時提醒後見之明偏誤；選的就是基準 SPY 時不提醒（沒有「挑」的問題）。"""
    return spec.kind in ("single", "weights") and strategy_tickers(spec) != [BENCHMARK]
MULTIPLE_TESTING = ("同一份歷史資料試越多組策略，越容易碰巧找到「顯著」的一組（多重檢定）："
                    "就算 |z| ≥ 2，也要先想想這是第幾個試過的組合。")
RF_LABELS = {"TWD": "央行商業本票 31～90 天利率", "USD": "3 個月期美國國庫券（DTB3）"}
CURRENCY_LABELS = {"TWD": "新台幣", "USD": "美元"}
# 圖表顏色：策略用藍色、基準用灰色，兩條線一眼可分；回撤圖的紅底（最大回撤）也不會和線混在一起
STRATEGY_COLOR = "#3B82F6"
BENCHMARK_COLOR = "#8C8C8C"
COST_LABELS = {"mainstream": "主流（0.1%、定期定額每筆最高 1 美元）", "conservative": "保守（0.25%、最低 10 美元）", "custom": "自訂"}


# ---------- 輸入 ----------

@dataclass(frozen=True)
class CostInputs:
    """成本設定。preset 為 mainstream / conservative 時忽略自訂欄位（股息預扣稅的逐檔覆寫兩者都可用）。"""

    preset: str = "mainstream"
    commission_rate: float = 0.001
    commission_min_usd: float = 0.0
    slippage_bps: float = 5.0
    fx_spread: float = 0.002
    withholding_tax: float = 0.30
    tax_overrides: tuple[tuple[str, float], ...] = ()

    def config_kwargs(self) -> dict:
        if self.preset in ("mainstream", "conservative"):
            out = dict(COST_PRESETS[self.preset])
        elif self.preset == "custom":
            schedule = CommissionSchedule(rate=self.commission_rate, min_fee=self.commission_min_usd)
            out = {**MAINSTREAM_COSTS, "commission": schedule, "dca_commission": schedule,
                   "slippage_bps": self.slippage_bps, "fx_spread_buy": self.fx_spread, "fx_spread_sell": self.fx_spread,
                   "withholding_tax": self.withholding_tax}
        else:
            raise ValueError(f"未知的成本設定：{self.preset}")
        out["withholding_tax_by_ticker"] = dict(self.tax_overrides)
        return out


@dataclass(frozen=True)
class ToolInputs:
    spec: StrategySpec
    mode: str = "lump"  # lump：單筆投入；dca：每月定期定額
    start: str = "2016-01-01"
    end: str | None = None
    amount_twd: float = 1_000_000.0  # 單筆金額或每月金額
    execution: str = "next_open"
    costs: CostInputs = field(default_factory=CostInputs)


def make_config(inputs: ToolInputs, start: pd.Timestamp | None = None) -> BacktestConfig:
    if inputs.amount_twd <= 0:
        raise ValueError("投入金額必須大於 0")
    flows = (dict(initial_capital_twd=inputs.amount_twd, monthly_contribution_twd=0.0) if inputs.mode == "lump"
             else dict(initial_capital_twd=0.0, monthly_contribution_twd=inputs.amount_twd))
    return BacktestConfig(
        start=str((start or pd.Timestamp(inputs.start)).date()), end=inputs.end, execution=inputs.execution,
        **flows, **inputs.costs.config_kwargs(),
    )


def benchmark_strategy(mode: str):
    return DollarCostAveraging(BENCHMARK) if mode == "dca" else BuyAndHold(BENCHMARK)


# ---------- 期間 ----------

def first_valid(market: MarketData, ticker: str) -> pd.Timestamp:
    close = market.frames[ticker.upper()]["close"].dropna()
    if close.empty:
        raise ValueError(f"{ticker} 沒有價格資料")
    return close.index[0]


def month_end_index_on_or_before(market: MarketData, date: pd.Timestamp) -> int | None:
    idx = [i for i in range(len(market.dates) - 1)
           if market.dates[i] <= date and MomentumRotation.is_month_end(MarketView(market, i, 0))]
    return idx[-1] if idx else None


def earliest_start(market: MarketData, spec: StrategySpec) -> pd.Timestamp:
    """最早可選的起始日：所有用到的 ETF（含基準 SPY）都有價格；動能另外要標的池全部滿 13 個月、可入選。"""
    tickers = strategy_tickers(spec) + [BENCHMARK]
    first = max(first_valid(market, t) for t in tickers)
    if spec.kind != "momentum":
        return first
    every = momentum_pool(spec.bond) + ([SAFE] if spec.absolute else [])
    probe = MomentumRotation(every, top_n=1)
    for i in range(len(market.dates) - 1):
        view = MarketView(market, i, 0)
        if market.dates[i] >= first and MomentumRotation.is_month_end(view) and len(probe.select(view).scores) == len(every):
            return market.dates[i]
    raise ValueError("資料不足：沒有任何月底標的池全部可入選")


def resolve_start(market: MarketData, spec: StrategySpec, start: str | pd.Timestamp) -> pd.Timestamp:
    """把使用者的起始日對到交易日。動能改成「當天或之前最後一個月底」：第一天收盤就決定持股，隔天成交，
    不會先空手等到月底（基準也用同一天開始）。"""
    earliest = earliest_start(market, spec)
    start = pd.Timestamp(start)
    if start < earliest:
        raise ValueError(f"這個策略最早只能從 {earliest:%Y-%m-%d} 開始（所有 ETF 都要有資料"
                         f"{'，動能還要先累積 13 個月' if spec.kind == 'momentum' else ''}）")
    if spec.kind == "momentum":
        i = month_end_index_on_or_before(market, start)
        resolved = market.dates[i] if i is not None else earliest
        return max(resolved, earliest)
    after = market.dates[market.dates >= start]
    if after.empty:
        raise ValueError("起始日晚於最後一筆資料")
    return after[0]


def preset_start(market: MarketData, years: int) -> pd.Timestamp:
    """「近 N 年」：最後一個交易日往前 N 年。"""
    return market.dates[-1] - pd.DateOffset(years=years)


# ---------- 回測 ----------

@dataclass
class ToolRun:
    inputs: ToolInputs
    start: pd.Timestamp
    strategy: BacktestResult
    benchmark: BacktestResult

    @property
    def end(self) -> pd.Timestamp:
        return self.strategy.daily.index[-1]

    @property
    def years(self) -> float:
        first = self.strategy.deposits["date"].iloc[0]
        return (self.end - pd.Timestamp(first)).days / 365.25


def run_tool(inputs: ToolInputs, market: MarketData, allowed_tickers: list[str] | None = None) -> ToolRun:
    validate(inputs.spec, inputs.mode, allowed_tickers)
    start = resolve_start(market, inputs.spec, inputs.start)
    if inputs.end is not None and pd.Timestamp(inputs.end) <= start:
        raise ValueError("結束日必須晚於起始日")
    config = make_config(inputs, start)
    strategy = run_backtest(build(inputs.spec, inputs.mode), market, config)
    benchmark = run_backtest(benchmark_strategy(inputs.mode), market, config)
    pd.testing.assert_frame_equal(strategy.deposits, benchmark.deposits)  # 同一份設定 → 現金流必定相同
    return ToolRun(replace(inputs, start=str(start.date())), start, strategy, benchmark)


# ---------- 表格 ----------

def significance(z: float) -> str:
    if z is None or math.isnan(z):
        return "—"
    return "與基準無法區分" if abs(z) < SIGNIFICANCE_Z else "差異達統計門檻（仍須考慮多重檢定）"


def metrics_table(run: ToolRun, currency: str, dtb3: pd.Series | None = None, cp: pd.Series | None = None) -> pd.DataFrame:
    """策略與基準的指標（同幣別、同期間、同一個無風險利率）。"""
    rows = {}
    for label, result in (("策略", run.strategy), ("基準", run.benchmark)):
        bench = run.benchmark if label == "策略" else None
        m = result.risk_metrics(currency, benchmark=bench, dtb3=dtb3, cp=cp)
        lo, hi = m["sharpe_ci"]
        row = {
            "名稱": result.strategy_name,
            "年化報酬（時間加權）": m["cagr"], "年化波動": m["volatility"], "最大回撤": m["max_drawdown"],
            "Sharpe": m["sharpe"], "Sharpe 95% 信賴區間": f"{lo:.2f} ～ {hi:.2f}",
            "Sortino": m["sortino"], "最長回本（天）": m["recovery_days"] if m["recovered"] else f"{m['recovery_days']}（未回本）",
            "Sharpe 差 z（vs 基準）": m.get("sharpe_diff_z", float("nan")),
            "判讀": significance(m.get("sharpe_diff_z", float("nan"))) if label == "策略" else "（基準）",
            "alpha（年化）": m.get("alpha", float("nan")), "alpha t": m.get("alpha_t", float("nan")),
            "beta": m.get("beta", float("nan")), "無風險利率": m["rf_label"],
        }
        if run.inputs.mode == "dca":
            row["XIRR（帳面）"] = result.xirr(currency)
            row["XIRR（全部賣出換回後）"] = result.xirr(currency, liquidate=True)
        rows[label] = row
    return pd.DataFrame(rows).T


def metrics_title(currency: str) -> str:
    """指標表標題：寫明幣別與 Sharpe／Sortino／alpha 用的無風險利率（兩種幣別的利率不同，數字不可直接比較）。"""
    return (f"績效指標（{CURRENCY_LABELS[currency]}計價；Sharpe、Sortino、alpha 的無風險利率："
            f"{RF_LABELS[currency]}）")


def chart_colors(strategy_name: str, benchmark_name: str) -> dict[str, str]:
    return {strategy_name: STRATEGY_COLOR, benchmark_name: BENCHMARK_COLOR}


def twd_decomposition(result: BacktestResult) -> dict[str, float]:
    """新台幣報酬拆解：(1 + 新台幣) = (1 + 美元) × (1 + 匯率影響)。用時間加權的單位淨值，定期定額也適用。

    匯率影響包含入金時的換匯價差（新台幣投入的錢換成美元時少掉的部分）。"""
    usd = result.total_return("USD")
    twd = result.total_return("TWD")
    fx_effect = (1 + twd) / (1 + usd) - 1
    d = result.daily
    first = pd.Timestamp(result.deposits["date"].iloc[0])
    raw_fx = d["fx_twd"].iloc[-1] / d.loc[first, "fx_twd"] - 1
    return {"美元報酬": usd, "匯率影響（含換匯價差）": fx_effect, "新台幣報酬": twd, "期間匯率變動（參考）": raw_fx}


def cost_table(result: BacktestResult) -> pd.DataFrame:
    c = result.cost_summary()
    invested = result.total_invested_twd
    names = {"commission_twd": "手續費", "slippage_twd": "滑價", "fx_spread_twd": "換匯價差", "withholding_tax_twd": "股息預扣稅",
             "transaction_tax_twd": "交易稅", "deposit_fee_twd": "入金費用"}
    total = sum(c.values())
    rows = [{"項目": names[k], "金額（新台幣）": v, "占總成本": v / total if total else 0.0, "占投入金額（累計）": v / invested}
            for k, v in c.items()]
    rows.append({"項目": "合計", "金額（新台幣）": total, "占總成本": 1.0 if total else 0.0, "占投入金額（累計）": total / invested})
    return pd.DataFrame(rows)


@dataclass(frozen=True)
class DrawdownMarks:
    mdd: float
    mdd_peak: pd.Timestamp | None
    mdd_trough: pd.Timestamp | None
    recovery_days: int
    recovery_start: pd.Timestamp | None
    recovery_end: pd.Timestamp | None  # 期末仍未回本時為最後一天
    recovered: bool


def drawdown_marks(units: pd.Series) -> DrawdownMarks:
    """回撤圖要標出的兩段：最大回撤（高點 → 最低點）與最長回本期間（高點 → 重新站回高點）。"""
    dd = max_drawdown(units)
    rec = longest_recovery(units)
    end = rec.recovered if rec.is_recovered else (units.index[-1] if rec.peak is not None else None)
    return DrawdownMarks(dd.max_drawdown, dd.peak_date, dd.trough_date, rec.days, rec.peak, end, rec.is_recovered)


def warnings_for(run: ToolRun) -> list[str]:
    out = []
    if run.years < SHORT_YEARS:
        out.append(f"回測期間只有 {run.years:.1f} 年（少於 {SHORT_YEARS} 年）：可能只涵蓋一段多頭或空頭，指標的誤差很大。")
    if run.inputs.mode == "dca" and run.years < SHORT_YEARS * 2:
        out.append("定期定額越晚投入的錢，參與市場的時間越短；期間短時 XIRR 受最後幾年行情影響特別大。")
    return out


# ---------- 動能參數對照 2-7 網格 ----------

def usd_sharpe_note(currency: str) -> str:
    base = f"這裡的 Sharpe 都是美元 Sharpe：美元報酬，無風險利率為{RF_LABELS['USD']}。"
    if currency == "USD":
        return base + "上方指標表目前也是美元，算法相同；期間或成本不同時數字仍會不同。"
    return (base + f"上方指標表目前是新台幣 Sharpe：新台幣報酬，無風險利率為{RF_LABELS['TWD']}。"
            "報酬的幣別和無風險利率都不同，兩者不可直接比較；要對照請把幣別切到美元。")


@dataclass(frozen=True)
class MomentumCheck:
    tested: bool
    lines: tuple[str, ...]
    warning: str | None = None


def momentum_check(spec: StrategySpec, snapshot: Snapshot, cost_preset: str, start: pd.Timestamp,
                   end: pd.Timestamp, grid_start: pd.Timestamp | None, currency: str = "USD") -> MomentumCheck:
    """把使用者選的動能參數放回 2-7 的 72 組網格看排名，並提醒挑參數的風險。

    網格的 Sharpe 一律是美元 Sharpe（無風險利率 DTB3）；currency 是指標表目前的幣別，用來決定要不要提醒不可直接比較。"""
    if spec.kind != "momentum":
        raise ValueError("只有動能策略需要對照參數網格")
    key = spec.grid_key
    if key is None:
        reason = "開了絕對動能過濾" if spec.absolute else "參數不在網格範圍內"
        extra = "（絕對動能的效果見研究結論「絕對動能只在緩慢的空頭降低回撤」）" if spec.absolute else ""
        return MomentumCheck(False, (f"這組設定{reason}，沒有預先檢驗：穩健性檢查的參數網格沒有包含它，"
                                     f"無法告訴你它在所有參數中排第幾、樣本外是否站得住。{extra}",),
                             "沒有預先檢驗的參數：回測結果請保守看待。")
    preset = cost_preset if cost_preset in ("mainstream", "conservative") else "mainstream"
    df = snapshot.table("robustness_grid.csv", index_col=0)
    g = df[df["成本"] == preset]
    name = combo_name(key)
    row = g.loc[name]
    n = len(g)
    best_is = g["樣本內 Sharpe"].idxmax()
    lines = [
        f"在 2-7 的 {n} 組參數中（{'主流' if preset == 'mainstream' else '保守'}成本、美元 Sharpe），"
        f"這組 {name} 全期排第 {int(row['全期排名'])} 名（Sharpe {row['Sharpe']:.2f}；"
        f"全部 {g['Sharpe'].min():.2f} ～ {g['Sharpe'].max():.2f}）。",
        f"樣本內（2014 年以前）排第 {int(row['樣本內排名'])} 名 → 樣本外（2015 年起）排第 {int(row['樣本外排名'])} 名。"
        f"樣本內最好的 {best_is} 到樣本外排第 {int(g.loc[best_is, '樣本外排名'])} 名。",
        usd_sharpe_note(currency),
    ]
    if cost_preset == "custom":
        lines.append("你用的是自訂成本，這裡用主流成本的網格結果對照。")
    if grid_start is not None:
        grid_end = pd.Timestamp(snapshot.manifest["data"]["prices_end"])
        if abs((start - grid_start).days) > 31 or abs((end - grid_end).days) > 31:
            lines.append(f"注意：網格的期間是 {grid_start:%Y-%m} ～ {grid_end:%Y-%m}，和你選的 "
                         f"{start:%Y-%m} ～ {end:%Y-%m} 不同，排名只能當參考。")
    warning = None
    if key != PREFIXED:
        warning = ("你選的不是事先固定的 12-1／前 3：如果是看過回測結果才挑的參數，結果會被高估（過度配適）。"
                   "2-7 的檢定顯示參數之間的差異無法和運氣區分。")
    return MomentumCheck(True, tuple(lines), warning)
