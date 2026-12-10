"""無風險利率：美元用 FRED DTB3（3 個月期美國國庫券），新台幣用央行的商業本票次級市場利率 31～90 天。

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

新台幣（2-8）：中央銀行「貨幣市場利率」月資料（政府資料開放平臺 dataset 10832），
    欄位「商業本票-次級市場-31-90天(%)」，1987 年 5 月起，每月更新，CSV 免金鑰。
    - 選這個而不是定存：它是市場成交利率、期限約 3 個月，和 DTB3 的定義最接近，新台幣 Sharpe 才和美元站在同一基礎。
    - 注意：商業本票由企業發行，含少量信用風險，利率略高於真正的無風險利率（台灣國庫券不定期發行，
      次級市場 31～91 天只有約 155 個月有資料，無法使用）。所以新台幣 Sharpe／alpha 會略為保守（超額報酬略被低估）。
    - 單位：年化單利（%），一年 365 天。換算：持有 91 天的報酬 = r × 91/365，有效年利率 = (1 + r × 91/365)^(365/91) − 1
      例：r = 1.82% → 91 天報酬 0.4538% → 有效年利率 1.8325%。
    - 時點：月資料是「當月平均」，月底之後才公布 → 第 M 月的每一天都用「第 M−1 月」的平均（延後一個月，不用當時還不知道的資料）。
      央行實際公布可能再晚幾週，延後一個月是近似；缺資料時用「當月之前 3 個月內（M−1～M−3）」最新的一筆，再舊就報錯（請先更新）。
    - 仍保留固定利率（constant_rf），可手動指定。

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

CBC_URL = "https://www.cbc.gov.tw/public/data/OpenData/%E7%B6%93%E7%A0%94%E8%99%95/EG41M01.csv"
CP_COLUMN = "商業本票-次級市場-31-90天(%)"
TWD_FILE_NAME = "TWD_CP_31_90.csv"
TWD_DAY_COUNT = 365
TWD_LAG_MONTHS = 1  # 第 M 月用第 M−1 月的月平均
TWD_MAX_STALE_MONTHS = 3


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


# ---------- 新台幣：商業本票 31～90 天 ----------

def clean_cp(raw: pd.DataFrame) -> pd.Series:
    """央行原始 CSV → 以「月份第一天」為索引的商業本票利率（百分比）。月份格式為 1987M05，缺值為 "-"。"""
    if "月" not in raw.columns or CP_COLUMN not in raw.columns:
        raise ValueError(f"資料缺少必要欄位，應有「月」與「{CP_COLUMN}」")
    months = raw["月"].astype(str).str.strip()
    valid = months.str.fullmatch(r"\d{4}M\d{2}")
    if not valid.all():
        raise ValueError(f"月份格式不是 YYYYMmm：{months[~valid].head().tolist()}")
    index = pd.PeriodIndex([m.replace("M", "-") for m in months], freq="M").to_timestamp()
    rate = pd.Series(pd.to_numeric(raw[CP_COLUMN].astype(str).str.strip(), errors="coerce").to_numpy(), index=index, name="cp_31_90")
    rate.index.name = "month"
    rate = rate.dropna().sort_index()
    if rate.index.duplicated().any():
        raise ValueError("商業本票利率有重複月份")
    low, high = VALID_RANGE
    bad = rate[(rate < low) | (rate > high)]
    if not bad.empty:
        raise ValueError(f"商業本票利率超出合理範圍 {VALID_RANGE}（單位是百分比）：\n{bad.head()}")
    return rate


def fetch_cp() -> pd.Series:
    import io
    import urllib.request

    request = urllib.request.Request(CBC_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        raw = response.read().decode("utf-8-sig")
    return clean_cp(pd.read_csv(io.StringIO(raw), dtype=str))


def save_cp(rate: pd.Series, data_dir: Path = DEFAULT_DATA_DIR) -> Path:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / TWD_FILE_NAME
    rate.to_csv(path)
    return path


def load_cp(data_dir: Path = DEFAULT_DATA_DIR) -> pd.Series:
    df = pd.read_csv(Path(data_dir) / TWD_FILE_NAME, index_col="month", parse_dates=["month"])
    return df["cp_31_90"]


def get_cp(data_dir: Path = DEFAULT_DATA_DIR, refresh: bool = False) -> pd.Series:
    """本地有檔案就讀檔，沒有（或 refresh=True）才下載並存檔。"""
    path = Path(data_dir) / TWD_FILE_NAME
    if path.exists() and not refresh:
        return load_cp(data_dir)
    rate = fetch_cp()
    save_cp(rate, data_dir)
    return rate


def simple_to_effective(simple_pct: float | pd.Series, days: int = BILL_DAYS) -> float | pd.Series:
    """年化單利（百分比，一年 365 天）→ 有效年利率（小數）：(1 + r × days/365)^(365/days) − 1。"""
    r = simple_pct / 100
    return (1 + r * days / TWD_DAY_COUNT) ** (TWD_DAY_COUNT / days) - 1


def twd_rate_known_on(dates: pd.DatetimeIndex, cp: pd.Series) -> pd.Series:
    """每個日期「當時已知」的商業本票利率（百分比）：用前一個月的月平均；缺資料時往前最多沿用 3 個月。"""
    dates = pd.DatetimeIndex(dates)
    wanted = dates.to_period("M") - TWD_LAG_MONTHS
    months = pd.Series(cp.to_numpy(float), index=pd.DatetimeIndex(cp.index).to_period("M")).sort_index()
    pos = months.index.searchsorted(wanted, side="right") - 1  # 不晚於所需月份的最近一筆
    out = np.full(len(dates), np.nan)
    ok = pos >= 0
    got = np.full(len(dates), -1, dtype=int)
    got[ok] = pos[ok]
    for k in np.flatnonzero(ok):
        found = months.index[got[k]]
        if (wanted[k] - found).n <= TWD_MAX_STALE_MONTHS - TWD_LAG_MONTHS:
            out[k] = months.iloc[got[k]]
    return pd.Series(out, index=dates, name="cp_known")


def twd_rf(dates: pd.DatetimeIndex, cp: pd.Series | None = None) -> pd.Series:
    """新台幣無風險報酬（商業本票 31～90 天，延後一個月，依日曆天累計）。"""
    cp = get_cp() if cp is None else cp
    dates = pd.DatetimeIndex(dates)
    rate = twd_rate_known_on(dates, cp)
    starts = rate.iloc[:-1]
    if starts.isna().any():
        missing = starts[starts.isna()].index
        raise ValueError(f"商業本票利率在這些日期沒有 {TWD_MAX_STALE_MONTHS} 個月內的資料，請先更新：{list(missing[:5])}")
    return period_rf(dates, simple_to_effective(rate))


def constant_rf(dates: pd.DatetimeIndex, annual_effective: float = 0.0) -> pd.Series:
    """固定年利率（新台幣用；預設 0）。"""
    return period_rf(dates, annual_effective)


def main() -> None:
    rate = get_dtb3(refresh=True)
    print(f"DTB3 {len(rate)} 筆，{rate.index[0]:%Y-%m-%d} ~ {rate.index[-1]:%Y-%m-%d}，最新 {rate.iloc[-1]:.2f}%"
          f"（有效年利率 {discount_to_effective(rate.iloc[-1]):.3%}）")
    cp = get_cp(refresh=True)
    print(f"商業本票 31～90 天 {len(cp)} 個月，{cp.index[0]:%Y-%m} ~ {cp.index[-1]:%Y-%m}，最新 {cp.iloc[-1]:.2f}%"
          f"（有效年利率 {simple_to_effective(cp.iloc[-1]):.3%}）")


if __name__ == "__main__":
    main()
