"""首頁的數字（3-4）：「投資 10 年，開始時間和購買途徑各差多少」長條圖與第一張結論卡。

全部從 results/ranges 讀（每月定期定額 NT$1 萬、2000 年起每個月一個起點），不寫死：資料更新後首頁跟著變。
    - 開始時間的差距：途徑 1 在所有起點中，最好與最差起點的年化報酬（XIRR）相減。
    - 購買途徑的差距：同一個起點，途徑 2（或 3）減途徑 1 的 XIRR 差距，取所有起點的中位數（典型的差距），顯示絕對值。
      同一起點相比，才不會把「開始時間」的影響混進「途徑」的差距。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"
HOME_YEARS = 10
HOME_MODE = "dca"


@dataclass(frozen=True)
class TenYearGaps:
    years: int
    starts: int          # 起點數（每個月一個）
    timing_pp: float     # 最好與最差起點的差距（個百分點）
    route2_pp: float     # 途徑 2（台股 00646）與途徑 1（複委託 VOO）的典型差距（絕對值）
    route3_pp: float     # 途徑 3（海外券商 CSPX）與途徑 1 的典型差距（絕對值）

    def route_range(self) -> tuple[float, float]:
        """兩條途徑差距的小、大值（卡片寫「差距只有 a～b 個百分點」）。"""
        return min(self.route2_pp, self.route3_pp), max(self.route2_pp, self.route3_pp)


def ten_year_gaps(route_gaps: pd.DataFrame, summary: pd.DataFrame, years: int = HOME_YEARS,
                  mode: str = HOME_MODE) -> TenYearGaps:
    """從 ranges_route_gaps.csv 與 ranges_summary.csv 取出首頁用的差距。"""
    g = route_gaps[(route_gaps["years"] == years) & (route_gaps["mode"] == mode)]
    s = summary[(summary["years"] == years) & (summary["mode"] == mode) & (summary["route"] == "route1")]
    if len(g) != 1 or len(s) != 1:
        raise ValueError(f"results/ranges 沒有 {years} 年、{mode} 的結果")
    g, s = g.iloc[0], s.iloc[0]
    return TenYearGaps(
        years=years,
        starts=int(s["starts"]),
        timing_pp=float(g["route1_best_minus_worst"]),
        route2_pp=abs(float(g["route2_minus_route1_median"])),
        route3_pp=abs(float(g["route3_minus_route1_median"])),
    )


def load_ten_year_gaps(results_dir: Path = RESULTS_DIR) -> TenYearGaps:
    d = results_dir / "ranges"
    return ten_year_gaps(pd.read_csv(d / "ranges_route_gaps.csv"), pd.read_csv(d / "ranges_summary.csv"))


@dataclass(frozen=True)
class Bar:
    label: str
    value: float
    width_pct: float     # 相對最長那條的寬度（%）
    kind: str            # "timing"（主色）或 "route"（橘色：途徑差距）

    @property
    def text(self) -> str:
        return fmt_pp(self.value)


def fmt_pp(x: float) -> str:
    """個百分點，四捨五入到小數一位。"""
    return f"{x:.1f}"


def gap_bars(gaps: TenYearGaps) -> list[Bar]:
    """長條圖三列：寬度依數值等比例（同一把尺），最長的開始時間差距 = 100%。"""
    rows = [("最好與最差的開始時間", gaps.timing_pp, "timing"),
            ("台股 00646 和複委託 VOO", gaps.route2_pp, "route"),
            ("海外券商 CSPX 和複委託 VOO", gaps.route3_pp, "route")]
    top = max(v for _, v, _ in rows)
    return [Bar(label, v, 100 * v / top if top > 0 else 0.0, kind) for label, v, kind in rows]


def estate_sentence(results_dir: Path = RESULTS_DIR) -> str:
    """首頁遺產稅卡片的最後一句：標明開始時間，年數取整（首頁不需要小數點）。"""
    import json

    manifest = json.loads((results_dir / "amounts" / "manifest.json").read_text(encoding="utf-8"))
    start = pd.Timestamp(manifest["start"])
    when = f"{start.year} 年底" if start.month == 12 else f"{start.year} 年 {start.month} 月"
    return f"以 {when}開始計算，每月投入 1 萬元，大約 {round(load_estate_years(results_dir))} 年就會超過。"


def load_estate_years(results_dir: Path = RESULTS_DIR, amount: float = 10_000.0) -> float:
    """每月投入 1 萬元，途徑 1 約幾年後持有超過 6 萬美元（results/amounts，和規劃工具同一個計算）。"""
    import json

    from src.web.planner import estate_years

    d = results_dir / "amounts"
    manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    years = estate_years(pd.read_csv(d / "routes_amounts_tax30.csv", encoding="utf-8-sig"), manifest["start"], amount)
    if years is None:
        raise ValueError("results/amounts 中每月 1 萬沒有超過 6 萬美元")
    return years
