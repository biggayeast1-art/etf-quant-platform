"""美元兌新台幣（USD/TWD）歷史匯率模組。

匯率方向（全專案統一）：
    usd_twd = 1 美元可以換多少新台幣，例如 32.5 代表 1 USD = 32.5 TWD。
    數字變大 = 美元升值、台幣貶值 → 台灣投資人持有美股，換回台幣時會「多賺」。
    美元資產換算台幣：twd_value = usd_value * usd_twd

資料來源：美國聯準會 H.10 報告的「紐約中午買入匯率」，序列代號 DEXTAUS，
透過 FRED（聖路易聯邦準備銀行的公開資料庫）免費下載，不需要 API 金鑰。

為什麼不用 yfinance 的 TWD=X？
    1. 只回溯到 2004 年，SPY 價格卻有 2000 年起的資料。
    2. 有明顯錯價（例如某天 1 USD = 1.8 TWD），要另外偵測、清理。
    3. 它的日線收盤時間點不明確，可能晚於美股收盤，有前視偏誤的疑慮。
    DEXTAUS 是官方數字、回溯到 1983 年，而且是「紐約中午」的報價，
    在美股收盤（紐約 16:00）前就已知，回測時可以安心使用。

已知限制：
    FRED 每週更新一次，最新資料通常落後 1～2 週。
    回測沒影響；之後做模擬交易、需要「今天」的匯率時，再另外接即時來源。

日期對齊（align_fx_to_dates）：
    美股交易日與匯率資料的日期不一定一致（例如哥倫布日聯準會休假、美股照開）。
    做法是對每個美股交易日，取「當天或之前」最近一筆匯率（向後看，絕不往未來找），
    超過 max_stale_days 天都沒有匯率就留空，避免用太舊的數字。

執行方式（在專案根目錄）：
    python -m src.data.fx
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data" / "fx"
DEFAULT_START = "1990-01-01"

FRED_SERIES = "DEXTAUS"
FRED_URL = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={FRED_SERIES}"
FILE_NAME = "USDTWD.csv"

# 合理範圍檢查：USD/TWD 歷史大約在 24～41 之間，超出 10～60 幾乎一定是資料錯誤
VALID_RANGE = (10.0, 60.0)


def fetch_usdtwd(start: str = DEFAULT_START) -> pd.Series:
    """從 FRED 下載 USD/TWD 日匯率（1 美元 = 多少新台幣），回傳清理後的 Series。"""
    raw = pd.read_csv(FRED_URL)
    fx = clean_fx(raw)
    return fx[fx.index >= pd.Timestamp(start)]


def clean_fx(raw: pd.DataFrame) -> pd.Series:
    """把 FRED 的原始 CSV 整理成以日期為索引、名稱為 usd_twd 的 Series。

    FRED 在假日會留一列空值（CSV 裡是空白或 "."），這裡直接丟掉，
    「假日要用哪天的匯率」交給 align_fx_to_dates 處理。
    """
    if "observation_date" not in raw.columns or FRED_SERIES not in raw.columns:
        raise ValueError(f"資料缺少必要欄位，應有 observation_date 與 {FRED_SERIES}")

    fx = pd.Series(
        pd.to_numeric(raw[FRED_SERIES], errors="coerce").to_numpy(),  # "." 會變成 NaN
        index=pd.to_datetime(raw["observation_date"]),
        name="usd_twd",
    )
    fx.index.name = "date"
    fx = fx.dropna().sort_index()
    fx = fx[~fx.index.duplicated(keep="last")]

    low, high = VALID_RANGE
    bad = fx[(fx < low) | (fx > high)]
    if not bad.empty:
        raise ValueError(f"匯率超出合理範圍 {VALID_RANGE}，可能方向弄反或資料錯誤：\n{bad.head()}")
    return fx


def save_fx(fx: pd.Series, data_dir: Path = DEFAULT_DATA_DIR) -> Path:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / FILE_NAME
    fx.to_csv(path)
    return path


def load_fx(data_dir: Path = DEFAULT_DATA_DIR) -> pd.Series:
    path = Path(data_dir) / FILE_NAME
    df = pd.read_csv(path, index_col="date", parse_dates=["date"])
    return df["usd_twd"]


def get_fx(
    start: str = DEFAULT_START,
    data_dir: Path = DEFAULT_DATA_DIR,
    refresh: bool = False,
) -> pd.Series:
    """取得匯率的主要入口：本地有檔案就讀檔，沒有（或 refresh=True）才下載並存檔。"""
    path = Path(data_dir) / FILE_NAME
    if path.exists() and not refresh:
        fx = load_fx(data_dir)
    else:
        fx = fetch_usdtwd(start=DEFAULT_START)  # 快取一律存完整期間，回傳時再切
        save_fx(fx, data_dir)
    return fx[fx.index >= pd.Timestamp(start)]


def align_fx_to_dates(
    fx: pd.Series,
    dates: pd.DatetimeIndex,
    max_stale_days: int = 7,
) -> pd.DataFrame:
    """把匯率對齊到指定日期（通常是美股交易日），不使用未來資料。

    對每個日期 d，取「日期 <= d」的最近一筆匯率；
    若最近一筆距離 d 超過 max_stale_days 個日曆天，該日留空（NaN）。

    回傳 DataFrame，index 為 dates：
        usd_twd  對齊後的匯率
        fx_date  實際使用的匯率日期（方便檢查：一定 <= index 的日期）
    """
    # 統一日期精度：pandas 3 的日期可能是秒、微秒或奈秒，merge_asof 要求兩邊完全一致
    # （例如剛從 yfinance 抓的價格是秒，從 CSV 讀回的匯率是微秒）
    target = pd.DatetimeIndex(dates).as_unit("ns")
    fx_dates = pd.DatetimeIndex(fx.index).as_unit("ns")

    # merge_asof 要求兩邊都依日期排序；先去重複，最後再照原本順序放回
    left = pd.DataFrame({"date": target.unique().sort_values()})
    right = pd.DataFrame({"fx_date": fx_dates, "usd_twd": fx.to_numpy()}).sort_values("fx_date")

    merged = pd.merge_asof(
        left,
        right,
        left_on="date",
        right_on="fx_date",
        direction="backward",  # 只往過去找，這是避免前視偏誤的關鍵
        tolerance=pd.Timedelta(days=max_stale_days),
    )
    merged = merged.set_index("date").reindex(target)
    merged.index.name = "date"
    return merged[["usd_twd", "fx_date"]]


def main() -> None:
    parser = argparse.ArgumentParser(description="下載 USD/TWD 歷史匯率（1 美元 = 多少新台幣）到 data/fx/")
    parser.add_argument("--start", default=DEFAULT_START, help="起始日期，預設 1990-01-01")
    args = parser.parse_args()

    fx = fetch_usdtwd(start=args.start)
    path = save_fx(fx)
    print(
        f"USD/TWD {len(fx)} 筆  {fx.index[0]:%Y-%m-%d} ~ {fx.index[-1]:%Y-%m-%d}  "
        f"最新 1 USD = {fx.iloc[-1]:.3f} TWD  -> {path.relative_to(PROJECT_ROOT)}"
    )


if __name__ == "__main__":
    main()
