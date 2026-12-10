"""美元無風險利率：FRED DTB3（3 個月期美國國庫券，次級市場）。

用途：計算美元 Sharpe、Sortino、alpha 的超額報酬。資料從 FRED 免費下載，不需要 API 金鑰（同 fx.py）。

DTB3 的單位是「年化銀行貼現率（discount basis）」，百分比，一年以 360 天計，不能直接當報酬率用。
換算步驟：
    1. 貼現率 d（例如 5% → 0.05）：91 天期國庫券價格 P = 1 − d × 91 / 360
       （面額 1，買進價 P，91 天後拿回 1）
    2. 持有 91 天的報酬 = 1/P − 1；換成有效年利率（每年複利一次、一年 365 天）：
       r_eff = (1/P) ^ (365/91) − 1
       例：d = 5% → P = 0.987361 → 1/P = 1.012801 → r_eff = 5.2341%（比貼現率高：貼現率以面額為分母、一年只算 360 天）
    3. 每段報酬期間（前一個交易日 → 這個交易日）的無風險報酬，用「日曆天」累計：
       rf = (1 + r_eff) ^ (間隔日曆天數 / 365) − 1
       週一的報酬涵蓋週末 3 天，無風險報酬也算 3 天；一整年加起來剛好是 r_eff。
       利率用「前一個交易日當天或之前最近一筆」：期間開始時就已知道的利率（FRED 假日沒有資料）。

新台幣沒有對應的資料，用參數（年化有效利率，預設 0），同樣依日曆天換算（constant_rf）。

執行方式（在專案根目錄）：
    .venv\\Scripts\\python -m src.data.rates
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "rates"
FRED_SERIES = "DTB3"
FRED_URL = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={FRED_SERIES}"
FILE_NAME = "DTB3.csv"
BILL_DAYS = 91
MAX_STALE_DAYS = 10
VALID_RANGE = (-1.0, 25.0)  # 百分比；DTB3 歷史在 0～17% 之間


def clean_dtb3(raw: pd.DataFrame) -> pd.Series:
    """FRED 原始 CSV → 以日期為索引的貼現率（百分比）。假日的空值（"."）丟掉。"""
    if "observation_date" not in raw.columns or FRED_SERIES not in raw.columns:
        raise ValueError(f"資料缺少必要欄位，應有 observation_date 與 {FRED_SERIES}")
    rate = pd.Series(
        pd.to_numeric(raw[FRED_SERIES], errors="coerce").to_numpy(),
        index=pd.to_datetime(raw["observation_date"]),
        name="dtb3",
    )
    rate.index.name = "date"
    rate = rate.dropna().sort_index()
    rate = rate[~rate.index.duplicated(keep="last")]
    low, high = VALID_RANGE
    bad = rate[(rate < low) | (rate > high)]
    if not bad.empty:
        raise ValueError(f"DTB3 超出合理範圍 {VALID_RANGE}（單位是百分比）：\n{bad.head()}")
    return rate


def fetch_dtb3() -> pd.Series:
    return clean_dtb3(pd.read_csv(FRED_URL))


def save_dtb3(rate: pd.Series, data_dir: Path = DEFAULT_DATA_DIR) -> Path:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / FILE_NAME
    rate.to_csv(path)
    return path


def load_dtb3(data_dir: Path = DEFAULT_DATA_DIR) -> pd.Series:
    df = pd.read_csv(Path(data_dir) / FILE_NAME, index_col="date", parse_dates=["date"])
    return df["dtb3"]


def get_dtb3(data_dir: Path = DEFAULT_DATA_DIR, refresh: bool = False) -> pd.Series:
    """本地有檔案就讀檔，沒有（或 refresh=True）才下載並存檔。"""
    path = Path(data_dir) / FILE_NAME
    if path.exists() and not refresh:
        return load_dtb3(data_dir)
    rate = fetch_dtb3()
    save_dtb3(rate, data_dir)
    return rate


def discount_to_effective(discount_pct: float | pd.Series) -> float | pd.Series:
    """年化貼現率（百分比）→ 有效年利率（小數）。見模組說明第 1、2 步。"""
    d = discount_pct / 100
    price = 1 - d * BILL_DAYS / 360
    return (1 / price) ** (365 / BILL_DAYS) - 1


def period_rf(dates: pd.DatetimeIndex, annual_effective: pd.Series | float) -> pd.Series:
    """每個日期「前一個日期 → 這個日期」的無風險報酬（日曆天累計）。第一個日期沒有期間，為 NaN。

    annual_effective：常數，或以 dates 為索引的有效年利率（每段期間用「期間起點」那天的利率）。
    """
    dates = pd.DatetimeIndex(dates)
    days = np.diff(dates.to_numpy()).astype("timedelta64[D]").astype(float)
    if np.isscalar(annual_effective):
        rate = np.full(len(days), float(annual_effective))
    else:
        rate = pd.Series(annual_effective).reindex(dates).to_numpy(float)[:-1]  # 期間起點的利率
    out = np.full(len(dates), np.nan)
    out[1:] = (1 + rate) ** (days / 365) - 1
    return pd.Series(out, index=dates, name="rf")


def usd_rf(dates: pd.DatetimeIndex, dtb3: pd.Series | None = None) -> pd.Series:
    """美元無風險報酬（DTB3）。每段期間用起點當天或之前最近一筆利率，超過 10 個日曆天沒有資料就報錯。"""
    from src.data.fx import align_fx_to_dates  # 同一個「只往過去找」的對齊函式

    dtb3 = get_dtb3() if dtb3 is None else dtb3
    aligned = align_fx_to_dates(dtb3.rename("usd_twd"), pd.DatetimeIndex(dates), max_stale_days=MAX_STALE_DAYS)
    rate = aligned["usd_twd"]
    starts = rate.iloc[:-1]  # 只有期間起點需要利率
    if starts.isna().any():
        missing = starts[starts.isna()].index
        raise ValueError(f"DTB3 在這些日期前 {MAX_STALE_DAYS} 天內沒有資料，請先更新：{list(missing[:5])}")
    return period_rf(dates, discount_to_effective(rate))


def constant_rf(dates: pd.DatetimeIndex, annual_effective: float = 0.0) -> pd.Series:
    """固定年利率（新台幣用；預設 0）。"""
    return period_rf(dates, annual_effective)


def main() -> None:
    rate = get_dtb3(refresh=True)
    print(f"DTB3 {len(rate)} 筆，{rate.index[0]:%Y-%m-%d} ~ {rate.index[-1]:%Y-%m-%d}，最新 {rate.iloc[-1]:.2f}%"
          f"（有效年利率 {discount_to_effective(rate.iloc[-1]):.3%}）")


if __name__ == "__main__":
    main()
