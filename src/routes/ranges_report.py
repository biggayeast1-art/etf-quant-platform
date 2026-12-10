"""3-3 功能二報告：結果範圍（2000 年起每個月初一個起點），存到 data/reports/ranges_*.csv。

    .venv\\Scripts\\python -m src.routes.ranges_report                 計算並存到 data/reports/
    .venv\\Scripts\\python -m src.routes.ranges_report --publish       另外複製到 results/ranges/（進 Git，網站讀這裡）

--publish 會覆蓋 results/ranges/，manifest.json 記錄資料結束日、參數與產生結果的程式 commit；
程式必須已 commit（否則 manifest 的 commit 對不到程式，加 --allow-dirty 才允許）。
確認數字與 PLAN 一致後才 publish、commit（和研究結果版本一樣：網站只讀確認過的檔案）。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from src.data.fx import get_fx
from src.routes.compare import END
from src.routes.data import load_route_prices
from src.routes.proxy import proxy_prices
from src.routes.ranges import (
    AMOUNTS, HORIZONS, MIN_INDEPENDENT_FOR_PERCENTILES, ROUTE3_INTERVAL, default_workers, route_gaps, run_all,
    summarize,
)

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "reports"
PUBLISH_DIR = ROOT / "results" / "ranges"
FILES = ["ranges_runs.csv", "ranges_summary.csv", "ranges_route_gaps.csv"]
LABELS = {"route1": "途徑 1", "route2": "途徑 2", "route3": "途徑 3"}


def pct(v: float) -> str:
    return "" if pd.isna(v) else f"{v * 100:5.1f}%"


def money(v: float) -> str:
    return "" if pd.isna(v) else f"{v / 10_000:7.1f} 萬"


def print_summary(summary: pd.DataFrame) -> None:
    for mode, label in (("dca", "定期定額每月 NT$1 萬"), ("lump", "單筆 NT$100 萬")):
        print(f"\n== {label}（新台幣、含成本與稅、變現後；XIRR ／ 期末財富）==")
        for _, r in summary[summary["mode"] == mode].iterrows():
            head = (f"{r['years']:>2} 年 {LABELS[r['route']]} 起點 {r['starts']:>3}、獨立期間 {r['independent']:.1f}"
                    f"｜投入 {money(r['invested'])}")
            if r["percentiles_shown"]:
                body = (f"｜壞 P10 {pct(r['p10_xirr'])} {money(r['p10_wealth'])}　中 P50 {pct(r['p50_xirr'])} "
                        f"{money(r['p50_wealth'])}　好 P90 {pct(r['p90_xirr'])} {money(r['p90_wealth'])}")
            else:
                body = "｜（不顯示分位數）"
            ends = (f"｜最差 {pct(r['worst_xirr'])}（{r['worst_start'].date()} 起）"
                    f"　中間 {pct(r['middle_xirr'])}（{r['middle_start'].date()}）"
                    f"　最好 {pct(r['best_xirr'])}（{r['best_start'].date()}）｜虧損起點 {r['share_loss']:.0%}")
            print(head + body + ends)


def dirty_files() -> list[str]:
    """未 commit 的檔案（results/ranges/ 本身除外）。"""
    out = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=ROOT).stdout
    return [line[3:] for line in out.splitlines() if not line[3:].startswith("results/ranges")]


def publish(params: dict) -> None:
    PUBLISH_DIR.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        shutil.copy2(OUT_DIR / f, PUBLISH_DIR / f)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    manifest = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "git_commit": commit.stdout.strip(),
        **params,
        "files": FILES,
    }
    (PUBLISH_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已複製到 {PUBLISH_DIR}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=default_workers(), help="平行程序數；1 = 單核心")
    parser.add_argument("--publish", action="store_true", help="另外複製到 results/ranges/")
    parser.add_argument("--allow-dirty", action="store_true", help="程式有未 commit 的修改仍允許 publish")
    args = parser.parse_args()
    if args.publish and not args.allow_dirty and dirty_files():
        raise SystemExit(f"有未 commit 的檔案，manifest 的 commit 會對不到程式：{dirty_files()}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    spy, fx = load_route_prices(["SPY"])["SPY"], get_fx()
    proxies = proxy_prices(spy, fx)
    dates = proxies["VOO"].dropna(subset=["close"]).index

    t0 = time.time()
    runs = run_all(proxies, fx, workers=args.workers)
    summary = summarize(runs, dates)
    gaps = route_gaps(runs)
    for name, df in zip(FILES, (runs, summary, gaps)):
        df.to_csv(OUT_DIR / name, encoding="utf-8-sig", index=False)
    print(f"回測 {len(runs)} 次（{args.workers} 個程序，{time.time() - t0:.0f} 秒）；價格 = 代理序列（SPY 2000 年起），"
          f"資料可用月份 {runs['start'].min().date()} ～ {runs['end'].max().date()}")
    print(f"途徑 3 定期定額每 {ROUTE3_INTERVAL} 個月匯一次；獨立期間 >= {MIN_INDEPENDENT_FOR_PERCENTILES:.0f} 才顯示分位數。")
    print_summary(summary)

    print("\n== 途徑之間的差距 vs 起點之間的差距（XIRR，個百分點）==")
    for _, r in gaps.iterrows():
        print(f"{r['years']:>2} 年 {r['mode']:<4}｜途徑 3 − 途徑 1 中位數 {r['route3_minus_route1_median']:+.2f}"
              f"（{r['route3_minus_route1_min']:+.2f}～{r['route3_minus_route1_max']:+.2f}）"
              f"｜途徑 2 − 途徑 1 中位數 {r['route2_minus_route1_median']:+.2f}"
              f"（{r['route2_minus_route1_min']:+.2f}～{r['route2_minus_route1_max']:+.2f}）"
              f"｜途徑 1 最好 − 最差起點 {r['route1_best_minus_worst']:.1f}")
    print(f"\n已存到 {OUT_DIR}")
    if args.publish:
        publish({
            "end": END, "horizons": list(HORIZONS), "amounts_twd": AMOUNTS, "route3_interval_months": ROUTE3_INTERVAL,
            "min_independent_for_percentiles": MIN_INDEPENDENT_FOR_PERCENTILES,
            "prices": "proxy series from SPY (src/routes/proxy.py)",
            "first_start": str(runs["start"].min().date()), "last_end": str(runs["end"].max().date()),
        })


if __name__ == "__main__":
    main()
