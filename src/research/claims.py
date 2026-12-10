"""研究結論的自動檢查（2-8）：每一條寫在 findings.md 的結論，都要有一個可以用版本資料驗證的條件。

三種結論：
    穩健      在 2-7 的所有穩健性檢查中都成立（不同起點、成本、標的、參數）；是對過去資料的描述，不是對未來的保證
    運氣      「無法和運氣區分」：差異的檢定量都 < 2、或結論隨期間翻轉；檢查的是「仍然無法區分」
    觀察      觀察到的現象，但不是每個情況都成立，不能當成穩健的結論；檢查的是文字描述本身仍正確

資料更新、產生新版本後執行 `python -m src.research.claims v2`：列出哪些結論在新資料下不成立，
必須修改文字（或把結論降級）後才能切換版本。

注意：滾動起點的 10 年期間大量重疊，「11 個起點都成立」是描述，不是 11 次獨立的證據。
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from typing import Callable

import pandas as pd

from src.research.snapshot import Snapshot, load

KINDS = {"穩健": "穩健的結論", "運氣": "無法和運氣區分", "觀察": "觀察到的現象"}
PASSIVE = ["60/40 每季再平衡", "9 檔等權重", "SPY 買進持有"]
MOMENTUM = ["動能 12-1 前 3", "動能＋絕對動能"]


@dataclass(frozen=True)
class Claim:
    id: str
    kind: str
    title: str
    check: Callable[[Snapshot], tuple[bool, str]]


@dataclass(frozen=True)
class Result:
    claim: Claim
    passed: bool
    detail: str


def _rolling(s: Snapshot) -> pd.DataFrame:
    return s.table("robustness_rolling.csv")


# ---------- 給人讀的格式（網頁與指令列都會顯示 detail） ----------

def _pct(x: float, digits: int = 1, signed: bool = False) -> str:
    """百分比；四捨五入後是 0 的不顯示負號（避免 -0.00%）。"""
    x = round(float(x), digits + 2) + 0.0  # + 0.0 把 -0.0 變成 0.0
    return f"{x:{'+' if signed and x != 0 else ''}.{digits}%}"


def _pp(lo: float, hi: float, signed: bool = False) -> str:
    """兩個比率相減的差距（例如回撤差）用「個百分點」表示，不用 %，避免和相對變化混淆。"""
    return f"{_num(lo * 100, 1 if not signed else 2, signed)}～{_num(hi * 100, 1 if not signed else 2, signed)} 個百分點"


def _num(x: float, digits: int = 2, signed: bool = False) -> str:
    x = round(float(x), digits) + 0.0
    return f"{x:{'+' if signed and x != 0 else ''}.{digits}f}"


def _yes(flag) -> str:
    return "是" if bool(flag) else "否"


def _join(items, suffix: str = "") -> str:
    items = [str(i) for i in items]
    return "、".join(items) + suffix if items else "（無）"


def _cases(r: pd.DataFrame, strategies: int | None = None) -> str:
    """說明計數單位：滾動起點表的每一列是「策略 × 起點 × 成本情境」，不是獨立的起點。"""
    head = f"{strategies} 個策略 × " if strategies else ""
    return f"{head}{r['起點'].nunique()} 個起點 × {r['成本'].nunique()} 種成本情境"


# ---------- 穩健 ----------

def passive_cost_is_tax(s: Snapshot) -> tuple[bool, str]:
    r = _rolling(s)
    x = r[r["策略"].isin(PASSIVE)]
    low = x["預扣稅占比"].min()
    return bool(low >= 0.80), (f"被動策略的預扣稅占總成本：最低 {_pct(low, 0)}"
                               f"（{_cases(x, x['策略'].nunique())}，共 {len(x)} 種情況）")


def momentum_costs_more(s: Snapshot) -> tuple[bool, str]:
    r = _rolling(s)
    grid = s.table("robustness_grid.csv")
    turnover = min(r[r["策略"].isin(MOMENTUM)]["換手率"].min(), grid["換手率"].min())
    wide = r.pivot_table(index=["成本", "起點"], columns="策略", values="累計成本")
    ratio = (wide["動能 12-1 前 3"] / wide["9 檔等權重"]).min()
    ok = turnover >= 1.5 and ratio >= 1.5
    return bool(ok), (f"動能換手率最低 {_pct(turnover, 0)}（網格：72 組參數 × {grid['成本'].nunique()} 種成本情境；滾動起點：{_cases(r)}）；"
                      f"動能累計成本 ÷ 等權重：最低 {ratio:.1f} 倍（{_cases(r)}）")


def absolute_momentum_slow_bear_only(s: Snapshot) -> tuple[bool, str]:
    r = _rolling(s)
    wide = r.pivot_table(index=["成本", "起點"], columns="策略", values="最大回撤")
    has08 = r.groupby(["成本", "起點"])["含 2008"].first()
    gain = wide["動能＋絕對動能"] - wide["動能 12-1 前 3"]  # 正數 = 回撤較淺
    with08, without08 = gain[has08], gain[~has08]
    ok = (with08 > 0.05).all() and (without08.abs() <= 0.01).all()
    n08 = has08.groupby(level="起點").first()
    return bool(ok), (f"含 2008 的 {int(n08.sum())} 個起點 × {r['成本'].nunique()} 種成本情境：最大回撤改善 "
                      f"{_pp(with08.min(), with08.max())}；"
                      f"其餘 {int((~n08).sum())} 個起點 × {r['成本'].nunique()} 種成本情境：差距 "
                      f"{_pp(without08.min(), without08.max(), True)}")


def rebalancing_method_matters_little(s: Snapshot) -> tuple[bool, str]:
    sens = s.table("robustness_6040.csv")
    spread = sens.groupby(["成本", "期間", "IEF 預扣稅"])["Sharpe"].agg(lambda x: x.max() - x.min())
    return bool(spread.max() <= 0.06), (f"7 種 60/40 再平衡方式的 Sharpe 最大差距：{spread.min():.3f}～{spread.max():.3f}"
                                        f"（{len(spread)} 種情境：成本 × 期間 × IEF 預扣稅）")


# ---------- 運氣 ----------

def sharpe_vs_spy_insignificant(s: Snapshot) -> tuple[bool, str]:
    worst = 0.0
    for years in (10, 20):
        for currency in ("USD", "TWD"):
            worst = max(worst, s.summary(years, currency)["Sharpe 差 z"].abs().max())
    return bool(worst < 2), f"所有策略與 SPY 的 Sharpe 差異檢定 |z| 最大 {worst:.2f}（4 張表：10／20 年 × 美元／新台幣）"


def parameters_indistinguishable(s: Snapshot) -> tuple[bool, str]:
    t = s.table("robustness_tests.csv")
    memmel = t[~t["檢定"].str.contains("Spearman")]
    rho = t[t["檢定"].str.contains("Spearman")]["z"]
    ok = (memmel["z"].abs() < 2).all() and (rho < 0.5).all()
    return bool(ok), (f"參數組合之間的 Memmel |z| 最大 {memmel['z'].abs().max():.2f}；"
                      f"樣本內外排名相關 {_num(rho.min(), 2, True)}～{_num(rho.max(), 2, True)}")


def momentum_vs_equal_not_robust(s: Snapshot) -> tuple[bool, str]:
    r = _rolling(s)
    wide = r.pivot_table(index=["成本", "起點"], columns="策略", values="Sharpe")
    has08 = r.groupby(["成本", "起點"])["含 2008"].first()
    lead = wide["動能 12-1 前 3"] - wide["9 檔等權重"]
    wins = lead > 0.05  # 領先超過 0.05 才算「贏」；更小的差距視為持平
    grid = s.table("robustness_grid.csv")
    oos = grid["樣本外 勝等權重"].mean()
    t_max = max(s.table(f"summary_momentum_vs_equal_{y}y_{c}.csv", index_col=0)["alpha t"].abs().max()
                for y in (10, 20) for c in ("USD", "TWD"))
    ok = (~wins | has08).all() and oos <= 0.10 and t_max < 2
    win_starts = sorted(wins[wins].index.get_level_values("起點").unique())
    n_cost = r["成本"].nunique()
    return bool(ok), (f"動能 Sharpe 領先等權重超過 0.05 的情況共 {int(wins.sum())} 種 = "
                      f"{len(win_starts)} 個起點（{_join(win_starts, ' 年')}）× {n_cost} 種成本情境；"
                      f"這些起點的期間是否都含 2008 年：{_yes((~wins | has08).all())}；"
                      f"不含 2008 年的起點最多領先 {_num(lead[~has08].max(), 3, True)}；"
                      f"樣本外贏過等權重的參數組合 {_pct(oos, 0)}（共 {len(grid)} 組：72 組參數 × {grid['成本'].nunique()} 種成本情境）；"
                      f"相對等權重的 alpha |t| 最大 {t_max:.2f}")


def qqq_alpha_only_hindsight(s: Snapshot) -> tuple[bool, str]:
    """美元表 |alpha t| >= 2 的只有 QQQ；新台幣表若有其他策略顯著，同一策略在美元表必須不顯著
    （代表顯著性取決於計價幣別與無風險利率，不是穩定的超額報酬）。"""
    sig = {(y, c): {n for n, t in s.summary(y, c)["alpha t"].items() if abs(t) >= 2} for y in (10, 20) for c in ("USD", "TWD")}
    usd_only_qqq = all("QQQ" in n for y in (10, 20) for n in sig[(y, "USD")])
    twd_others = [(y, n) for y in (10, 20) for n in sig[(y, "TWD")] if "QQQ" not in n]
    others_fade_in_usd = all(n not in sig[(y, "USD")] for y, n in twd_others)
    usd_text = "、".join(f"{y} 年 {n}" for y in (10, 20) for n in sorted(sig[(y, "USD")])) or "（無）"
    twd_text = "、".join(f"{y} 年 {n}" for y, n in twd_others) or "（無）"
    return bool(usd_only_qqq and others_fade_in_usd), (f"美元表 |alpha t| ≥ 2：{usd_text}；"
                                                       f"新台幣表另外顯著（美元表不顯著）：{twd_text}")


# ---------- 觀察 ----------

def twd_drawdown_usually_shallower(s: Snapshot) -> tuple[bool, str]:
    r = _rolling(s)
    x = r[(r["策略"] == "SPY 買進持有") & (r["成本"] == "mainstream")]
    diff = x["最大回撤（新台幣）"] - x["最大回撤"]  # 正數 = 新台幣回撤較淺
    shallower = int((diff > 0).sum())
    material_years = x.loc[diff > 0.01, "起點"]
    ok = shallower >= len(x) - 2 and shallower < len(x) and (material_years <= 2009).all()
    return bool(ok), (f"SPY 新台幣回撤較淺的起點：{shallower} 個（共 {len(x)} 個起點，主流成本）；"
                      f"差距超過 1 個百分點的起點：{_join(material_years.tolist(), ' 年')}；"
                      f"新台幣 − 美元的差距 {_pp(diff.min(), diff.max(), True)}（正數 = 新台幣較淺）")


def depends_on_gld(s: Snapshot) -> tuple[bool, str]:
    loo = s.table("robustness_leave_one_out.csv", index_col=0)
    gap = loo["動能−等權重"].drop("（全部 9 檔）")
    flips = gap[gap < 0].index.tolist()
    return bool(flips == ["GLD"]), (f"拿掉後動能 Sharpe 低於等權重的標的：{_join(flips)}（共試了 {len(gap)} 檔）；"
                                    f"拿掉 GLD 時動能 − 等權重 = {_num(gap['GLD'], 3, True)}")


CLAIMS = [
    Claim("tax", "穩健", "被動投資的主要成本是股息預扣稅", passive_cost_is_tax),
    Claim("momentum-cost", "穩健", "動能策略的換手率與成本一定高很多", momentum_costs_more),
    Claim("abs-momentum", "穩健", "絕對動能只在緩慢的空頭（2008 型）降低回撤", absolute_momentum_slow_bear_only),
    Claim("rebalance", "穩健", "60/40 用哪種方式再平衡，影響很小", rebalancing_method_matters_little),
    Claim("sharpe-vs-spy", "運氣", "各策略和 SPY 的風險調整後報酬差異", sharpe_vs_spy_insignificant),
    Claim("parameters", "運氣", "動能的「最佳參數」", parameters_indistinguishable),
    Claim("momentum-vs-equal", "運氣", "動能是否勝過單純的等權重分散", momentum_vs_equal_not_robust),
    Claim("qqq", "運氣", "QQQ 的超額報酬", qqq_alpha_only_hindsight),
    Claim("fx-cushion", "觀察", "新台幣計價的回撤通常略淺", twd_drawdown_usually_shallower),
    Claim("gld", "觀察", "動能的表現和 GLD 有關", depends_on_gld),
]


def check_all(snapshot: Snapshot) -> list[Result]:
    out = []
    for claim in CLAIMS:
        try:
            passed, detail = claim.check(snapshot)
        except Exception as exc:  # 資料缺欄位等：視為不成立，並顯示原因
            passed, detail = False, f"檢查失敗：{exc}"
        out.append(Result(claim, passed, detail))
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="檢查研究結論在某個版本的資料下是否仍成立")
    parser.add_argument("version", nargs="?", default=None, help="預設為 results/CURRENT")
    args = parser.parse_args(argv)
    snap = load(args.version)
    results = check_all(snap)
    print(f"版本 {snap.version}（資料截至 {snap.manifest['data']['prices_end']}）")
    for r in results:
        print(f"  [{'通過' if r.passed else '不成立'}] {KINDS[r.claim.kind]}｜{r.claim.title}（{r.claim.id}）：{r.detail}")
    if not all(r.passed for r in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
