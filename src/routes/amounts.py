"""3-3 功能一：依投入金額選途徑（途徑 1 複委託 VOO、途徑 2 台股 00646、途徑 3 IBKR CSPX）。

問題：途徑 3 每年省下一部分股息稅（按資產比例），但每次匯款要付固定的匯款費、IBKR 有最低手續費，
還有「存著還沒匯」的閒置成本。金額小時固定成本吃掉優勢，金額大時優勢勝出 → 找出損益兩平的金額。

兩種方法互相驗證：
    模擬    3-2 的每日引擎、實際價格與成本，金額格點 × 匯款頻率；途徑 3 取每個金額下最好的匯款頻率。
            兩平點用相鄰格點內插，內插變數是 1 ÷ 金額（差距 ≈ 優勢 − 固定成本 ÷ 金額，對 1 ÷ 金額是直線）。
    公式    途徑 3 相對途徑 1 的 XIRR 差距（定期定額，投資 T 年、每月 M、每 k 個月匯一次、預期報酬 R，g = ln(1 + R)）：
                差距 ≈ (1 + R) × [優勢 − 每年的額外成本 × 權重(M, T, g)]
                優勢 = 殖利率 × (途徑 1 股息稅率 − 15%) − (CSPX 費用率 − VOO 費用率)（連續複利、資產的比例）
                每年的額外成本 = (12 ÷ k) × 每次匯款的額外成本 + g × M × (k − 1) ÷ 2（平均有 (k − 1) ÷ 2 個月的錢在等匯款）
                權重 = [(e^{gT} − 1) ÷ g] ÷ (12M × [T e^{gT} ÷ g − (e^{gT} − 1) ÷ g²])
            推導（連續時間）：每年投入 12M、資產以 g 成長。每年固定成本 C 讓期末財富少 C × (e^{gT} − 1) ÷ g；
            期末財富對報酬率的敏感度 = 12M × ∫ u e^{gu} du（0 到 T）= 分母；兩者相除就是報酬率少了多少。
            優勢按資產比例，代進同樣的推導剛好 1 比 1 變成報酬率差距。g → 0 時權重 = 2 ÷ (12M × T)
            （資金年數 = 12M × T² ÷ 2）。最後乘 (1 + R)：連續複利的差距換成 XIRR（年複利）的差距。
            最佳匯款間隔（對 k 微分 = 0，權重與 k 無關）：k* = √(24 × 每次額外成本 ÷ (M × g))（Baumol–Tobin 現金管理模型）。
            單筆：差距 ≈ (1 + R) × [優勢 + ln(1 − 一次性的額外成本 ÷ 金額) ÷ T]。

注意（頁面要說明）：
    - 「最佳頻率」是用同一段資料選的（樣本內），但頻率之間的差距主要是匯款費與閒置的機械取捨。
    - 公式假設報酬固定、成本平均發生；實際的報酬路徑、匯率時點（途徑 3 用前一天的匯率換匯）會讓模擬有偏差。
      差距曲線在兩平點附近很平，差距的小誤差會變成兩平金額的大誤差，所以交叉驗證主要比「每個金額的差距」。
    - 實現的優勢（CSPX − VOO）對日期很敏感（倫敦與紐約收盤差半天，nav_gap.py 的 ①），所以另外用
      「實現的優勢」代入公式，把「固定成本與閒置的部分」和「優勢本身」分開驗證。
    - 途徑 1 持有超過 6 萬美元有美國遺產稅風險（docs/ROUTES_VERIFICATION.md 第 3 節），不放進報酬，只標示。
"""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pandas as pd

from src.routes.compare import (
    END, MODES, ROUTE1_COSTS, ROUTE3_IBKR, START, TRANSFER_FEES, check_same_cash_flows, default_routes, run_route,
)
from src.routes.investor import investor_view
from src.routes.proxy import CSPX_TER, IRELAND_WITHHOLDING, VOO_TER

MONTHLY_AMOUNTS = (10_000.0, 20_000.0, 30_000.0, 50_000.0, 100_000.0, 200_000.0)
LUMP_AMOUNTS = (300_000.0, 1_000_000.0, 3_000_000.0, 10_000_000.0)
INTERVALS = (1, 2, 3, 6, 12)  # 途徑 3 每幾個月匯一次
ROUTE1_TAXES = (0.30, 0.15)
DIVIDEND_YIELDS = (0.01, 0.015, 0.02)
HORIZONS = (5, 10, 20)
ESTATE_TAX_THRESHOLD_USD = 60_000.0
DEFAULT_FEE = 800.0
DEFAULT_TAX = 0.30


# ---------- 公式 ----------
def tax_advantage(dividend_yield: float, route1_tax: float, route3_tax: float = IRELAND_WITHHOLDING,
                  ter_gap: float = CSPX_TER - VOO_TER) -> float:
    """途徑 3 相對途徑 1 每年的結構優勢（資產的比例）：少扣的股息稅 − 多付的費用率。"""
    return dividend_yield * (route1_tax - route3_tax) - ter_gap


def transfer_extra_cost(k: int, monthly: float, fee: float, fx: float) -> float:
    """途徑 3 每次匯款比途徑 1 多付的固定成本（新台幣）：匯款費 + IBKR 手續費 − 途徑 1 這 k 個月的定期定額手續費。"""
    route3 = ROUTE3_IBKR["dca_commission"].fee((k * monthly - fee) / fx)
    route1 = k * ROUTE1_COSTS["dca_commission"].fee(monthly / fx)
    return fee + fx * (route3 - route1)


def cost_weight(monthly: float, years: float, growth: float) -> float:
    """每年固定成本（新台幣）→ 連續複利報酬率少多少的權重。growth = 連續複利成長率 g。"""
    if abs(growth) < 1e-9:
        return 2 / (12 * monthly * years)
    e = math.exp(growth * years)
    lost = (e - 1) / growth  # 每年 1 元的成本，到期末少掉的財富
    sensitivity = 12 * monthly * (years * e / growth - (e - 1) / growth**2)  # 期末財富對 g 的導數
    return lost / sensitivity


def dca_gap(adv: float, monthly: float, k: int, fee: float, years: float, expected_return: float,
            fx: float) -> float:
    """公式：定期定額時途徑 3 − 途徑 1 的 XIRR 差距（小數）。"""
    if k * monthly <= fee:  # 匯出的錢還不夠付匯款費
        return float("-inf")
    g = math.log(1 + expected_return)
    annual_cost = (12 / k) * transfer_extra_cost(k, monthly, fee, fx) + g * monthly * (k - 1) / 2
    return (1 + expected_return) * (adv - annual_cost * cost_weight(monthly, years, g))


def lump_extra_cost(amount: float, fee: float, fx: float) -> float:
    """單筆：途徑 3 比途徑 1 多付的一次性成本（新台幣）。途徑 1 手續費 0.1%、途徑 3 0.05%，金額大時可能是負的。"""
    route3 = ROUTE3_IBKR["commission"].fee((amount - fee) / fx)
    route1 = ROUTE1_COSTS["commission"].fee(amount / fx)
    return fee + fx * (route3 - route1)


def lump_gap(adv: float, amount: float, fee: float, years: float, fx: float, expected_return: float) -> float:
    """公式：單筆時途徑 3 − 途徑 1 的 XIRR 差距（小數）。一次性的額外成本攤在 T 年。"""
    extra = lump_extra_cost(amount, fee, fx)
    if extra >= amount:
        return float("-inf")
    return (1 + expected_return) * (adv + math.log(1 - extra / amount) / years)


def optimal_interval(extra_cost: float, monthly: float, expected_return: float) -> float:
    """Baumol–Tobin：讓「匯款費 + 閒置損失」最小的匯款間隔（月）。"""
    return math.sqrt(24 * extra_cost / (monthly * math.log(1 + expected_return)))


def solve_breakeven(gap, lo: float, hi: float, tol: float = 1e-6) -> float:
    """gap(金額) 由負轉正的金額（在對數尺度上二分；gap 隨金額遞增）。
    沒有兩平點時和 interpolate_breakeven 一致：最小金額就已勝出回傳 0、最大金額仍未勝出回傳 inf。"""
    g_lo, g_hi = gap(lo), gap(hi)
    if g_lo >= 0:
        return 0.0
    if g_hi < 0:
        return float("inf")
    a, b = math.log(lo), math.log(hi)
    while b - a > tol:
        mid = (a + b) / 2
        if gap(math.exp(mid)) < 0:
            a = mid
        else:
            b = mid
    return math.exp(b)


def formula_breakeven(mode: str, adv: float, fee: float, years: float, expected_return: float, fx: float,
                      lo: float = 1_000.0, hi: float = 1e8, intervals=INTERVALS) -> tuple[float, int | None]:
    """公式的兩平金額（定期定額：任一匯款頻率開始勝過途徑 1 的最小每月金額，與當時的頻率）。"""
    if mode == "lump":
        return solve_breakeven(lambda a: lump_gap(adv, a, fee, years, fx, expected_return), lo, hi), None
    best = (float("inf"), None)
    for k in intervals:
        m = solve_breakeven(lambda a: dca_gap(adv, a, k, fee, years, expected_return, fx), lo, hi)
        if m < best[0]:
            best = (m, k)
    return best


# ---------- 模擬 ----------
def interpolate_breakeven(amounts, gaps) -> float:
    """格點上的差距（途徑 3 − 途徑 1）第一次由負轉正的金額，用 1 ÷ 金額線性內插。

    沒有由負轉正：全部 ≥ 0 回傳 0（最小金額就已勝出）、全部 < 0 回傳 inf（最大金額仍未勝出）。"""
    a = np.asarray(amounts, float)
    g = np.asarray(gaps, float)
    if g[0] >= 0:
        return 0.0
    for i in range(1, len(a)):
        if g[i - 1] < 0 <= g[i]:
            x0, x1 = 1 / a[i - 1], 1 / a[i]
            x = x0 + (0 - g[i - 1]) * (x1 - x0) / (g[i] - g[i - 1])
            return 1 / x
    return float("inf")


def _route(key: str, **costs):
    base = {r.key: r for r in default_routes()}[key]
    return replace(base, costs={**base.costs, **costs})


def estate_exposure(result) -> tuple[float, pd.Timestamp | None]:
    """途徑 1 帳戶的美元價值：期間最高值、第一次超過 6 萬美元的日期。"""
    usd = result.nav("USD")
    over = usd[usd > ESTATE_TAX_THRESHOLD_USD]
    return float(usd.max()), (over.index[0] if len(over) else None)


def simulate_grid(prices: dict[str, pd.DataFrame], fx: pd.Series, start: str = START, end: str = END,
                  monthly_amounts=MONTHLY_AMOUNTS, lump_amounts=LUMP_AMOUNTS, fees=TRANSFER_FEES,
                  taxes=ROUTE1_TAXES, intervals=INTERVALS) -> pd.DataFrame:
    """每個金額跑：途徑 1 × 稅率、途徑 2、途徑 3 × 匯款費 × 匯款頻率（單筆只匯一次，不分頻率）。
    同一金額的所有途徑，投資人付款的次數與總額必須相同（check_same_cash_flows）。"""
    rows = []
    for mode, amounts in (("dca", monthly_amounts), ("lump", lump_amounts)):
        for amount in amounts:
            runs = [("route1", dict(withholding_tax=t), dict(tax=t)) for t in taxes]
            runs.append(("route2", {}, {}))
            ks = intervals if mode == "dca" else (1,)
            runs += [("route3", dict(deposit_fee_twd=f, contribution_interval=k), dict(fee=f, k=k))
                     for f in fees for k in ks]
            views = {}
            for n, (key, costs, tags) in enumerate(runs):
                result = run_route(_route(key, **costs), mode, prices, fx, start, end, amount)
                view = investor_view(result)
                views[n] = view
                row = {"mode": mode, "amount": amount, "route": key, "tax": np.nan, "fee": np.nan, "k": np.nan,
                       **tags, "xirr": view.xirr(), "usd_peak": np.nan, "over_60k_from": None}
                if key == "route1":
                    row["usd_peak"], row["over_60k_from"] = estate_exposure(result)
                rows.append(row)
            check_same_cash_flows(views)
    return pd.DataFrame(rows)


def best_route3(grid: pd.DataFrame, intervals=None) -> pd.DataFrame:
    """每個 (方案, 金額, 匯款費)：途徑 3 最好的匯款頻率與它的 XIRR（intervals 可限定只比較哪些頻率）。"""
    r3 = grid[grid["route"] == "route3"]
    if intervals is not None:
        r3 = r3[r3["k"].isin(intervals)]
    idx = r3.groupby(["mode", "amount", "fee"])["xirr"].idxmax()
    return r3.loc[idx, ["mode", "amount", "fee", "k", "xirr"]].reset_index(drop=True)


def comparison_table(grid: pd.DataFrame, fee: float = DEFAULT_FEE, tax: float = DEFAULT_TAX) -> pd.DataFrame:
    """每個金額一列：三條途徑的 XIRR、途徑 3 的最佳頻率、差距、勝出途徑、途徑 1 的遺產稅提醒。"""
    r1 = grid[(grid["route"] == "route1") & (grid["tax"] == tax)].set_index(["mode", "amount"])
    r2 = grid[grid["route"] == "route2"].set_index(["mode", "amount"])
    r3 = best_route3(grid)
    r3 = r3[r3["fee"] == fee].set_index(["mode", "amount"])
    out = pd.DataFrame({
        "途徑 1 XIRR": r1["xirr"], "途徑 2 XIRR": r2["xirr"], "途徑 3 XIRR": r3["xirr"], "途徑 3 匯款間隔（月）": r3["k"],
    })
    out["途徑 3 − 途徑 1（pp）"] = (out["途徑 3 XIRR"] - out["途徑 1 XIRR"]) * 100
    out["途徑 2 − 途徑 1（pp）"] = (out["途徑 2 XIRR"] - out["途徑 1 XIRR"]) * 100
    names = {"途徑 1 XIRR": "途徑 1", "途徑 2 XIRR": "途徑 2", "途徑 3 XIRR": "途徑 3"}
    out["勝出"] = out[list(names)].idxmax(axis=1).map(names)
    out["途徑 1 最高持有（美元）"] = r1["usd_peak"]
    out["途徑 1 超過 6 萬美元"] = r1["over_60k_from"].map(lambda d: str(d.date()) if pd.notna(d) else "未超過")
    return out.reset_index()


def sim_breakeven(grid: pd.DataFrame, mode: str, fee: float, tax: float, intervals=None) -> float:
    r1 = grid[(grid["route"] == "route1") & (grid["tax"] == tax) & (grid["mode"] == mode)].set_index("amount")["xirr"]
    r3 = best_route3(grid, intervals)
    r3 = r3[(r3["fee"] == fee) & (r3["mode"] == mode)].set_index("amount")["xirr"]
    gaps = (r3 - r1.reindex(r3.index)).sort_index()
    return interpolate_breakeven(gaps.index, gaps.to_numpy())


def average_dividend_yield(spy: pd.DataFrame, start: str, end: str) -> float:
    """期間平均殖利率 = 期間配息合計 ÷ 年數 ÷ 期間平均收盤價。"""
    df = spy.loc[start:end]
    years = (df.index[-1] - df.index[0]).days / 365.25
    return float(df["dividends"].fillna(0.0).sum() / years / df["close"].mean())


def realized_advantage(grid: pd.DataFrame, years: float, fx: float, fee: float = DEFAULT_FEE,
                       tax: float = DEFAULT_TAX) -> float:
    """實現的優勢（連續複利，和 tax_advantage 同單位）：最大單筆金額的模擬差距，反解 lump_gap。"""
    lump = grid[grid["mode"] == "lump"]
    amount = lump["amount"].max()
    r1 = lump[(lump["route"] == "route1") & (lump["tax"] == tax) & (lump["amount"] == amount)]["xirr"].iloc[0]
    r3 = lump[(lump["route"] == "route3") & (lump["fee"] == fee) & (lump["amount"] == amount)]["xirr"].iloc[0]
    return (r3 - r1) / (1 + r1) - math.log(1 - lump_extra_cost(amount, fee, fx) / amount) / years


def route1_return(grid: pd.DataFrame, mode: str, tax: float = DEFAULT_TAX) -> float:
    """公式用的預期報酬 R：模擬中途徑 1 的 XIRR（各金額的中位數）。單筆與定期定額的 XIRR 不同，分開取。"""
    r1 = grid[(grid["route"] == "route1") & (grid["tax"] == tax) & (grid["mode"] == mode)]
    return float(r1["xirr"].median())


def formula_check(grid: pd.DataFrame, adv_theory: float, adv_realized: float, years: float,
                  fx: float, fee: float = DEFAULT_FEE, tax: float = DEFAULT_TAX) -> pd.DataFrame:
    """每個金額：模擬差距 vs 公式差距（理論優勢、實現優勢），單位 pp。"""
    sim = comparison_table(grid, fee, tax)
    rows = []
    for _, r in sim.iterrows():
        expected_return = route1_return(grid, r["mode"], tax)
        if r["mode"] == "dca":
            f = lambda adv: max(dca_gap(adv, r["amount"], k, fee, years, expected_return, fx) for k in INTERVALS)  # noqa: E731
            k_formula = max(INTERVALS, key=lambda k: dca_gap(0.0, r["amount"], k, fee, years, expected_return, fx))
            k_star = optimal_interval(transfer_extra_cost(1, r["amount"], fee, fx), r["amount"], expected_return)
        else:
            f = lambda adv: lump_gap(adv, r["amount"], fee, years, fx, expected_return)  # noqa: E731
            k_formula, k_star = None, None
        rows.append({"方案": MODES[r["mode"]].split(" ")[0], "金額": r["amount"],
                     "模擬（pp）": r["途徑 3 − 途徑 1（pp）"], "模擬最佳間隔": r["途徑 3 匯款間隔（月）"],
                     "公式・理論優勢（pp）": f(adv_theory) * 100, "公式・實現優勢（pp）": f(adv_realized) * 100,
                     "公式最佳間隔": k_formula, "k*（連續）": k_star})
    return pd.DataFrame(rows)


def breakeven_table(grid: pd.DataFrame, period_yield: float, adv_realized: float, years: float,
                    fx: float, fees=TRANSFER_FEES, taxes=ROUTE1_TAXES,
                    yields=DIVIDEND_YIELDS) -> pd.DataFrame:
    """匯款費 × 途徑 1 稅率：模擬與公式的兩平金額（每月、單筆），以及殖利率 1%／1.5%／2% 時公式的兩平點。"""
    rows = []
    for tax in taxes:
        for fee in fees:
            row = {"途徑 1 股息稅": tax, "匯款費": fee}
            for mode, label in (("dca", "每月"), ("lump", "單筆")):
                expected_return = route1_return(grid, mode, DEFAULT_TAX)
                row[f"{label}・模擬"] = sim_breakeven(grid, mode, fee, tax)
                realized = adv_realized - tax_advantage(period_yield, DEFAULT_TAX) + tax_advantage(period_yield, tax)
                row[f"{label}・公式（實現優勢）"] = formula_breakeven(mode, realized, fee, years, expected_return, fx)[0]
                for y in (period_yield, *yields):
                    name = "期間殖利率" if y == period_yield else f"殖利率 {y:.1%}"
                    row[f"{label}・公式（{name}）"] = formula_breakeven(
                        mode, tax_advantage(y, tax), fee, years, expected_return, fx)[0]
            rows.append(row)
    return pd.DataFrame(rows)


def horizon_table(proxies: dict[str, pd.DataFrame], spy: pd.DataFrame, fx: pd.Series, end: str = END,
                  horizons=HORIZONS, monthly_amounts=MONTHLY_AMOUNTS, fee: float = DEFAULT_FEE,
                  tax: float = DEFAULT_TAX) -> pd.DataFrame:
    """投資年數不同時的每月兩平金額：用代理序列，期間 = 截至 end 的最近 N 年（每個年數只有一段歷史）。
    另跑單筆 NT$1,000 萬（固定成本可忽略）量出該期間實現的優勢，代進公式。"""
    rows = []
    end_ts = pd.Timestamp(end)
    for n in horizons:
        start = str((end_ts - pd.DateOffset(years=n)).date())
        grid = simulate_grid(proxies, fx, start, end, monthly_amounts=monthly_amounts,
                             lump_amounts=(LUMP_AMOUNTS[-1],), fees=(fee,), taxes=(tax,))
        expected_return = route1_return(grid, "dca", tax)
        y = average_dividend_yield(spy, start, end)
        rate = float(fx.loc[start:end].mean())
        theory = tax_advantage(y, tax)
        realized = realized_advantage(grid, n, rate, fee, tax)
        rows.append({
            "投資年數": n, "期間": f"{start}～{end}", "期間殖利率": y,
            "理論優勢": theory, "實現優勢": realized,
            "每月兩平・模擬": sim_breakeven(grid, "dca", fee, tax),
            "每月兩平・公式（理論優勢）": formula_breakeven("dca", theory, fee, n, expected_return, rate)[0],
            "每月兩平・公式（實現優勢）": formula_breakeven("dca", realized, fee, n, expected_return, rate)[0],
            # 只用每月匯款（沒有等匯款的閒置）：把「閒置剛好躲過下跌」這種路徑運氣分開
            "每月匯款兩平・模擬": sim_breakeven(grid, "dca", fee, tax, intervals=(1,)),
            "每月匯款兩平・公式（實現優勢）": formula_breakeven("dca", realized, fee, n, expected_return, rate,
                                                       intervals=(1,))[0],
            "途徑 1 XIRR（定期定額）": expected_return,
        })
    return pd.DataFrame(rows)
