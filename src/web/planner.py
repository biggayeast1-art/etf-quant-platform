"""規劃工具（3-4，依 docs/design/planning.dc.html）的數字與句子。不含 Streamlit，方便測試；頁面只負責輸出。

資料：
    - 結果範圍：results/ranges（途徑 1、每月 NT$1 萬、2000 年起每個月一個開始時間）。
      其他金額 = 每月 1 萬的倍數（帳戶總值 ÷ 投入）× 投入金額：3-4 第一輪驗證過，每月 1／5／20 萬的倍數最多差 0.0039 倍。
    - 1～5 年（不重疊的期間 >= 5 段）用第 10／50／90 百分位（壞／中／好）；10 年以上只列實際的最差／中間／最好與開始年月。
    - 途徑比較、遺產稅：results/amounts（2015-12～2026-11 實際價格，各金額的三條途徑）。差距 < 0.1 個百分點寫「差不多」。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from src.web.planning import TIE_PP, winner
from src.web.site import DATA_DISCLAIMER, NOT_ADVICE

BASE_AMOUNT = 10_000.0  # results/ranges 的定期定額金額
ROUTES = ("route1", "route2", "route3")
PICK_BADGE = "試算最佳"  # 卡片標籤：歷史試算的結果，不是推薦
ROUTE_NAMES = {"route1": "複委託買 VOO", "route2": "台股買 00646", "route3": "海外券商買 CSPX"}
ROUTE_DESC = {
    "route1": "在台灣券商下單，最簡單。股息被扣 30%。",
    "route2": "用新台幣買，不用換匯。",
    "route3": "股息只扣 15%，但要自己匯款到國外。",
}
ESTATE_BODY = (
    "直接持有美國 ETF（途徑 1）超過 6 萬美元，身故時超過的部分要繳 26%～40% 的美國遺產稅。"
    "市場表現不同，需要的時間也會不同。"
    "台股 00646 和愛爾蘭註冊的 CSPX 不是美國資產，不受影響。"
    "這不會出現在報酬數字裡，但金額大時可能比每年零點幾個百分點的差距更重要。"
)
PLANNING_FOOTER = (
    DATA_DISCLAIMER.removesuffix("。") + "；金額為名目新台幣，未扣除通膨。" + NOT_ADVICE,
    "2010 年以前（VOO）與 2015 年以前（00646、CSPX）沒有實際資料，以 S&P 500 ETF（SPY）推估",
)


# ---------- 格式 ----------
def wan(v: float, scale: float | None = None) -> str:
    """金額：100 萬以下到小數一位（每月 1 萬、1 年只有 12 萬，取整會看不出差別），以上取整。
    scale：依哪個金額決定位數（差額跟著帳戶總值的位數，「113 萬，比投入少 7 萬」）。"""
    w = v / 10_000
    ref = abs(scale if scale is not None else v) / 10_000
    return f"{w:,.1f} 萬" if ref < 100 else f"{w:,.0f} 萬"


def amount_label(amount: float) -> str:
    return f"{amount / 10_000:,.0f} 萬"


def month_text(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts.year} 年 {ts.month} 月"


def diff_text(wealth: float, invested: float) -> str:
    """和投入的本金比：「比投入多 91 萬」「比投入少 7 萬」。"""
    d = wealth - invested
    text = wan(abs(d), scale=invested)
    if text in ("0.0 萬", "0 萬"):
        return "和投入差不多"
    return f"比投入{'多' if d > 0 else '少'} {text}"


# ---------- ① 結果範圍 ----------
def _route1_dca(summary: pd.DataFrame) -> pd.DataFrame:
    s = summary[(summary["mode"] == "dca") & (summary["route"] == "route1")].sort_values("years")
    if s.empty:
        raise ValueError("results/ranges 沒有途徑 1 定期定額的結果")
    return s.set_index("years")


def horizons(summary: pd.DataFrame) -> list[int]:
    return [int(y) for y in _route1_dca(summary).index]


@dataclass(frozen=True)
class Tile:
    label: str
    value: str
    note: str
    main: bool = False  # 中間那一格用主色


@dataclass(frozen=True)
class RangeView:
    years: int
    amount: float
    invested: float
    percentiles: bool  # True：壞／中／好（第 10／50／90 百分位）；False：實際的最差／中間／最好
    headline: str
    explain: str
    tiles: list[Tile]


def range_view(summary: pd.DataFrame, amount: float, years: int) -> RangeView:
    r = _route1_dca(summary).loc[years]
    scale = amount / BASE_AMOUNT
    invested = float(r["invested"]) * scale
    percentiles = bool(r["percentiles_shown"])
    head = f"每月 {amount_label(amount)}、{years} 年共投入 {wan(invested)}，"
    explain = "總值已包含投入的本金，是全部賣出、換回新台幣後拿到的錢。"
    if percentiles:
        keys = [("p10", "壞：第 10 百分位"), ("p50", "中：第 50 百分位"), ("p90", "好：第 90 百分位")]
        values = [float(r[f"{k}_wealth"]) * scale for k, _ in keys]
        headline = head + f"八成的開始時間，最後帳戶總值落在 {wan(values[0])}～{wan(values[2])}"  # 第 10～90 百分位 = 中間八成
        explain += "壞、中、好是所有開始時間中第 10、50、90 百分位的結果。"
    else:
        keys = [("worst", "最差"), ("middle", "中間"), ("best", "最好")]
        values = [float(r[f"{k}_wealth"]) * scale for k, _ in keys]
        headline = head + f"最後帳戶總值落在 {wan(values[0])}～{wan(values[2])}"
        keys = [(k, f"{label}：{month_text(r[f'{k}_start'])}開始") for k, label in keys]
    tiles = [Tile(label, wan(v), diff_text(v, invested), main=(i == 1)) for i, ((_, label), v) in
             enumerate(zip(keys, values))]
    starts = int(r["starts"])
    losses = round(float(r["share_loss"]) * starts)
    tiles.append(Tile("最後虧錢的比例", f"{losses / starts:.0%}", f"{starts} 個開始時間中有 {losses} 個"))
    return RangeView(years, amount, invested, percentiles, headline, explain, tiles)


@dataclass(frozen=True)
class MultipleRow:
    years: int
    low: float
    mid: float
    high: float
    percentiles: bool
    selected: bool

    @property
    def text(self) -> str:
        return f"{self.low:.2f}／{self.mid:.2f}／{self.high:.2f}"


def multiple_rows(summary: pd.DataFrame, selected_years: int) -> list[MultipleRow]:
    """各年數的倍數（帳戶總值 ÷ 投入）：1～5 年第 10／50／90 百分位，10 年以上實際的最差／中間／最好。"""
    rows = []
    for years, r in _route1_dca(summary).iterrows():
        p = bool(r["percentiles_shown"])
        keys = ("p10", "p50", "p90") if p else ("worst", "middle", "best")
        low, mid, high = (float(r[f"{k}_wealth"]) / float(r["invested"]) for k in keys)
        rows.append(MultipleRow(int(years), low, mid, high, p, int(years) == selected_years))
    return rows


def axis_max(rows: list[MultipleRow], at_least: int = 5) -> int:
    """倍數圖的右端：至少 5 倍（同設計圖），資料超過時取整往上加。"""
    return max(at_least, math.ceil(max(r.high for r in rows)))


def overlap_note(summary: pd.DataFrame) -> str:
    r = _route1_dca(summary).iloc[-1]
    return (f"這是過去發生過的結果，不是未來的機率。開始時間互相重疊：{int(r.name)} 年期有 {int(r['starts'])} 個開始時間，"
            f"但只有約 {r['independent']:.1f} 段不重疊的歷史。資料從 2000 年開始，一開始就遇到兩次大跌，所以數字可能偏低。")


# ---------- ② 用哪種方式買 ----------
@dataclass(frozen=True)
class RouteCard:
    route: str
    title: str
    desc: str
    delta: str
    badge: str  # "試算最佳"、"差不多" 或 ""
    delta_is_gap: bool  # 差距用橘色文字；基準與差不多用一般文字


@dataclass(frozen=True)
class RouteView:
    amount: float
    best: str  # 勝出的途徑，或「差不多」
    headline: str
    body: str
    cards: list[RouteCard]


def _xirrs(amounts: pd.DataFrame, amount: float) -> dict[str, float]:
    a = amounts[(amounts["mode"] == "dca") & (amounts["amount"] == amount)]
    if len(a) != 1:
        raise ValueError(f"results/amounts 沒有每月 {amount:,.0f} 的結果")
    return {k: float(a.iloc[0][f"途徑 {k[-1]} XIRR"]) for k in ROUTES}


def route_view(amounts: pd.DataFrame, amount: float, tie_pp: float = TIE_PP) -> RouteView:
    x = _xirrs(amounts, amount)
    best = winner(x, tie_pp)
    ranked = sorted(x, key=x.get, reverse=True)
    tied = [k for k in ROUTES if (x[ranked[0]] - x[k]) * 100 < tie_pp] if best == "差不多" else []
    spread = (max(x.values()) - min(x.values())) * 100
    label = amount_label(amount)
    rest = f"三種方式每年只差約 {spread:.1f} 個百分點，比上面開始時間造成的差距小得多。"
    if best in ROUTES:  # 只描述歷史試算的結果，不用「建議」「選…就好」這類推薦字眼
        headline = f"每月 {label}：歷史試算中，{ROUTE_NAMES[best]} 的成本最低"
    if best == "route1":
        body = "金額小時，海外券商的匯款費會吃掉它少扣股息稅的好處。不過" + rest
    elif best == "route3":
        body = "金額大時，匯款費的占比變小，少扣股息稅的好處勝過匯款費。不過" + rest
    elif best == "route2":
        body = "不過" + rest
    else:
        names = " 和".join(ROUTE_NAMES[k] for k in tied)  # 名稱都是中文開頭、英文結尾：英文與中文之間才空格
        headline = f"每月 {label}：{names} 差不多"
        body = f"這個金額下，兩者每年相差不到 {tie_pp} 個百分點。" + rest
        if set(tied) == {"route1", "route3"}:
            body = (f"這個金額下，海外券商少扣股息稅的好處和匯款費大致抵銷，和複委託每年相差不到 {tie_pp} 個百分點。"
                    + rest)
    cards = []
    for k in ROUTES:
        d = (x[k] - x["route1"]) * 100
        if k == "route1":
            delta, gap = "基準", False
        elif abs(d) < tie_pp:
            delta, gap = "和途徑 1 差不多", False
        else:
            delta, gap = f"每年{'多' if d > 0 else '少'}約 {abs(d):.1f} 個百分點", True
        if k == "route3":
            delta += f"（每月 {label}時）"
        badge = PICK_BADGE if k == best else ("差不多" if k in tied else "")
        cards.append(RouteCard(k, f"途徑 {k[-1]}｜{ROUTE_NAMES[k]}", ROUTE_DESC[k], delta, badge, gap))
    return RouteView(amount, best, headline, body, cards)


def route_note(amounts_low_tax: pd.DataFrame, fee: float, low_tax: float) -> str:
    """② 下方的說明。最後一句只在資料確認時出現：途徑 1 股息稅降低後，每個金額都是途徑 1 最好。"""
    text = f"匯款費 NT${fee:,.0f} 時，大約每月投入數萬元以上，途徑 3 才划算；股息殖利率越高、投資越久，門檻越低。"
    dca = amounts_low_tax[amounts_low_tax["mode"] == "dca"]
    if len(dca) and all(winner(_xirrs(amounts_low_tax, a)) == "route1" for a in dca["amount"]):
        text += f"若美國股息稅降到 {low_tax:.0%}，途徑 1 在任何金額的成本都最低。"
    return text


# ---------- ③ 遺產稅提醒 ----------
def estate_years(amounts: pd.DataFrame, start: str, amount: float) -> float | None:
    """途徑 1 從第一次投入到持有超過 6 萬美元的年數（results/amounts 的期間）；沒有超過時回傳 None。"""
    a = amounts[(amounts["mode"] == "dca") & (amounts["amount"] == amount)]
    d = a.iloc[0]["途徑 1 超過 6 萬美元"] if len(a) else None
    if not isinstance(d, str) or d in ("", "未超過"):
        return None
    return (pd.Timestamp(d) - pd.Timestamp(start)).days / 365.25


def estate_title(amounts: pd.DataFrame, manifest: dict, amount: float) -> str:
    y = estate_years(amounts, manifest["start"], amount)
    label = amount_label(amount)
    if y is None:
        return f"③ 遺產稅提醒：每月 {label}，在 {manifest['start'][:4]}～{manifest['end'][:4]} 年間沒有超過 6 萬美元"
    start = pd.Timestamp(manifest["start"])
    return f"③ 遺產稅提醒：每月 {label}，以 {start.year} 年 {start.month} 月開始投資計算，約 {y:.1f} 年後超過 6 萬美元"
