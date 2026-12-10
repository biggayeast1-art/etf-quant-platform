"""台灣掛牌 ETF 的每日淨值（NAV）：從元大投信官網下載（3-2：拆解 00646 的「淨值報酬」與「溢折價」）。

來源：元大投信 ETF 網站「歷史淨值走勢」頁（https://www.yuantaetfs.com/tradeInfo/comparison/00646/NAVhistory），
頁面本身向下面的公開 API 取資料（不需登入）；這裡用同一個 API，逐年下載。
    欄位：nav = 每單位淨值（結算後）、price = 收盤市價、units = 在外流通單位數。
    淨值與市價都只到小數 2 位（官網 NAV_DEC = 2），2015 年價格約 20 元時，捨入誤差約 ±0.025%。
    官網的「折溢價」= 收盤市價 ÷ 同日淨值 − 1。

    .venv\\Scripts\\python -m src.data.nav            下載 00646 並存到 data/nav/00646.csv
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DIR = PROJECT_ROOT / "data" / "nav"
API_URL = "https://etfapi.yuantaetfs.com/ectranslation/api/trans"


def parse_nav(records: list[dict]) -> pd.DataFrame:
    """API 回傳的紀錄 → 依日期排序的 DataFrame（不連網路，可用假資料測試）。"""
    rows = [
        {"date": pd.Timestamp(r["UPDATE_T"][:10]), "nav": float(r["NOW_NAV"]), "price": float(r["NOW_PRICE"]),
         "units": float(r["OS_UNIT"])}
        for r in records
    ]
    if not rows:
        raise ValueError("沒有任何淨值資料")
    df = pd.DataFrame(rows).drop_duplicates("date", keep="last").set_index("date").sort_index()
    if (df[["nav", "price"]] <= 0).any().any():
        raise ValueError("淨值或市價出現小於等於 0 的值")
    return df


def fetch_nav(ticker: str = "00646", start_year: int = 2015, end_year: int | None = None) -> pd.DataFrame:
    end_year = end_year or pd.Timestamp.today().year
    records: list[dict] = []
    for year in range(start_year, end_year + 1):
        params = {
            "APIType": "ETFBackstage", "CompanyName": "YUANTAFUNDS", "FuncId": "ETFNAV/GetFluctuateValue",
            "PageName": f"/tradeInfo/comparison/{ticker}/NAVhistory", "DeviceId": str(uuid.uuid4()),
            "AppName": "ETF", "Device": "4", "Platform": "ETF",
            "stk_cd": ticker, "SDATE": f"{year}0101", "EDATE": f"{year}1231",
        }
        url = f"{API_URL}?{urllib.parse.urlencode(params)}"  # 只用標準函式庫，不增加依賴
        with urllib.request.urlopen(url, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8"))  # {"ResultCode": 0, "ResultMsg": "", "Data": [...]}
        if body.get("ResultCode") != 0:
            raise RuntimeError(f"元大 API 回傳錯誤（{year}）：{body.get('ResultMsg')}")
        records.extend(body.get("Data") or [])
    return parse_nav(records)


def get_nav(ticker: str = "00646", data_dir: Path = DEFAULT_DIR, refresh: bool = False) -> pd.DataFrame:
    path = Path(data_dir) / f"{ticker}.csv"
    if path.exists() and not refresh:
        return pd.read_csv(path, index_col="date", parse_dates=["date"])
    df = fetch_nav(ticker)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path)
    return df


def main() -> None:
    df = get_nav(refresh=True)
    print(f"00646 淨值：{len(df)} 筆，{df.index[0].date()} ～ {df.index[-1].date()}")


if __name__ == "__main__":
    main()
