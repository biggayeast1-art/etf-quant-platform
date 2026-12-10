"""投資規劃頁（3-3）的資料整理：結果範圍、途徑差距 vs 起點差距、依投入金額選途徑。不含 Streamlit，方便測試。

資料全部來自 results/ranges、results/amounts、results/routes（各自有 manifest.json，進 Git），
網頁上不重跑回測，部署時不需要 data/。顯示用的字串在這裡組好，頁面只負責排版（3-4 換外觀時不必動計算）。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"
ROUTE_LABELS = {"route1": "途徑 1：複委託 VOO", "route2": "途徑 2：台股 00646", "route3": "途徑 3：IBKR CSPX"}
MODE_LABELS = {"dca": "定期定額每月 NT$1 萬", "lump": "單筆 NT$100 萬"}
ESTATE_THRESHOLD_USD = 60_000

# 頁面必備說明（PLAN 3-3）：每一項都要出現在頁面上，測試會檢查
REQUIRED_NOTES = [
    "歷史起點互相重疊、不是獨立樣本：起點數很多，但不重疊的期間只有「獨立期間」那麼多段。",
    "範圍是過去發生過的結果，不代表未來的機率。",
    "本頁僅供學習與研究，不構成投資建議。",
    "成本與稅率是今天的假設，套用在過去；數字為名目新台幣（未扣除通膨）。",
    "2010 年以前（途徑 1）與 2015 年以前（途徑 2、3）沒有實際資料，結果範圍三條途徑都用 SPY 推估的代理序列；"
    "推估誤差見「資料與假設」。",
]
FLAT_CURVE_NOTE = (
    "損益兩平點只能當成大概的範圍，不是精確門檻：途徑 3 和途徑 1 的差距在兩平點附近變化很慢，"
    "差距只要有 0.05 個百分點的誤差（匯率時點、報酬路徑），兩平金額就可能差一倍。"
)
SHORT_XIRR_NOTE = (
    "短年期以期末財富為主：定期定額的錢平均只投入一半的時間（1 年期約半年），換算成年化報酬會把漲跌放大，"
    "所以年化報酬（XIRR）放在次要位置。"
)
ONE_YEAR_ROUTE_NOTE = (
    "1 年期不要拿來比較途徑：途徑 1、3 在入金當天就換成美元、隔天才買，多承受一天的匯率變動"
    "（例如 2025-05-02 新台幣一天升值 4%），途徑 2 沒有這一天；這是時點造成的雜訊，長期會互相抵銷。"
)


@dataclass
class Planning:
    summary: pd.DataFrame  # results/ranges/ranges_summary.csv
    gaps: pd.DataFrame  # results/ranges/ranges_route_gaps.csv
    amounts: dict[float, pd.DataFrame]  # 途徑 1 稅率 → results/amounts/routes_amounts_tax{30,15}.csv
    breakeven: pd.DataFrame
    horizon: pd.DataFrame
    proxy_check: pd.DataFrame
    proxy_backtest: pd.DataFrame
    manifests: dict[str, dict]


def _read(folder: Path, name: str, **kwargs) -> pd.DataFrame:
    file = folder / name
    if not file.exists():
        raise FileNotFoundError(f"找不到 {file}：請先執行對應報告的 --publish（見 docs/USAGE.md）")
    return pd.read_csv(file, encoding="utf-8-sig", **kwargs)


def load_planning(results_dir: Path = RESULTS_DIR) -> Planning:
    ranges, amounts, routes = (results_dir / n for n in ("ranges", "amounts", "routes"))
    dates = ["worst_start", "middle_start", "best_start"]
    manifests = {}
    for n in ("ranges", "amounts", "routes"):
        file = results_dir / n / "manifest.json"
        if not file.exists():
            raise FileNotFoundError(f"找不到 {file}：請先執行對應報告的 --publish（見 docs/USAGE.md）")
        manifests[n] = json.loads(file.read_text(encoding="utf-8"))
    return Planning(
        summary=_read(ranges, "ranges_summary.csv", parse_dates=dates),
        gaps=_read(ranges, "ranges_route_gaps.csv"),
        amounts={0.30: _read(amounts, "routes_amounts_tax30.csv"), 0.15: _read(amounts, "routes_amounts_tax15.csv")},
        breakeven=_read(amounts, "routes_amounts_breakeven.csv"),
        horizon=_read(amounts, "routes_amounts_horizon.csv"),
        proxy_check=_read(routes, "routes_proxy_check.csv"),
        proxy_backtest=_read(routes, "routes_proxy_backtest.csv"),
        manifests=manifests,
    )


def data_note(p: Planning) -> str:
    r, a = p.manifests["ranges"], p.manifests["amounts"]
    return (f"結果範圍：起點 {r['first_start']} ～ 最後一個期間結束 {r['last_end']}（commit {r['git_commit']}）；"
            f"依金額選途徑：{a['start']} ～ {a['end']} 實際價格（commit {a['git_commit']}）。"
            "數字預先算好存在 results/，網頁上不重跑。")


# ---------- 格式 ----------
def wan(v: float) -> str:
    """新台幣金額 → 「12.7 萬」。"""
    return "" if pd.isna(v) else f"{v / 10_000:,.1f} 萬"


def pct(v: float) -> str:
    return "" if pd.isna(v) else f"{v * 100:.1f}%"


def pp(v: float) -> str:
    return "" if pd.isna(v) else f"{v:+.2f}"


def amount_text(v: float) -> str:
    """兩平金額：0 = 試算的最小金額就已勝出、inf = 不會勝出（見 BREAKEVEN_NOTE）。"""
    if v == 0:
        return "最小金額就勝出"
    if math.isinf(v):
        return "不會勝出"
    return f"NT${v / 10_000:,.1f} 萬"


def range_text(values) -> str:
    """幾種方法的兩平金額 → 範圍文字。全部不會勝出／全部最小就勝出時直接說；混合時說明。"""
    v = [float(x) for x in values if not pd.isna(x)]
    if not v:
        return ""
    if all(math.isinf(x) for x in v):
        return "不會勝出"
    if all(x == 0 for x in v):
        return "最小金額就勝出"
    finite = [x for x in v if 0 < x < math.inf]
    text = f"約 NT${min(finite) / 10_000:,.1f}～{max(finite) / 10_000:,.1f} 萬" if finite else ""
    if any(x == 0 for x in v):
        text = (text + "；模擬在試算的最小金額就已勝出") if text else "最小金額就勝出"
    if any(math.isinf(x) for x in v):
        text = (text + "；有的算法不會勝出") if text else "不會勝出"
    return text


BREAKEVEN_NOTE = (
    "「最小金額就勝出」：模擬試算的最小金額（每月 NT$1 萬、單筆 NT$30 萬）就已勝過途徑 1，兩平點在它以下；"
    "「不會勝出」：模擬試算的最大金額（每月 NT$20 萬、單筆 NT$1,000 萬）仍未勝過，公式則是途徑 3 沒有優勢（優勢為負）。"
)


# ---------- 結果範圍 ----------
def _rows(summary: pd.DataFrame, mode: str, route: str, shown: bool) -> pd.DataFrame:
    s = summary[(summary["mode"] == mode) & (summary["route"] == route) & (summary["percentiles_shown"] == shown)]
    return s.sort_values("years")


def short_range_table(summary: pd.DataFrame, mode: str, route: str = "route1") -> pd.DataFrame:
    """1、3、5 年（獨立期間 >= 5）：投入 → 期末財富的壞／中／好（第 10／50／90 百分位數），與期末低於投入的比例。"""
    rows = []
    for _, r in _rows(summary, mode, route, True).iterrows():
        rows.append({
            "投資年數": f"{r['years']} 年", "投入": wan(r["invested"]),
            "壞（第 10 百分位）": wan(r["p10_wealth"]), "中（第 50 百分位）": wan(r["p50_wealth"]),
            "好（第 90 百分位）": wan(r["p90_wealth"]), "期末低於投入的起點": f"{r['share_loss']:.0%}",
            "起點數": int(r["starts"]), "獨立期間（段）": f"{r['independent']:.1f}",
        })
    return pd.DataFrame(rows)


def short_range_xirr(summary: pd.DataFrame, mode: str, route: str = "route1") -> pd.DataFrame:
    """次要：同一批起點的年化報酬（XIRR），含最差、最好的起點日期。"""
    rows = []
    for _, r in _rows(summary, mode, route, True).iterrows():
        rows.append({
            "投資年數": f"{r['years']} 年", "壞（第 10 百分位）": pct(r["p10_xirr"]), "中（第 50 百分位）": pct(r["p50_xirr"]),
            "好（第 90 百分位）": pct(r["p90_xirr"]),
            "最差": f"{pct(r['worst_xirr'])}（{r['worst_start'].date()} 起）",
            "最好": f"{pct(r['best_xirr'])}（{r['best_start'].date()} 起）",
        })
    return pd.DataFrame(rows)


def long_range_table(summary: pd.DataFrame, mode: str, route: str = "route1") -> pd.DataFrame:
    """10、15、20 年（獨立期間 < 5）：只列實際的最差／中間／最好結果與起點日期，不顯示分位數。"""
    rows = []
    for _, r in _rows(summary, mode, route, False).iterrows():
        row = {"投資年數": f"{r['years']} 年", "起點數": int(r["starts"]), "獨立期間（段）": f"{r['independent']:.1f}",
               "投入": wan(r["invested"])}
        for key, label in (("worst", "最差"), ("middle", "中間"), ("best", "最好")):
            row[label] = f"{wan(r[f'{key}_wealth'])}（年化 {pct(r[f'{key}_xirr'])}，{r[f'{key}_start'].date()} 起）"
        row["期末低於投入的起點"] = f"{r['share_loss']:.0%}"
        rows.append(row)
    return pd.DataFrame(rows)


def long_range_note(summary: pd.DataFrame, mode: str, route: str = "route1") -> str:
    """最長年數的起點數 vs 獨立期間數（由資料算，不寫死）。"""
    r = _rows(summary, mode, route, False).iloc[-1]
    return (f"例如 {r['years']} 年期有 {int(r['starts'])} 個起點，但資料期間只容得下約 {r['independent']:.1f} 段"
            f"不重疊的 {r['years']} 年：這些結果大多是同一段歷史，不能當成「機率」。"
            "資料從 2000 年開始、一開始就遇到兩次大跌，結果偏悲觀。")


# ---------- 比例：起點差距 vs 途徑差距 ----------
RATIO_ITEMS = {  # 圖例用短名稱；完整定義寫在圖下方的說明
    "start": "起點：最好 − 最差",
    "route3": "途徑 3 − 途徑 1",
    "route2": "途徑 2 − 途徑 1",
}


def ratio_data(gaps: pd.DataFrame, mode: str, min_years: int = 3) -> pd.DataFrame:
    """長表（年數、項目、差距 pp、差距大小 = 絕對值）。1 年期的途徑差距是匯率時點雜訊，不放進來。"""
    g = gaps[(gaps["mode"] == mode) & (gaps["years"] >= min_years)].sort_values("years")
    rows = []
    for _, r in g.iterrows():
        values = {
            "start": r["route1_best_minus_worst"],
            "route3": r["route3_minus_route1_median"],
            "route2": r["route2_minus_route1_median"],
        }
        for key, v in values.items():
            rows.append({"投資年數": f"{int(r['years'])} 年", "years": int(r["years"]), "項目": RATIO_ITEMS[key],
                         "差距（pp）": float(v), "差距大小（pp）": abs(float(v))})
    return pd.DataFrame(rows)


def ratio_table(gaps: pd.DataFrame, mode: str, min_years: int = 3) -> pd.DataFrame:
    """寬表：每個年數一列，起點差距、兩個途徑差距（含同一起點的最小～最大）、倍數。"""
    g = gaps[(gaps["mode"] == mode) & (gaps["years"] >= min_years)].sort_values("years")
    rows = []
    for _, r in g.iterrows():
        route_max = max(abs(r["route3_minus_route1_median"]), abs(r["route2_minus_route1_median"]))
        rows.append({
            "投資年數": f"{int(r['years'])} 年",
            "最好與最差起點的差距": f"{r['route1_best_minus_worst']:.1f}",
            "途徑 3 − 途徑 1": f"{pp(r['route3_minus_route1_median'])}"
                              f"（{pp(r['route3_minus_route1_min'])}～{pp(r['route3_minus_route1_max'])}）",
            "途徑 2 − 途徑 1": f"{pp(r['route2_minus_route1_median'])}"
                              f"（{pp(r['route2_minus_route1_min'])}～{pp(r['route2_minus_route1_max'])}）",
            "起點差距 ÷ 最大的途徑差距": f"{r['route1_best_minus_worst'] / route_max:.0f} 倍",
        })
    return pd.DataFrame(rows)


def ratio_message(gaps: pd.DataFrame, mode: str, min_years: int = 10) -> str:
    """一句話：10 年以上，起點的影響 vs 途徑的影響（數字由資料算，不寫死）。"""
    g = gaps[(gaps["mode"] == mode) & (gaps["years"] >= min_years)]
    route = g[["route3_minus_route1_median", "route2_minus_route1_median"]].abs().max().max()
    start_lo, start_hi = g["route1_best_minus_worst"].min(), g["route1_best_minus_worst"].max()
    return (f"投資 {min_years} 年以上：途徑之間的差距（同一起點的中位數）每年最多約 {route:.1f} 個百分點；"
            f"同一年數裡最好與最差的起點卻相差 {start_lo:.1f}～{start_hi:.1f} 個百分點。"
            "持續投資、投資多久，影響遠大於選哪一條途徑。")


# ---------- 依投入金額選途徑 ----------
TIE_PP = 0.1  # 最高與第二高的年化報酬相差小於這個數（個百分點）就不判勝負


def winner(xirrs: dict[str, float], tie_pp: float = TIE_PP) -> str:
    """{途徑: XIRR} → 勝出的途徑；第一名與第二名相差小於 tie_pp 個百分點時回傳「差不多」。"""
    ranked = sorted(xirrs.items(), key=lambda kv: kv[1], reverse=True)
    if (ranked[0][1] - ranked[1][1]) * 100 < tie_pp:
        return "差不多"
    return ranked[0][0]


def tie_note(gaps: pd.DataFrame, tie_pp: float = TIE_PP) -> str:
    """「差不多」門檻的說明：引用 1 年期（單筆）途徑 3 − 途徑 1 在不同起點之間的範圍（匯率時點雜訊）。"""
    g = gaps[(gaps["years"] == 1) & (gaps["mode"] == "lump")].iloc[0]
    return (f"「勝出」：最高與第二高的年化報酬相差不到 {tie_pp} 個百分點時標「差不多」，不判勝負。"
            f"這個門檻遠小於匯率時點造成的雜訊：同樣單筆投入 1 年，途徑 3 − 途徑 1 在不同起點之間可以從 "
            f"{pp(g['route3_minus_route1_min'])} 到 {pp(g['route3_minus_route1_max'])} 個百分點"
            "（入金當天換匯、隔天才買，多承受一天的匯率變動）；代理序列在重疊期間的誤差也約 ±0.1。"
            "途徑 2 − 途徑 1 穩定在約 −0.5，不受這個門檻影響。")


def amount_table(amounts: pd.DataFrame, mode: str) -> pd.DataFrame:
    a = amounts[amounts["mode"] == mode].sort_values("amount")
    winners = [winner({"途徑 1": r["途徑 1 XIRR"], "途徑 2": r["途徑 2 XIRR"], "途徑 3": r["途徑 3 XIRR"]})
               for _, r in a.iterrows()]
    return pd.DataFrame({
        "金額": a["amount"].map(lambda v: f"NT${v / 10_000:,.0f} 萬"),
        "途徑 1": a["途徑 1 XIRR"].map(pct), "途徑 2": a["途徑 2 XIRR"].map(pct), "途徑 3": a["途徑 3 XIRR"].map(pct),
        "途徑 3 匯款間隔": a["途徑 3 匯款間隔（月）"].map(lambda k: f"每 {int(k)} 個月" if mode == "dca" else "一次"),
        "途徑 3 − 途徑 1（pp）": a["途徑 3 − 途徑 1（pp）"].map(pp),
        "途徑 2 − 途徑 1（pp）": a["途徑 2 − 途徑 1（pp）"].map(pp),
        "勝出": winners,
        "途徑 1 超過 6 萬美元": a["途徑 1 超過 6 萬美元"].fillna("未超過"),
    }).reset_index(drop=True)


BREAKEVEN_METHODS = ("模擬", "公式（實現優勢）", "公式（期間殖利率）")


def period_label(manifest: dict) -> str:
    """兩平點表格的適用範圍：只代表這段期間與這段期間的殖利率，不是一般門檻。"""
    return f"僅限 {manifest['start'][:4]}～{manifest['end'][:4]}、殖利率 {manifest['period_dividend_yield']:.2%}"


def breakeven_table(breakeven: pd.DataFrame, label: str = "") -> pd.DataFrame:
    """匯款費 × 途徑 1 股息稅：每月、單筆的兩平金額範圍（模擬與兩種公式的最小～最大）。
    label：適用範圍（period_label），寫進欄名，表格被單獨截圖時也看得到。"""
    suffix = f"（{label}）" if label else ""
    rows = []
    for _, r in breakeven.sort_values(["途徑 1 股息稅", "匯款費"], ascending=[False, True]).iterrows():
        row = {"途徑 1 股息稅": f"{r['途徑 1 股息稅']:.0%}", "匯款費": f"NT${r['匯款費']:,.0f}"}
        for kind in ("每月", "單筆"):
            row[f"{kind}投入的兩平點{suffix}"] = range_text([r[f"{kind}・{m}"] for m in BREAKEVEN_METHODS])
        rows.append(row)
    return pd.DataFrame(rows)


YIELD_COLUMNS = ("每月・公式（殖利率 1.0%）", "每月・公式（殖利率 1.5%）", "每月・公式（殖利率 2.0%）")
HORIZON_COLUMNS = ("每月兩平・模擬", "每月兩平・公式（實現優勢）", "每月匯款兩平・模擬")


def breakeven_conclusion(breakeven: pd.DataFrame, horizon: pd.DataFrame, fee: float = 800.0,
                         tax: float = 0.30) -> str:
    """兩平點的結論：把殖利率（1%～2%）與投資年數（5～20 年）的不確定性都納入，給一個寬的範圍。

    範圍 = 殖利率敏感度（公式）與各投資年數（模擬、公式）的兩平點的最小～最大，取整到萬元（下限無條件捨去、
    上限無條件進位），避免看起來很精確。投資年數的結果只有匯款費 800、股息稅 30% 這一組。"""
    row = breakeven[(breakeven["途徑 1 股息稅"] == tax) & (breakeven["匯款費"] == fee)].iloc[0]
    by_yield = [float(row[c]) for c in YIELD_COLUMNS]
    by_years = horizon.sort_values("投資年數")
    values = by_yield + [float(v) for c in HORIZON_COLUMNS for v in by_years[c]]
    finite = [v for v in values if 0 < v < math.inf]
    lo, hi = math.floor(min(finite) / 10_000), math.ceil(max(finite) / 10_000)
    years = by_years["投資年數"].tolist()
    shortest, longest = by_years.iloc[0], by_years.iloc[-1]
    middle = by_years.iloc[len(by_years) // 2]
    typical = [by_yield[1]] + [middle[c] for c in HORIZON_COLUMNS]  # 殖利率 1.5%、中間的投資年數

    def span(r) -> str:
        return range_text([r[c] for c in HORIZON_COLUMNS]).replace("約 ", "")

    text = (f"**結論**：匯款費 NT${fee:,.0f}、途徑 1 股息稅 {tax:.0%} 時，**大約每月數萬元以上，途徑 3 才有優勢**；"
            f"殖利率越高、投資越久，門檻越低。把殖利率（1%～2%）和投資年數（{years[0]}～{years[-1]} 年）的"
            f"不確定性都算進去，門檻從約 NT${lo} 萬到 {hi} 萬不等："
            f"殖利率 1.5%、投資 {middle['投資年數']} 年約 {range_text(typical).replace('約 ', '')}；"
            f"殖利率 2% 約 {amount_text(by_yield[-1])}、投資 {longest['投資年數']} 年約 {span(longest)}；"
            f"殖利率 1% 約 {amount_text(by_yield[0])}、只投資 {shortest['投資年數']} 年約 {span(shortest)}。")
    low_tax = breakeven[breakeven["途徑 1 股息稅"] < tax]
    if len(low_tax) and all(math.isinf(float(v)) for c in low_tax.columns if c.startswith("每月・")
                            for v in low_tax[c]):
        text += f"若途徑 1 股息稅降到 {low_tax['途徑 1 股息稅'].max():.0%}，途徑 3 在任何金額都不會勝出。"
    return text


def yield_table(breakeven: pd.DataFrame, tax: float = 0.30) -> pd.DataFrame:
    """殖利率敏感度（公式）：殖利率越低，少扣的股息稅越少，兩平點越高。"""
    b = breakeven[breakeven["途徑 1 股息稅"] == tax].sort_values("匯款費")
    cols = [c for c in b.columns if c.startswith("每月・公式（殖利率")]
    out = pd.DataFrame({"匯款費": b["匯款費"].map(lambda v: f"NT${v:,.0f}")})
    for c in cols:
        out[c.replace("每月・公式（", "").rstrip("）")] = b[c].map(amount_text).to_numpy()
    return out.reset_index(drop=True)


def horizon_table(horizon: pd.DataFrame) -> pd.DataFrame:
    """投資年數與每月兩平點（代理序列，每個年數只有一段歷史）：以範圍呈現。"""
    cols = ["每月兩平・模擬", "每月兩平・公式（實現優勢）", "每月匯款兩平・模擬"]
    return pd.DataFrame({
        "投資年數": horizon["投資年數"].map(lambda y: f"{y} 年"),
        "期間": horizon["期間"],
        "期間殖利率": horizon["期間殖利率"].map(pct),
        "每月投入的兩平點": [range_text(r[cols]) for _, r in horizon.iterrows()],
    })


# 美國遺產稅的說明（依法條原文，見 docs/ROUTES_VERIFICATION.md 第 3 節）：
# 身故時才課稅（IRC §2101(a)），以身故時位於美國的資產計算（§2103）；6 萬美元是申報門檻（§6018(a)(2)），
# 不是免稅額。稅額 = 累進稅率表（§2001(c)，18%～40%）算出的稅 − 13,000 美元抵免額（§2102(b)(1)）；
# 13,000 美元剛好等於前 6 萬美元的稅，所以實際上只有超過 6 萬美元的部分要繳稅，邊際稅率 26%～40%。
ESTATE_TAX_NOTE = (
    "美國遺產稅在**身故時**才課（不是持有期間）：非美國居民身故時，若位於美國的資產（含美國註冊的 ETF）"
    "超過 6 萬美元，須在 9 個月內申報（Form 706-NA）。6 萬美元是申報門檻、不是免稅額；稅額依 18%～40% 的"
    "累進稅率計算後扣除 13,000 美元抵免額，效果相當於前 6 萬美元不課稅，超過的部分邊際稅率 26%～40%。"
    "台灣與美國沒有遺產稅協定。"
)


def estate_warning_text(amounts: pd.DataFrame) -> str:
    """一個提醒框的內容（沒有任何金額超過時回傳空字串）。"""
    items = estate_warnings(amounts)
    if not items:
        return ""
    return ("**美國遺產稅提醒（途徑 1）**：以下金額的持有市值會超過 6 萬美元；若在這之後身故，須申報美國遺產稅，"
            "超過 6 萬美元的部分邊際稅率 26%～40%（不放進報酬計算）\n" + "\n".join(f"- {i}" for i in items))


def estate_warnings(amounts: pd.DataFrame) -> list[str]:
    """途徑 1 持有超過 6 萬美元的金額與日期（美國遺產稅風險，不放進報酬）。"""
    out = []
    for _, r in amounts.sort_values(["mode", "amount"]).iterrows():
        d = r["途徑 1 超過 6 萬美元"]
        if isinstance(d, str) and d not in ("", "未超過"):
            kind = "每月" if r["mode"] == "dca" else "單筆"
            out.append(f"{kind} NT${r['amount'] / 10_000:,.0f} 萬：{d} 起持有超過 6 萬美元")
    return out


def proxy_tables(check: pd.DataFrame, backtest: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """代理序列 vs 實際資料（重疊期間）的誤差，給「資料與假設」。"""
    c = pd.DataFrame({
        "比較": check["比較"],
        "重疊期間": check["start"].str[:7] + "～" + check["end"].str[:7],
        "年化差距（pp）": (check["annual_gap"] * 100).map(pp),
        "逐年差距（pp）": [f"{pp(a * 100)}～{pp(b * 100)}" for a, b in zip(check["year_min"], check["year_max"])],
        "追蹤誤差（月，年化）": check["tracking_error"].map(pct),
    })
    b = pd.DataFrame({
        "方案": backtest["方案"], "途徑": backtest["途徑"],
        "實際": backtest["XIRR（實際）"].map(pct), "代理": backtest["XIRR（代理）"].map(pct),
        "代理 − 實際（pp）": backtest["代理 − 實際（pp）"].map(pp),
    })
    return c, b
