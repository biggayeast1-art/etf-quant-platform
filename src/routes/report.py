"""3-2 途徑比較報告：三條途徑的基本比較、敏感度情境、00646 差距拆解，以及 3-3 代理序列的驗證，
存到 data/reports/routes_*.csv。

    .venv\\Scripts\\python -m src.routes.report              計算並存到 data/reports/
    .venv\\Scripts\\python -m src.routes.report --publish    另外發布到 results/routes/（網站讀這裡；程式須已 commit）

用語規則（3-2 決定）：00646 與 CSPX 的總差距含期初／期末溢折價與日期對齊，不可整段稱為「途徑 2 的年化成本」；
可以稱為成本的是拆解後的「基金層級落後」（00646 淨值相對 VOO 扣 30% 股息稅），而且要附上逐年範圍。
"""

from __future__ import annotations

import argparse

import pandas as pd

from src.data.fx import get_fx
from src.data.nav import get_nav
from src.routes.compare import (
    END, END_ALT, MODES, START, compare_routes, default_routes, scenario_table, transfer_table,
)
from src.routes.data import load_route_prices
from src.routes.nav_gap import decompose, premium_sensitivity
from src.routes.proxy import backtest_check, proxy_prices, validation_table
from src.routes.publish import REPORT_DIR as OUT_DIR
from src.routes.publish import check_clean, publish

TICKERS = ["VOO", "SPY", "00646.TW", "CSPX.L"]
FILES = (
    [f"routes_{kind}_{mode}.csv" for kind in ("base", "scenarios") for mode in MODES]
    + [f"routes_transfer_{end}.csv" for end in (END, END_ALT)]
    + ["routes_nav_gap.csv", "routes_nav_gap_sensitivity.csv", "routes_nav_gap_yearly.csv",
       "routes_proxy_check.csv", "routes_proxy_backtest.csv"]
)


def yearly_drag(nav: pd.DataFrame, cspx: pd.Series, voo: pd.DataFrame, fx: pd.Series) -> pd.DataFrame:
    rows = []
    for y in range(pd.Timestamp(START).year + 1, pd.Timestamp(END).year):
        d = decompose(nav, cspx, voo, fx, f"{y}-01-01", f"{y}-12-31")
        rows.append({"年": y, "基金層級落後": d["gap_fund_drag"], "CSPX − VOO（扣 30%）": d["gap_cspx_vs_voo"],
                     "溢折價": d["gap_premium"]})
    return pd.DataFrame(rows).set_index("年")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="另外發布到 results/routes/")
    parser.add_argument("--allow-dirty", action="store_true", help="程式有未 commit 的修改仍允許發布")
    args = parser.parse_args()
    if args.publish:
        check_clean(args.allow_dirty)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prices, fx = load_route_prices(TICKERS), get_fx()
    print(f"期間 {START} ～ {END}；三條途徑一律 t 日收盤決定、t+1 日收盤成交\n")
    for mode, label in MODES.items():
        table, _ = compare_routes(default_routes(), mode, prices, fx)
        table.to_csv(OUT_DIR / f"routes_base_{mode}.csv", encoding="utf-8-sig")
        scen = scenario_table(prices, fx, mode)
        scen.to_csv(OUT_DIR / f"routes_scenarios_{mode}.csv", encoding="utf-8-sig")
        print(f"== {label} ==")
        cols = ["期末變現（新台幣）", "年化報酬（TWR）", "XIRR（變現後）", "最大回撤（月底）"]
        print(table.set_index("途徑")[cols].to_string(float_format=lambda v: f"{v:,.4f}"))
        print(scen[["途徑 3 − 途徑 1（pp）", "途徑 3 − 途徑 2（pp）"]].round(2).to_string(), "\n")

    print("== 定期定額：途徑 3 每月存新台幣、每月／每季／每年匯一次（與途徑 1、2 並列）==")
    print("投資人每月第一個交易日付 NT$1 萬（XIRR 的現金流）；匯款日才進券商帳戶，每次扣一次匯款費。")
    print("待匯現金預設不計利息；「年利率 1%」只是示意，不代表特定銀行的利率。")
    for end, note in ((END, "主要結果"), (END_ALT, "結束日敏感度：每季、每年剛匯完，沒有殘留")):
        t = transfer_table(prices, fx, START, end)
        t.to_csv(OUT_DIR / f"routes_transfer_{end}.csv", encoding="utf-8-sig")
        show = t.set_index("途徑")[["匯款次數", "期末待匯現金（新台幣）", "匯款費合計（新台幣）", "XIRR（變現後）",
                                     "年化報酬（TWR）"]]
        print(f"-- 結束日 {end}（{note}；每條途徑付款 {int(t['付款次數'].iloc[0])} 次）--")
        print(show.to_string(float_format=lambda v: f"{v:,.4f}"), "\n")

    nav = get_nav()
    d = decompose(nav, prices["CSPX.L"]["close"], prices["VOO"], fx, START, END)
    sens = premium_sensitivity(nav, prices["CSPX.L"]["close"], prices["VOO"], fx, START, END)
    yearly = yearly_drag(nav, prices["CSPX.L"]["close"], prices["VOO"], fx)
    pd.Series(d).to_csv(OUT_DIR / "routes_nav_gap.csv", encoding="utf-8-sig")
    sens.to_csv(OUT_DIR / "routes_nav_gap_sensitivity.csv", encoding="utf-8-sig", index=False)
    yearly.to_csv(OUT_DIR / "routes_nav_gap_yearly.csv", encoding="utf-8-sig")
    pp = lambda v: f"{v * 100:+.2f} 個百分點"  # noqa: E731
    print("== 00646 比 CSPX 少的報酬（投資人成本之前，連續複利年化）==")
    print(f"總差距                         {pp(d['gap_total'])}")
    print(f"  ① CSPX − VOO（股息扣 30%）     {pp(d['gap_cspx_vs_voo'])}  ← 倫敦 UCITS 的結構差異，對日期敏感")
    print(f"  ② VOO（扣 30%）− 00646 淨值    {pp(d['gap_fund_drag'])}  ← 00646 基金層級的落後"
          f"（逐年 {yearly['基金層級落後'].min() * 100:.2f}～{yearly['基金層級落後'].max() * 100:.2f}）")
    print(f"  ③ 期初／期末溢折價             {pp(d['gap_premium'])}  ← 期初 {d['premium_start']:+.2%}、"
          f"期末 {d['premium_end']:+.2%}，只跟這兩天有關，不是每年的成本")
    print(f"期初／期末各移動 ±1 天：總差距 {sens['gap_total'].min() * 100:.2f}～{sens['gap_total'].max() * 100:.2f}、"
          f"② {sens['gap_fund_drag'].min() * 100:.2f}～{sens['gap_fund_drag'].max() * 100:.2f}")

    print("\n== 3-3 代理序列（用 SPY 推估 2000 年起的三條途徑）與實際資料的差距 ==")
    check = validation_table(prices["SPY"], prices, nav, fx, END)
    check.to_csv(OUT_DIR / "routes_proxy_check.csv", encoding="utf-8-sig", index=False)
    for _, r in check.iterrows():
        print(f"{r['比較']:<22} {r['start'].date()}～{r['end'].date()}  年化差距 {r['annual_gap'] * 100:+.2f}  "
              f"追蹤誤差 {r['tracking_error'] * 100:.2f}%  逐年 {r['year_min'] * 100:+.2f}～{r['year_max'] * 100:+.2f}"
              f"（{r['n_years']} 年，個百分點；正值 = 代理高估）")
    print("途徑 2 的基金落後 0.60 是用同一段期間量出來的（校準），年化差距接近 0 是設計使然；看逐年差距與追蹤誤差。")
    bt = backtest_check(prices, proxy_prices(prices["SPY"], fx), fx, START, END)
    bt.to_csv(OUT_DIR / "routes_proxy_backtest.csv", encoding="utf-8-sig", index=False)
    print(f"-- 完整回測（含成本與稅，{START}～{END}）：投資人層級 XIRR --")
    print(bt.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    print(f"\n已存到 {OUT_DIR}")
    if args.publish:
        publish("routes", FILES, {"start": START, "end": END, "end_alt": END_ALT, "tickers": TICKERS})


if __name__ == "__main__":
    main()
