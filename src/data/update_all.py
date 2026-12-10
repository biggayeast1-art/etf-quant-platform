"""一次更新所有資料：清單內每檔 ETF 的價格 + USD/TWD 匯率。

執行方式（在專案根目錄）：
    .venv\\Scripts\\python -m src.data.update_all

設計：
    - 價格沿用 screener.universe.download_all()：逐檔下載，單檔失敗不中斷。
    - 匯率沿用 fx.get_fx(refresh=True)。
    - 任何一項失敗，最後都會列出來，並以非 0 的結束碼離開，方便日後排程時判斷成功與否。
    - 網站若正在執行，更新後請按頁面上的「重新讀取資料」，否則會繼續顯示快取的舊結果。
"""

from __future__ import annotations

import sys

import pandas as pd

from src.data.fx import get_fx
from src.data.rates import get_cp, get_dtb3
from src.screener.universe import download_all


def update_all() -> list[str]:
    """下載全部資料，回傳失敗訊息清單（空清單代表全部成功）。"""
    errors = []

    print("下載 ETF 價格…")
    summary = download_all()
    for ticker, row in summary.iterrows():
        if pd.notna(row["error"]):  # 不能用 if row["error"]：空值 NaN 會被當成 True
            errors.append(f"{ticker} 價格：{row['error']}")
        else:
            print(f"  {ticker:<5} {row['n_days']:>5} 筆  資料到 {row['last_date']:%Y-%m-%d}")

    print("下載匯率…")
    try:
        fx = get_fx(refresh=True)
        print(f"  USD/TWD {len(fx)} 筆  資料到 {fx.index[-1]:%Y-%m-%d}（FRED 每週更新，通常落後 1～2 週）")
    except Exception as exc:
        errors.append(f"匯率：{exc}")

    print("下載無風險利率（DTB3）…")
    try:
        rate = get_dtb3(refresh=True)
        print(f"  DTB3 {len(rate)} 筆  資料到 {rate.index[-1]:%Y-%m-%d}")
    except Exception as exc:
        errors.append(f"DTB3：{exc}")

    print("下載新台幣無風險利率（央行商業本票 31～90 天）…")
    try:
        cp = get_cp(refresh=True)
        print(f"  商業本票 {len(cp)} 個月  資料到 {cp.index[-1]:%Y-%m}")
    except Exception as exc:
        errors.append(f"商業本票利率：{exc}")

    return errors


def main() -> None:
    errors = update_all()
    if errors:
        print(f"\n完成，但有 {len(errors)} 項失敗：")
        for message in errors:
            print(f"  - {message}")
        sys.exit(1)
    print("\n全部更新完成。網站若正在執行，請按頁面上的「重新讀取資料」。")


if __name__ == "__main__":
    main()
