"""ETF 清單（篩選器的「選股範圍」，英文常稱 universe）。

清單存在 src/screener/etf_list.csv，欄位：ticker, name, category, reason。
放在 src 而不是 data/：清單是人工挑選的設定，要進版本控制；data/ 被 .gitignore 忽略。

編碼：檔案存成 UTF-8 with BOM（utf-8-sig），Excel 直接打開中文不會亂碼。
用 Excel 修改後請選「CSV UTF-8」存檔；若存成 Big5，這裡讀檔會直接報錯，不會讀錯。

執行方式（在專案根目錄）：
    .venv\\Scripts\\python -m src.screener.universe              列出清單
    .venv\\Scripts\\python -m src.screener.universe --download   下載清單內所有 ETF 的價格
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from src.data.prices import get_prices

ETF_LIST_PATH = Path(__file__).resolve().parent / "etf_list.csv"
REQUIRED_COLUMNS = ["ticker", "name", "category", "reason"]


def load_etf_list(path: Path = ETF_LIST_PATH) -> pd.DataFrame:
    """讀取 ETF 清單並檢查格式，回傳以 ticker 為索引的 DataFrame。"""
    df = pd.read_csv(path, encoding="utf-8-sig", dtype=str)

    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"ETF 清單缺少欄位：{missing}")

    # 去掉前後空白；只有空白的格子視為空白（不然 "   " 會變成合格的空字串）
    df = df[REQUIRED_COLUMNS].apply(lambda col: col.str.strip().replace("", pd.NA))
    if df[["ticker", "name", "category"]].isna().any().any():
        raise ValueError("ETF 清單的 ticker、name、category 不可空白")

    df["ticker"] = df["ticker"].str.upper()
    dup = df["ticker"][df["ticker"].duplicated()].tolist()
    if dup:
        raise ValueError(f"ETF 清單有重複代號：{dup}")

    return df.set_index("ticker")


def download_all(path: Path = ETF_LIST_PATH) -> pd.DataFrame:
    """下載清單內所有 ETF 的價格（強制更新），回傳每檔的資料摘要。

    單檔失敗不會中斷其他檔，失敗原因記在 error 欄位。
    """
    rows = []
    for ticker in load_etf_list(path).index:
        try:
            df = get_prices(ticker, refresh=True)
            rows.append({"ticker": ticker, "first_date": df.index[0], "last_date": df.index[-1],
                         "n_days": len(df), "error": None})
        except Exception as exc:  # 網路或代號問題：記下來，繼續下一檔
            rows.append({"ticker": ticker, "first_date": None, "last_date": None,
                         "n_days": 0, "error": str(exc)})
    return pd.DataFrame(rows).set_index("ticker")


def main() -> None:
    parser = argparse.ArgumentParser(description="列出 ETF 清單，或下載清單內所有 ETF 的價格")
    parser.add_argument("--download", action="store_true", help="下載清單內所有 ETF 的價格")
    args = parser.parse_args()

    etfs = load_etf_list()
    if not args.download:
        for category, group in etfs.groupby("category", sort=False):
            print(f"{category}：{'、'.join(group.index)}")
        print(f"共 {len(etfs)} 檔")
        return

    summary = download_all()
    for ticker, row in summary.iterrows():
        if pd.notna(row["error"]):  # 不能用 if row["error"]：空值 NaN 會被當成 True
            print(f"{ticker:<5} 失敗：{row['error']}")
        else:
            print(f"{ticker:<5} {row['n_days']:>5} 筆  {row['first_date']:%Y-%m-%d} ~ {row['last_date']:%Y-%m-%d}")
    n_fail = int(summary["error"].notna().sum())
    print(f"完成 {len(summary) - n_fail} 檔，失敗 {n_fail} 檔")


if __name__ == "__main__":
    main()
