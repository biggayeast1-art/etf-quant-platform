"""研究結論頁、穩健性檢查頁的資料整理（不含 Streamlit，方便測試）。

所有資料都來自 results/<版本>/（預先算好、進 Git），網頁上不重跑回測。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from src.research.claims import CLAIMS, KINDS, Result, check_all
from src.research.snapshot import Snapshot

PREFIXED_NAME = "12-1 前3 IEF 重設"
SECTION = re.compile(r"^## \[([\w-]+)\]\s*(.+)$", flags=re.M)
SUMMARY = re.compile(r"^## 一分鐘摘要\s*\n(.*?)(?=^## |\Z)", flags=re.M | re.S)
REPO_URL = "https://github.com/biggayeast1-art/etf-quant-platform"
CODE_PATH = re.compile(r"`((?:src|app|tests)/[\w/.-]+\.py)`")


@dataclass(frozen=True)
class Finding:
    id: str
    kind: str
    title: str
    body: str
    result: Result


def split_findings(text: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """findings.md → (開頭說明, {結論 id: (標題, 內文)})。說明是第一個「## [id]」之前的內容。"""
    matches = list(SECTION.finditer(text))
    intro = text[: matches[0].start()] if matches else text
    intro = SUMMARY.sub("", intro)
    intro = re.sub(r"^## 說明\s*\n", "", intro.strip()).strip()
    sections = {}
    for k, m in enumerate(matches):
        end = matches[k + 1].start() if k + 1 < len(matches) else len(text)
        sections[m.group(1)] = (m.group(2).strip(), text[m.end():end].strip())
    return intro, sections


def one_minute_summary(text: str) -> str | None:
    """findings.md 開頭的「## 一分鐘摘要」：給一般投資人的白話結論；舊版本（v1）沒有這一段。"""
    m = SUMMARY.search(text)
    return m.group(1).strip() if m else None


def repo_link(label: str, path: str, ref: str = "main") -> str:
    """專案內的文件 → GitHub 上的 Markdown 連結（和 link_code_paths 同一種網址）。"""
    return f"[{label}]({REPO_URL}/blob/{ref}/{path})"


def link_code_paths(markdown: str, ref: str = "main") -> str:
    """把 `src/...py` 這類程式路徑改成 GitHub 上對應檔案的連結。"""
    return CODE_PATH.sub(lambda m: f"[`{m.group(1)}`]({REPO_URL}/blob/{ref}/{m.group(1)})", markdown)


def findings(snapshot: Snapshot) -> tuple[str, list[Finding]]:
    """結論文字配上 claims 檢查結果，依 CLAIMS 的順序（確定 → 運氣 → 觀察）。"""
    intro, sections = split_findings(snapshot.findings())
    results = {r.claim.id: r for r in check_all(snapshot)}
    out = []
    for claim in CLAIMS:
        if claim.id not in sections:
            raise ValueError(f"findings.md 缺少結論 [{claim.id}]")
        title, body = sections[claim.id]
        out.append(Finding(claim.id, claim.kind, title, body, results[claim.id]))
    return intro, out


def group_by_kind(items: list[Finding]) -> dict[str, list[Finding]]:
    return {KINDS[k]: [f for f in items if f.kind == k] for k in KINDS}


def data_note(snapshot: Snapshot) -> str:
    d = snapshot.manifest["data"]
    return (f"結論依據的資料：價格截至 {d['prices_end']}、美元利率 {d['dtb3_end']}、新台幣利率 {d['twd_cp_end']}；"
            f"結果版本 {snapshot.version}（{snapshot.manifest['created_at'][:10]} 產生）。資料更新後結論不會自動改變。")


# ---------- 單位淨值圖 ----------

# (欄名, 顏色, 預設顯示)。基準 SPY 灰色；其他三條預設線用藍、橘、深青（DESIGN.md 配色）；
# 勾選加入的線用同樣三色的虛線（CURVE_DASHES），同色的兩條用不同虛線樣式區分。
BLUE, ORANGE, TEAL = "#1F5FA8", "#C46A12", "#0F766E"
CURVE_SERIES = [
    ("買進持有 SPY 100%", "#8C8C8C", True),
    ("每季再平衡 SPY 60%＋IEF 40%", BLUE, True),
    ("9 檔等權重 每月再平衡", ORANGE, True),
    ("動能 12-1 前 3", TEAL, True),
    ("買進持有 QQQ 100%", ORANGE, False),
    ("買進持有 SPY 60%＋IEF 40%", BLUE, False),
    ("門檻再平衡 ±5% SPY 60%＋IEF 40%", BLUE, False),
    ("動能 12-1 前 3＋絕對動能（SHY）", TEAL, False),
]
DASH, DOT = [6, 4], [2, 3]
CURVE_DASHES = {
    "買進持有 QQQ 100%": DASH,
    "買進持有 SPY 60%＋IEF 40%": DASH,
    "門檻再平衡 ±5% SPY 60%＋IEF 40%": DOT,
    "動能 12-1 前 3＋絕對動能（SHY）": DASH,
}
EXTRA_COLORS = [BLUE, ORANGE, TEAL]  # 新版本多出的欄：同樣三色的虛線
HINDSIGHT_SERIES = {"買進持有 QQQ 100%": "買進持有 QQQ 100%（事後挑選的標的）"}


def curve_options(columns) -> tuple[list[str], list[str], dict[str, str]]:
    """(預設顯示的欄, 可勾選開啟的欄, 顏色)。新版本若多了沒列在 CURVE_SERIES 的欄，預設不顯示、給備用色。"""
    known = {name: (color, default) for name, color, default in CURVE_SERIES}
    order = [n for n, _, _ in CURVE_SERIES if n in columns] + [c for c in columns if c not in known]
    extra = iter(EXTRA_COLORS * 3)
    colors = {c: known[c][0] if c in known else next(extra) for c in order}
    defaults = [c for c in order if c in known and known[c][1]]
    return defaults, [c for c in order if c not in defaults], colors


def curve_dashes(shown: list[str]) -> dict[str, list[int]]:
    """勾選的欄 → 線型：預設四條實線，其他（含新版本多出的欄）虛線。鍵用圖例上的名稱（含事後挑選的加註）。"""
    defaults = {n for n, _, d in CURVE_SERIES if d}
    return {HINDSIGHT_SERIES.get(c, c): ([] if c in defaults else CURVE_DASHES.get(c, DASH)) for c in shown}


def selected_curves(wide: pd.DataFrame, shown: list[str], colors: dict[str, str]) -> tuple[pd.DataFrame, dict[str, str]]:
    """只留勾選的欄（依 shown 的順序：預設四條在前），事後挑選的標的在圖例加註。"""
    out = wide[[c for c in shown if c in wide.columns]].rename(columns=HINDSIGHT_SERIES)
    return out, {HINDSIGHT_SERIES.get(c, c): colors[c] for c in shown}


# ---------- 穩健性檢查 ----------

def grid(snapshot: Snapshot, preset: str = "mainstream") -> pd.DataFrame:
    df = snapshot.table("robustness_grid.csv", index_col=0)
    df = df[df["成本"] == preset].copy()
    df["事先固定"] = df.index == PREFIXED_NAME
    return df


def grid_summary(df: pd.DataFrame) -> dict[str, float]:
    s = df["Sharpe"]
    return {
        "組數": len(df), "最差": s.min(), "中位數": s.median(), "最好": s.max(),
        "事先固定": s[PREFIXED_NAME], "事先固定排名": int(df.loc[PREFIXED_NAME, "全期排名"]),
        "贏過等權重比例": df["Sharpe 勝"].mean(), "樣本外贏過等權重比例": df["樣本外 勝等權重"].mean(),
    }


def by_parameter(df: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for col in ("回看", "跳過", "持有", "債券", "重設"):
        for value, g in df.groupby(col):
            rows.append({"參數": col, "取值": str(value), "組數": len(g), "Sharpe 中位數": g["Sharpe"].median(),
                         "贏過等權重比例": g["Sharpe 勝"].mean(), "換手率中位數": g["換手率"].median()})
    return pd.DataFrame(rows)


def rolling(snapshot: Snapshot, preset: str = "mainstream") -> pd.DataFrame:
    r = snapshot.table("robustness_rolling.csv")
    return r[r["成本"] == preset].copy()


def absolute_momentum_table(roll: pd.DataFrame) -> pd.DataFrame:
    wide = roll.pivot(index="起點", columns="策略", values="最大回撤")
    has08 = roll.groupby("起點")["含 2008"].first()
    return pd.DataFrame({
        "動能": wide["動能 12-1 前 3"], "動能＋絕對動能": wide["動能＋絕對動能"],
        "改善（百分點）": (wide["動能＋絕對動能"] - wide["動能 12-1 前 3"]) * 100,
        "SPY": wide["SPY 買進持有"], "含 2008": has08,
    })


def leave_one_out(snapshot: Snapshot) -> pd.DataFrame:
    return snapshot.table("robustness_leave_one_out.csv", index_col=0)


def sensitivity_6040(snapshot: Snapshot) -> pd.DataFrame:
    return snapshot.table("robustness_6040.csv")


def tests_table(snapshot: Snapshot) -> pd.DataFrame:
    return snapshot.table("robustness_tests.csv")
