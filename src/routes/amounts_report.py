"""3-3 功能一報告：依投入金額選途徑，存到 data/reports/routes_amounts_*.csv。

    .venv\\Scripts\\python -m src.routes.amounts_report              計算並存到 data/reports/
    .venv\\Scripts\\python -m src.routes.amounts_report --publish    另外發布到 results/amounts/（網站讀這裡；程式須已 commit）

說明方式（頁面沿用）：
    - 兩平金額 = 途徑 3（最佳匯款頻率）開始勝過途徑 1 的金額；用 1 ÷ 金額在格點之間內插。
      0 = 最小格點就已勝出；inf = 最大格點仍未勝出（「不會勝出」）。
    - 途徑 1 持有超過 6 萬美元：美國遺產稅風險（docs/ROUTES_VERIFICATION.md 第 3 節），不放進報酬，只提醒。
"""

from __future__ import annotations

import argparse
import math

import pandas as pd

from src.data.fx import get_fx
from src.routes.amounts import (
    DEFAULT_FEE, DEFAULT_TAX, DIVIDEND_YIELDS, HORIZONS, INTERVALS, LUMP_AMOUNTS, MONTHLY_AMOUNTS, ROUTE1_TAXES, average_dividend_yield, breakeven_table, comparison_table, formula_check, horizon_table,
    realized_advantage, simulate_grid, tax_advantage,
)
from src.routes.compare import END, START, TRANSFER_FEES
from src.routes.data import load_route_prices
from src.routes.proxy import proxy_prices
from src.routes.publish import REPORT_DIR as OUT_DIR
from src.routes.publish import check_clean, publish

FILES = ["routes_amounts_grid.csv", "routes_amounts_tax30.csv", "routes_amounts_tax15.csv",
         "routes_amounts_formula_check.csv", "routes_amounts_breakeven.csv", "routes_amounts_horizon.csv"]
TICKERS = ["VOO", "SPY", "00646.TW", "CSPX.L"]


def money(v: float) -> str:
    if v == 0:
        return "最小金額就勝出"
    if math.isinf(v):
        return "不會勝出"
    return f"NT${v:,.0f}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="另外發布到 results/amounts/")
    parser.add_argument("--allow-dirty", action="store_true", help="程式有未 commit 的修改仍允許發布")
    args = parser.parse_args()
    if args.publish:
        check_clean(args.allow_dirty)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prices, fx = load_route_prices(TICKERS), get_fx()
    years = (pd.Timestamp(END) - pd.Timestamp(START)).days / 365.25
    rate = float(fx.loc[START:END].mean())
    period_yield = average_dividend_yield(prices["SPY"], START, END)

    grid = simulate_grid(prices, fx)
    grid.to_csv(OUT_DIR / "routes_amounts_grid.csv", encoding="utf-8-sig", index=False)
    adv_theory = tax_advantage(period_yield, DEFAULT_TAX)
    adv_realized = realized_advantage(grid, years, rate)

    print(f"期間 {START} ～ {END}（{years:.1f} 年），實際價格；途徑 3 取每個金額下最好的匯款頻率（每 1／2／3／6／12 個月）")
    for tax in (0.30, 0.15):
        table = comparison_table(grid, DEFAULT_FEE, tax)
        table.to_csv(OUT_DIR / f"routes_amounts_tax{tax * 100:.0f}.csv", encoding="utf-8-sig", index=False)
        print(f"\n== 途徑 1 股息稅 {tax:.0%}、匯款費 NT${DEFAULT_FEE:,.0f}（XIRR，變現後）==")
        cols = ["mode", "amount", "途徑 1 XIRR", "途徑 2 XIRR", "途徑 3 XIRR", "途徑 3 匯款間隔（月）",
                "途徑 3 − 途徑 1（pp）", "途徑 2 − 途徑 1（pp）", "勝出", "途徑 1 超過 6 萬美元"]
        print(table[cols].to_string(index=False, float_format=lambda v: f"{v:,.4f}"))
    print("途徑 1 超過 6 萬美元：美國遺產稅風險（不進報酬，見 ROUTES_VERIFICATION.md 第 3 節）。")

    check = formula_check(grid, adv_theory, adv_realized, years, rate)
    check.to_csv(OUT_DIR / "routes_amounts_formula_check.csv", encoding="utf-8-sig", index=False)
    print(f"\n== 公式交叉驗證（途徑 3 − 途徑 1，pp）期間平均殖利率 {period_yield:.2%}："
          f"理論優勢 {adv_theory * 100:.3f}、實現優勢 {adv_realized * 100:.3f}（連續複利 pp／年）==")
    print(check.to_string(index=False, float_format=lambda v: f"{v:,.3f}"))

    be = breakeven_table(grid, period_yield, adv_realized, years, rate)
    be.to_csv(OUT_DIR / "routes_amounts_breakeven.csv", encoding="utf-8-sig", index=False)
    print("\n== 損益兩平金額（途徑 3 開始勝過途徑 1）==")
    show = be.set_index(["途徑 1 股息稅", "匯款費"]).T
    print(show.map(money).to_string())

    hz = horizon_table(proxy_prices(prices["SPY"], fx), prices["SPY"], fx)
    hz.to_csv(OUT_DIR / "routes_amounts_horizon.csv", encoding="utf-8-sig", index=False)
    print(f"\n== 投資年數與兩平點（代理序列，截至 {END} 的最近 N 年；每個年數只有一段歷史）==")
    for _, r in hz.iterrows():
        print(f"{r['投資年數']:>2} 年 {r['期間']} 殖利率 {r['期間殖利率']:.2%} 優勢 理論 {r['理論優勢'] * 100:.3f}／"
              f"實現 {r['實現優勢'] * 100:.3f}｜每月兩平：模擬 {money(r['每月兩平・模擬'])}、"
              f"公式 {money(r['每月兩平・公式（實現優勢）'])}｜只用每月匯款：模擬 {money(r['每月匯款兩平・模擬'])}、"
              f"公式 {money(r['每月匯款兩平・公式（實現優勢）'])}")
    print(f"\n已存到 {OUT_DIR}")
    if args.publish:
        publish("amounts", FILES, {
            "start": START, "end": END, "years": years, "fx_mean": rate, "period_dividend_yield": period_yield,
            "adv_theory": adv_theory, "adv_realized": adv_realized,
            "monthly_amounts": list(MONTHLY_AMOUNTS), "lump_amounts": list(LUMP_AMOUNTS), "intervals": list(INTERVALS),
            "fees": list(TRANSFER_FEES), "route1_taxes": list(ROUTE1_TAXES), "dividend_yields": list(DIVIDEND_YIELDS),
            "horizons": list(HORIZONS), "default_fee": DEFAULT_FEE, "default_tax": DEFAULT_TAX,
        })


if __name__ == "__main__":
    main()
