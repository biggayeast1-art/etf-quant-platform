"""3-2 途徑比較：同一筆新台幣現金流，三條途徑各用自己交易所的日曆回測，最後換成新台幣比較。

設計（docs/PLAN.md 3-2 有完整說明與理由）：
    - 每條途徑是一次獨立的回測：自己的日曆（紐約／台灣／倫敦）、自己的帳戶幣別、自己的成本。
    - 三條途徑一律「t 日收盤決定、t+1 日收盤成交」（next_close）：CSPX 的開盤價在 2015 年後仍有少數錯誤，
      統一用收盤價，比較才公平。
    - 匯率是否當天已知依交易所決定：紐約收盤已知當天（紐約中午）的匯率；倫敦、台灣收盤時還不知道，只能用前一天的。
    - 現金流相同：單筆在共同起始日投入、定期定額在各市場每月第一個交易日投入同樣的新台幣；跑完再檢查一次。
    - 基金層級的稅（00646、CSPX 收到美國股息時被扣的稅）已經反映在價格裡，投資人層級不可再扣一次；
      只有途徑 1（直接持有美國 ETF）在投資人層級預扣股息稅。
    - 敏感度：成本高低、預扣稅 30/15/10%、英國印花稅、IBKR 與複委託、匯款費、起始日與結束日 ±1 個交易日。
    - 途徑 3 定期定額的匯款頻率（transfer_table）：每月存新台幣、每月／每季／每年匯一次，報酬用投資人層級
      （src/routes/investor.py：XIRR 用每月付款、待匯現金算在財富裡）。

重要：00646 和 CSPX 的差距在拆解成「淨值報酬」與「溢折價」之前，不可寫成途徑 2 的年化成本（見 nav_gap.py）。
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from src.backtest.config import BacktestConfig, CommissionSchedule
from src.backtest.engine import run_backtest
from src.backtest.market import MarketData
from src.backtest.result import BacktestResult
from src.backtest.strategy import BuyAndHold, DollarCostAveraging
from src.routes.investor import InvestorView, investor_view

START = "2015-12-14"  # 00646 掛牌首日 = 三條途徑都有可靠資料的第一天（src/routes/data.py）
END = "2026-11-27"  # 固定結束日，資料更新也不會讓結果漂移；選週五，±1 個交易日都還在 11 月（定期定額次數不變）
END_ALT = "2025-12-31"  # 結束日敏感度：每季、每年匯款剛匯完，沒有殘留的待匯現金（各途徑 120 次付款）
TRANSFER_FREQUENCIES = {1: "每月匯款", 3: "每季匯款", 12: "每年匯款"}
TRANSFER_FEES = (0.0, 800.0, 1500.0)
PENDING_RATE_ALT = 0.01  # 待匯現金年利率敏感度：只是示意，不代表特定銀行的利率
LUMP_SUM_TWD = 1_000_000.0
MONTHLY_TWD = 10_000.0
MODES = {"lump": "單筆投入 NT$100 萬", "dca": "定期定額每月 NT$1 萬"}


@dataclass(frozen=True)
class Route:
    key: str  # route1／route2／route3
    label: str
    ticker: str
    fx_same_day: bool  # 該交易所收盤時，當天的匯率是否已公布
    costs: dict = field(default_factory=dict, hash=False, compare=False)  # BacktestConfig 的成本與帳戶欄位
    start_shift: int = 0  # 起始日往後移幾個（自己日曆的）交易日；負數往前
    end_shift: int = 0
    pending_rate: float = 0.0  # 待匯現金年利率（只在每季／每年匯款時有作用；預設 0，保守）


# ---------- 預設參數（3-2 確認，來源見 docs/ROUTES_VERIFICATION.md） ----------
ROUTE1_COSTS = dict(  # 複委託美股 ETF（VOO）
    commission=CommissionSchedule(rate=0.001),  # 優惠 0.1%、無最低（優惠到 2026-12-31，保守情境見下）
    dca_commission=CommissionSchedule(rate=0.001, max_fee=1.0),  # 定期定額 0.1%、最高 1 美元
    slippage_bps=5.0,
    fx_spread_buy=0.002,
    fx_spread_sell=0.002,
    withholding_tax=0.30,  # 美國對非居民股息預扣 30%（IRS Pub. 515）
)
ROUTE2_COSTS = dict(  # 台股帳戶買台灣掛牌 ETF（00646），金額單位新台幣
    account_currency="TWD",
    commission=CommissionSchedule(rate=0.001425 * 0.6, min_fee=20.0),  # 0.1425% 打 6 折、最低 20 元
    dca_commission=CommissionSchedule(rate=0.001, min_fee=1.0),  # 定期定額 0.1%、最低 1 元（待確認）
    slippage_bps=10.0,
    fx_spread_buy=0.0,
    fx_spread_sell=0.0,
    sell_tax_rate=0.001,  # 證交稅：ETF 0.1%，賣出時課
    withholding_tax=0.0,  # 基金層級的稅已在淨值裡；00646 也不配息
)
ROUTE3_IBKR = dict(  # 海外券商（IBKR）買倫敦掛牌 UCITS ETF（CSPX）
    commission=CommissionSchedule(rate=0.0005, min_fee=1.7),  # 0.05%、最低約 1.7 美元
    dca_commission=CommissionSchedule(rate=0.0005, min_fee=1.7),
    slippage_bps=5.0,
    fx_spread_buy=0.002,
    fx_spread_sell=0.002,
    deposit_fee_twd=800.0,  # 每次國際匯款費
    withholding_tax=0.0,  # 愛爾蘭基金層級 15% 已在淨值裡；累積型不配息
)
ROUTE3_BROKER = dict(  # 複委託買倫敦掛牌（券商收費高、但不用匯款）
    ROUTE3_IBKR,
    commission=CommissionSchedule(rate=0.006, min_fee=20.0),
    dca_commission=CommissionSchedule(rate=0.006, min_fee=20.0),
    deposit_fee_twd=0.0,
)


def default_routes() -> list[Route]:
    return [
        Route("route1", "途徑 1：複委託 VOO", "VOO", True, ROUTE1_COSTS),
        Route("route2", "途徑 2：台股 00646", "00646.TW", False, ROUTE2_COSTS),
        Route("route3", "途徑 3：IBKR CSPX", "CSPX.L", False, ROUTE3_IBKR),
    ]


# ---------- 敏感度情境：名稱 → 對各途徑的修改 ----------
def _set(routes: list[Route], key: str, **changes) -> list[Route]:
    out = []
    for r in routes:
        if r.key != key:
            out.append(r)
            continue
        costs = dict(r.costs, **changes.pop("costs", {}))
        out.append(replace(r, costs=costs, **changes))
    return out


def scenarios() -> dict[str, list[Route]]:
    """每個情境只改一件事，其他維持預設，才看得出是哪個假設造成差異。"""
    base = default_routes()
    conservative = CommissionSchedule(rate=0.0025, min_fee=10.0)
    s = {"預設": base}
    s["途徑 1 預扣稅 15%"] = _set(base, "route1", costs={"withholding_tax": 0.15})
    s["途徑 1 預扣稅 10%"] = _set(base, "route1", costs={"withholding_tax": 0.10})
    s["途徑 1 用 SPY"] = _set(base, "route1", ticker="SPY", label="途徑 1：複委託 SPY")
    s["途徑 1 手續費保守（0.25%、最低 10 美元）"] = _set(
        base, "route1", costs={"commission": conservative, "dca_commission": conservative})
    s["途徑 2 滑價 5 bps"] = _set(base, "route2", costs={"slippage_bps": 5.0})
    s["途徑 2 滑價 20 bps"] = _set(base, "route2", costs={"slippage_bps": 20.0})
    s["途徑 3 用複委託（0.6%、最低 20 美元）"] = _set(
        base, "route3", label="途徑 3：複委託 CSPX", costs={k: v for k, v in ROUTE3_BROKER.items()})
    s["途徑 3 匯款費 0"] = _set(base, "route3", costs={"deposit_fee_twd": 0.0})
    s["途徑 3 匯款費 NT$1,500"] = _set(base, "route3", costs={"deposit_fee_twd": 1500.0})
    s["途徑 3 印花稅 0.5%"] = _set(base, "route3", costs={"buy_tax_rate": 0.005})
    # 台灣收盤（台北 13:30 = 紐約 00:30）在同一個日期的美國、倫敦收盤之前：「同一天」不是同一個時點。
    # 把途徑 2 相對其他途徑早／晚一個交易日，看結論是否只是日期對齊造成的。
    # 起始日已是 00646 掛牌首日，無法再提早，所以「早一天」改成其他途徑晚一天。
    s["起始日：途徑 2 晚 1 天"] = _set(base, "route2", start_shift=1)
    s["起始日：途徑 2 早 1 天（其他途徑晚 1 天）"] = _set(
        _set(base, "route1", start_shift=1), "route3", start_shift=1)
    s["結束日：途徑 2 晚 1 天"] = _set(base, "route2", end_shift=1)
    s["結束日：途徑 2 早 1 天"] = _set(base, "route2", end_shift=-1)
    return s


# ---------- 執行 ----------
def shifted(dates: pd.DatetimeIndex, date: str, shift: int, side: str) -> pd.Timestamp:
    """日曆上最接近 date 的交易日（起始日往後找、結束日往前找），再移動 shift 個交易日。"""
    target = pd.Timestamp(date)
    pos = dates.searchsorted(target, side="left") if side == "start" else dates.searchsorted(target, side="right") - 1
    pos += shift
    if not 0 <= pos < len(dates):
        raise ValueError(f"{date} 移動 {shift} 個交易日後超出資料範圍")
    return dates[pos]


def route_config(route: Route, mode: str, start: str, end: str, dates: pd.DatetimeIndex,
                 amount: float | None = None) -> BacktestConfig:
    """amount：單筆或每月金額（新台幣）；None = 預設的 NT$100 萬／每月 NT$1 萬（3-3 依金額比較時才指定）。"""
    if mode not in MODES:
        raise ValueError(f"mode 必須是 {list(MODES)} 之一")
    if amount is not None and amount <= 0:
        raise ValueError("amount 必須大於 0")
    flows = (dict(initial_capital_twd=amount or LUMP_SUM_TWD, monthly_contribution_twd=0.0) if mode == "lump"
             else dict(initial_capital_twd=0.0, monthly_contribution_twd=amount or MONTHLY_TWD))
    return BacktestConfig(
        start=str(shifted(dates, start, route.start_shift, "start").date()),
        end=str(shifted(dates, end, route.end_shift, "end").date()),
        execution="next_close",
        **flows,
        **route.costs,
    )


def run_route(route: Route, mode: str, prices: dict[str, pd.DataFrame], fx: pd.Series,
              start: str = START, end: str = END, amount: float | None = None) -> BacktestResult:
    """一條途徑的回測：只放這一檔，日曆用它自己的交易日。"""
    df = prices[route.ticker]
    market = MarketData({route.ticker: df}, fx, calendar_ticker=route.ticker, fx_same_day=route.fx_same_day)
    cfg = route_config(route, mode, start, end, market.dates, amount)
    strategy = BuyAndHold(route.ticker) if mode == "lump" else DollarCostAveraging(route.ticker)
    return run_backtest(strategy, market, cfg)


def check_same_cash_flows(views: dict[str, InvestorView]) -> None:
    """各途徑「投資人付出」的新台幣：次數與總額必須相同（日期可以差幾天，因為各市場的月初不同）。
    比的是付款、不是匯款入帳：每季、每年匯款的入帳次數本來就比較少。"""
    counts = {k: len(v.flows) for k, v in views.items()}
    totals = {k: float(v.flows.sum()) for k, v in views.items()}
    if len(set(counts.values())) != 1 or len(set(totals.values())) != 1:
        raise AssertionError(f"各途徑的現金流不同：次數 {counts}，總額 {totals}")


def month_end_units(view: InvestorView) -> pd.Series:
    """投資人層級新台幣單位淨值（TWR）的月底值：三個市場的交易日不同，風險指標一律用月資料比較。"""
    units = view.unit_values()
    return units.groupby(units.index.to_period("M")).last()


def summarize(route: Route, result: BacktestResult, view: InvestorView | None = None) -> dict:
    """報酬、風險一律用投資人層級（每月匯款、單筆投入時與帳戶層級完全相同）。"""
    view = view or investor_view(result, route.pending_rate)
    m = view.metrics()
    monthly = month_end_units(view)
    rets = monthly.pct_change().dropna()
    dd = monthly / monthly.cummax() - 1
    invested = float(view.flows.sum())
    costs = result.cost_summary()
    book = float(result.nav("TWD").iloc[-1])
    liquidated = result.liquidation_value("TWD")
    # 期末全部賣出的成本（滑價、交易稅、手續費、換回新台幣的匯差）：XIRR（變現後）有扣，成本合計也要算進去
    costs["exit_twd"] = book - liquidated
    return {
        "途徑": route.label,
        "代號": route.ticker,
        "起始日": result.daily.index[0].date(),
        "結束日": result.daily.index[-1].date(),
        "付款次數": len(view.flows),
        "匯款次數": len(result.deposits),
        "投入（新台幣）": invested,
        "期末帳面（新台幣）": book + float(view.pending.iloc[-1]),
        "期末變現（新台幣）": view.liquidation,
        "期末待匯現金（新台幣）": float(view.pending.iloc[-1]),
        "待匯現金利息（新台幣）": view.interest,
        "年化報酬（TWR）": m["twr_annualized"],
        "XIRR（變現後）": view.xirr(),
        "年化波動（月）": float(rets.std() * np.sqrt(12)),
        "最大回撤（月底）": float(dd.min()),
        "成本合計（新台幣）": float(sum(costs.values())),
        **{f"成本：{k}": v for k, v in costs.items()},
    }


def compare_routes(routes: list[Route], mode: str, prices: dict[str, pd.DataFrame], fx: pd.Series,
                   start: str = START, end: str = END) -> tuple[pd.DataFrame, dict[str, BacktestResult]]:
    results = {r.key: run_route(r, mode, prices, fx, start, end) for r in routes}
    views = {r.key: investor_view(results[r.key], r.pending_rate) for r in routes}
    check_same_cash_flows(views)
    rows = [summarize(r, results[r.key], views[r.key]) for r in routes]
    table = pd.DataFrame(rows).set_index(pd.Index([r.key for r in routes]))
    return table, results


def scenario_table(prices: dict[str, pd.DataFrame], fx: pd.Series, mode: str,
                   start: str = START, end: str = END) -> pd.DataFrame:
    """每個情境一列：各途徑的年化報酬（TWR，新台幣）與 XIRR（變現後），以及途徑之間的差距（個百分點）。"""
    rows = []
    for name, routes in scenarios().items():
        table, _ = compare_routes(routes, mode, prices, fx, start, end)
        row = {"情境": name}
        for key in ("route1", "route2", "route3"):
            row[f"{key} 年化"] = table.loc[key, "年化報酬（TWR）"]
            row[f"{key} XIRR"] = table.loc[key, "XIRR（變現後）"]
        row["途徑 3 − 途徑 1（pp）"] = (row["route3 XIRR"] - row["route1 XIRR"]) * 100
        row["途徑 3 − 途徑 2（pp）"] = (row["route3 XIRR"] - row["route2 XIRR"]) * 100
        rows.append(row)
    return pd.DataFrame(rows).set_index("情境")


# ---------- 途徑 3 定期定額：每月存新台幣、每月／每季／每年匯一次 ----------
def transfer_routes() -> list[Route]:
    """途徑 1、2 的定期定額（預設），加上途徑 3 的匯款頻率 × 匯款費，以及待匯現金年利率 1% 的示意情境。"""
    base = {r.key: r for r in default_routes()}
    routes = [base["route1"], base["route2"]]
    for k, freq in TRANSFER_FREQUENCIES.items():
        for fee in TRANSFER_FEES:
            routes.append(replace(
                base["route3"], key=f"route3_k{k}_fee{fee:.0f}", label=f"途徑 3：{freq}、匯款費 NT${fee:,.0f}",
                costs={**base["route3"].costs, "contribution_interval": k, "deposit_fee_twd": fee},
            ))
    for k in (3, 12):
        routes.append(replace(
            base["route3"], key=f"route3_k{k}_fee800_rate1", pending_rate=PENDING_RATE_ALT,
            label=f"途徑 3：{TRANSFER_FREQUENCIES[k]}、匯款費 NT$800、待匯現金年利率 1%（示意）",
            costs={**base["route3"].costs, "contribution_interval": k, "deposit_fee_twd": 800.0},
        ))
    return routes


def transfer_table(prices: dict[str, pd.DataFrame], fx: pd.Series, start: str = START, end: str = END) -> pd.DataFrame:
    """定期定額每月 NT$1 萬：途徑 1、2 與途徑 3 各種匯款頻率並列。所有途徑的付款次數與總額相同（已檢查）。"""
    table, _ = compare_routes(transfer_routes(), "dca", prices, fx, start, end)
    cols = ["途徑", "付款次數", "匯款次數", "投入（新台幣）", "期末變現（新台幣）", "期末待匯現金（新台幣）",
            "待匯現金利息（新台幣）", "XIRR（變現後）", "年化報酬（TWR）", "成本：deposit_fee_twd"]
    out = table.reindex(columns=cols).rename(columns={"成本：deposit_fee_twd": "匯款費合計（新台幣）"})
    out["匯款費合計（新台幣）"] = out["匯款費合計（新台幣）"].fillna(0.0)
    return out
