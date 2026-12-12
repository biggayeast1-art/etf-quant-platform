"""網站用的資料同步（3-5 部署）：價格批次下載、匯率與利率的備份檔。

部署到 Streamlit Community Cloud 時沒有 data/（不進 Git），回測工具與篩選器第一次開啟要先下載：
1. 價格：清單內所有 ETF 用 yf.download 一次請求下載（原本逐檔下載要 24 次請求，較慢、也較容易被 Yahoo 限流）；
   失敗的代號隔幾秒重試，最多 RETRIES 次。存檔先寫暫存檔再改名，避免兩個人同時開網頁時讀到寫一半的檔案。
2. 匯率（FRED DEXTAUS）、美元利率（FRED DTB3）、新台幣利率（央行商業本票）：下載失敗、本地也沒有檔案時，
   改用 backup_data/ 的備份檔（進 Git），並在旁邊留一個 .backup 標記，頁面據此顯示「使用備份資料，截至某日」。
   之後下載成功會覆蓋檔案並拿掉標記。Yahoo 的價格不做備份（資料授權）。
3. 檔案超過 MAX_AGE_HOURS 才重新下載；同一個程序用鎖確保同時只下載一次。
4. 環境變數 ETF_NO_DOWNLOAD=1 時完全不連網路（測試用），只用現有檔案與備份檔。

更新備份檔（在專案根目錄，先執行 update_all 下載最新資料）：
    .venv\\Scripts\\python -m src.data.sync backup
"""

from __future__ import annotations

import argparse
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import pandas as pd

from src.data import fx as fx_mod
from src.data import rates as rates_mod
from src.data.prices import DEFAULT_DATA_DIR as PRICES_DIR
from src.data.prices import DEFAULT_START, clean_prices

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKUP_DIR = PROJECT_ROOT / "backup_data"
MAX_AGE_HOURS = 24
RETRIES = 3
RETRY_WAIT_SECONDS = (3, 10)  # 第 1、2 次失敗後各等幾秒
COOLDOWN_SECONDS = 60  # 價格下載全部重試都失敗後，這段時間內其他訪客開頁不再重試（被限流時重試只會更久）
OFFLINE_ENV = "ETF_NO_DOWNLOAD"
BACKUP_MARK = ".backup"


@dataclass(frozen=True)
class Series:
    """一條可以備份的序列：名稱、本地路徑、下載後存檔的函式、讀檔後取最後日期的欄位。"""

    key: str
    label: str
    path: Path
    fetch_and_save: Callable[[], object]
    date_format: str = "%Y-%m-%d"


SERIES = (
    Series("fx", "美元兌新台幣匯率", fx_mod.DEFAULT_DATA_DIR / fx_mod.FILE_NAME,
           lambda: fx_mod.get_fx(refresh=True)),
    Series("dtb3", "美元無風險利率", rates_mod.DEFAULT_DATA_DIR / rates_mod.FILE_NAME,
           lambda: rates_mod.get_dtb3(refresh=True)),
    Series("cp", "新台幣無風險利率", rates_mod.DEFAULT_DATA_DIR / rates_mod.TWD_FILE_NAME,
           lambda: rates_mod.get_cp(refresh=True), "%Y-%m"),
)


@dataclass
class SyncStatus:
    """這次同步的結果，頁面用來顯示提醒。"""

    downloaded: list[str] = field(default_factory=list)       # 這次成功下載的價格代號
    failed_tickers: list[str] = field(default_factory=list)   # 下載失敗、本地也沒有檔案的代號
    backups: dict[str, str] = field(default_factory=dict)     # 使用備份的序列：{名稱: 截至日期}
    errors: list[str] = field(default_factory=list)


# ---------- 判斷要不要下載 ----------

def downloads_allowed() -> bool:
    return not os.environ.get(OFFLINE_ENV)


def is_stale(path: Path, max_age_hours: float = MAX_AGE_HOURS, now: float | None = None) -> bool:
    """檔案不存在，或最後修改時間超過 max_age_hours。"""
    if not path.exists():
        return True
    age = (time.time() if now is None else now) - path.stat().st_mtime
    return age > max_age_hours * 3600


def price_path(ticker: str, data_dir: Path = PRICES_DIR) -> Path:
    return Path(data_dir) / f"{ticker.upper()}.csv"


def needs_download(tickers: list[str], data_dir: Path = PRICES_DIR, series=SERIES,
                   max_age_hours: float = MAX_AGE_HOURS) -> bool:
    """有任何價格或序列檔案缺少或過期（而且允許連網路）：頁面據此決定要不要顯示等待說明。"""
    if not downloads_allowed():
        return False
    prices = [price_path(t, data_dir) for t in tickers]
    if in_cooldown():  # 剛失敗過、這次不會重試價格：只看匯率與利率
        prices = []
    return any(is_stale(p, max_age_hours) for p in prices + [s.path for s in series])


# ---------- 價格：批次下載 ----------

def split_batch(raw: pd.DataFrame, tickers: list[str]) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """yf.download(group_by="ticker") 的寬表 → {代號: 清理後的價格}，以及沒有資料的代號。

    批次下載時各檔的交易期間不同（例如 VOO 2010 年才上市），較晚上市的 ETF 前面會是整列空值，先去掉。
    清理用和逐檔下載同一個 clean_prices，欄位格式完全一致。
    """
    out, failed = {}, []
    for t in tickers:
        try:
            part = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            part = part.dropna(how="all")
            if part.empty:
                raise ValueError("沒有資料")
            df = clean_prices(part)
            if df["volume"].notna().all():  # 寬表對齊日期時整數欄會變小數；轉回整數，存檔格式和逐檔下載一致
                df["volume"] = df["volume"].astype("int64")
            out[t] = df
        except Exception:
            failed.append(t)
    return out, failed


def fetch_prices_batch(tickers: list[str], start: str = DEFAULT_START, download=None) -> tuple[dict, list[str]]:
    """一次請求下載多檔 ETF。auto_adjust=False：新版 yfinance 預設會把 Close 改成還原價，
    這裡要同時保留原始 close 與 adj_close（和 prices.fetch_prices 相同）。"""
    if download is None:
        import yfinance as yf

        download = yf.download
    raw = download(tickers, start=start, auto_adjust=False, actions=True, group_by="ticker",
                   progress=False, threads=True, multi_level_index=True)
    if raw is None or raw.empty:
        return {}, list(tickers)
    return split_batch(raw, tickers)


_last_price_failure = 0.0


def in_cooldown(now: float | None = None) -> bool:
    return (time.time() if now is None else now) - _last_price_failure < COOLDOWN_SECONDS


def write_atomic(df: pd.DataFrame | pd.Series, path: Path) -> None:
    """先寫同資料夾的暫存檔再改名：其他人同時讀檔時，只會讀到舊檔或完整的新檔。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    df.to_csv(tmp)
    os.replace(tmp, path)


def sync_prices(tickers: list[str], data_dir: Path = PRICES_DIR, max_age_hours: float = MAX_AGE_HOURS,
                download=None, sleep=time.sleep, status: SyncStatus | None = None) -> SyncStatus:
    """缺少或過期的價格批次下載；失敗的重試。下載失敗但本地有舊檔：繼續用舊檔。"""
    global _last_price_failure
    status = status or SyncStatus()
    todo = [t for t in tickers if is_stale(price_path(t, data_dir), max_age_hours)]
    if todo and downloads_allowed() and not in_cooldown():
        for attempt in range(RETRIES):
            try:
                got, todo = fetch_prices_batch(todo, download=download)
            except Exception as exc:  # 網路錯誤、被限流（Too Many Requests）：整批重試
                got = {}
                status.errors.append(f"價格下載第 {attempt + 1} 次失敗：{exc}")
            for t, df in got.items():
                write_atomic(df, price_path(t, data_dir))
                status.downloaded.append(t)
            if not todo:
                break
            if attempt < RETRIES - 1:
                sleep(RETRY_WAIT_SECONDS[min(attempt, len(RETRY_WAIT_SECONDS) - 1)])
        if todo:
            _last_price_failure = time.time()
    status.failed_tickers = [t for t in tickers if not price_path(t, data_dir).exists()]
    return status


# ---------- 匯率與利率：下載失敗用備份 ----------

def mark_path(path: Path) -> Path:
    return path.with_name(path.name + BACKUP_MARK)


def last_date(path: Path, date_format: str) -> str:
    df = pd.read_csv(path, index_col=0, parse_dates=[0])
    return f"{df.index.max():{date_format}}"


def _refresh_one(s: Series) -> str | None:
    """下載一條序列；成功回傳 None（get_xxx(refresh=True) 已存成 data/ 的檔案，拿掉備份標記），失敗回傳錯誤訊息。"""
    try:
        s.fetch_and_save()
        mark_path(s.path).unlink(missing_ok=True)
        return None
    except Exception as exc:
        return f"{s.label}下載失敗：{exc}"


def sync_series(series=SERIES, backup_dir: Path = BACKUP_DIR, max_age_hours: float = MAX_AGE_HOURS,
                status: SyncStatus | None = None) -> SyncStatus:
    status = status or SyncStatus()
    todo = [s for s in series if is_stale(s.path, max_age_hours)] if downloads_allowed() else []
    if todo:  # 幾條序列彼此獨立，同時下載（FRED 每次約 10 秒，依序下載會加總）
        with ThreadPoolExecutor(max_workers=len(todo)) as pool:
            status.errors += [e for e in pool.map(_refresh_one, todo) if e]
    for s in series:
        if not s.path.exists():
            backup = Path(backup_dir) / s.path.name
            if backup.exists():
                s.path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(backup, s.path)
                mark_path(s.path).touch()
        if s.path.exists() and mark_path(s.path).exists():
            status.backups[s.label] = last_date(s.path, s.date_format)
    return status


_LOCK = threading.Lock()


def sync_market_data(tickers: list[str], data_dir: Path = PRICES_DIR, series=SERIES,
                     backup_dir: Path = BACKUP_DIR, max_age_hours: float = MAX_AGE_HOURS,
                     download=None, sleep=time.sleep) -> SyncStatus:
    """網站的資料入口：價格、匯率、利率都準備好（或用備份），回傳狀態。同一程序同時只跑一次。"""
    with _LOCK, ThreadPoolExecutor(max_workers=1) as pool:
        # 價格（Yahoo）和匯率利率（FRED、央行）來自不同網站：同時進行
        prices = pool.submit(sync_prices, tickers, data_dir, max_age_hours, download=download, sleep=sleep)
        other = sync_series(series, backup_dir, max_age_hours)
        status = prices.result()
        status.backups, status.errors = other.backups, status.errors + other.errors
        return status


def data_stamp(tickers: list[str], data_dir: Path = PRICES_DIR, series=SERIES) -> str:
    """資料檔的最後修改時間：當作快取鍵，資料更新後頁面重新計算。"""
    paths = [price_path(t, data_dir) for t in tickers] + [s.path for s in series]
    times = [p.stat().st_mtime for p in paths if p.exists()]
    return datetime.fromtimestamp(max(times)).isoformat() if times else ""


# ---------- 更新備份檔 ----------

def update_backup(series=SERIES, backup_dir: Path = BACKUP_DIR) -> list[Path]:
    """把 data/ 的匯率與利率（必須是下載來的，不是備份）複製到 backup_data/。"""
    out = []
    for s in series:
        if not s.path.exists():
            raise FileNotFoundError(f"沒有 {s.path}，請先執行 update_all")
        if mark_path(s.path).exists():
            raise ValueError(f"{s.path} 本身就是備份資料，請先重新下載")
        Path(backup_dir).mkdir(parents=True, exist_ok=True)
        out.append(Path(shutil.copyfile(s.path, Path(backup_dir) / s.path.name)))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="網站資料同步與備份")
    parser.add_argument("command", choices=["backup"], help="backup：把 data/ 的匯率與利率複製到 backup_data/")
    parser.parse_args()
    for path in update_backup():
        s = next(x for x in SERIES if x.path.name == path.name)
        print(f"{s.label}：{path.relative_to(PROJECT_ROOT)}（截至 {last_date(path, s.date_format)}）")


if __name__ == "__main__":
    main()
