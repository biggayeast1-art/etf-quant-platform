"""3-5 網站資料同步：價格批次下載、重試、匯率與利率的備份檔（假資料，不連網路）。

最後一個測試實際連 Yahoo，比對批次下載和逐檔下載；預設略過，要跑時：
    設定環境變數 ETF_NETWORK_TESTS=1 再執行 pytest tests/test_data_sync.py
"""

import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.data import sync
from src.data.prices import clean_prices


@pytest.fixture(autouse=True)
def allow_downloads(monkeypatch):
    monkeypatch.delenv(sync.OFFLINE_ENV, raising=False)  # 這裡的「下載」都是假的
    monkeypatch.setattr(sync, "_last_price_failure", 0.0)  # 每個測試從「沒有失敗過」開始


def yahoo_frame(start: str, n: int, base: float) -> pd.DataFrame:
    """模仿 yfinance 的原始欄位（auto_adjust=False、actions=True）。"""
    idx = pd.date_range(start, periods=n, freq="B", tz="America/New_York")
    close = base + np.arange(n, dtype=float)
    return pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1, "Close": close,
                         "Adj Close": close * 0.9, "Volume": 100, "Dividends": 0.0, "Stock Splits": 0.0,
                         "Capital Gains": 0.0}, index=idx)


def batch_frame(parts: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """yf.download(group_by="ticker") 的寬表：欄位兩層（代號, 欄位），日期是各檔的聯集。"""
    return pd.concat(parts, axis=1)


def test_split_batch_matches_single_ticker_cleaning():
    a = yahoo_frame("2020-01-01", 5, 100.0)
    b = yahoo_frame("2020-01-03", 3, 50.0)  # 較晚上市：寬表前面會有整列空值
    got, failed = sync.split_batch(batch_frame({"AAA": a, "BBB": b}), ["AAA", "BBB", "CCC"])
    pd.testing.assert_frame_equal(got["AAA"], clean_prices(a))
    pd.testing.assert_frame_equal(got["BBB"], clean_prices(b))
    assert failed == ["CCC"]


def test_fetch_prices_batch_keeps_raw_close():
    """新版 yfinance 預設 auto_adjust=True（Close 會變成還原價），批次下載必須明確關掉。"""
    calls = {}

    def fake_download(tickers, **kwargs):
        calls.update(kwargs)
        return batch_frame({t: yahoo_frame("2020-01-01", 3, 10.0) for t in tickers})

    got, failed = sync.fetch_prices_batch(["AAA"], download=fake_download)
    assert calls["auto_adjust"] is False and calls["actions"] is True and calls["group_by"] == "ticker"
    assert not failed and list(got["AAA"]["close"]) == [10.0, 11.0, 12.0]
    assert list(got["AAA"]["adj_close"]) == pytest.approx([9.0, 9.9, 10.8])


def test_sync_prices_retries_only_failed_and_keeps_old_files(tmp_path):
    old = clean_prices(yahoo_frame("2019-01-01", 2, 1.0))
    sync.write_atomic(old, sync.price_path("OLD", tmp_path))
    os.utime(sync.price_path("OLD", tmp_path), (0, 0))  # 很舊的檔案：會嘗試更新
    requests, waits = [], []

    def flaky_download(tickers, **kwargs):
        requests.append(list(tickers))
        if len(requests) == 1:
            raise RuntimeError("Too Many Requests")
        ok = [t for t in tickers if t == "AAA" or (t == "BBB" and len(requests) == 3)]
        return batch_frame({t: yahoo_frame("2020-01-01", 3, 10.0) for t in ok})

    status = sync.sync_prices(["AAA", "BBB", "OLD"], tmp_path, download=flaky_download, sleep=waits.append)
    assert requests == [["AAA", "BBB", "OLD"], ["AAA", "BBB", "OLD"], ["BBB", "OLD"]]  # 第 3 次只重試失敗的
    assert waits == [3, 10]
    assert sorted(status.downloaded) == ["AAA", "BBB"]
    assert status.failed_tickers == []  # OLD 下載失敗但有舊檔：繼續用
    assert "Too Many Requests" in status.errors[0]
    pd.testing.assert_frame_equal(pd.read_csv(sync.price_path("OLD", tmp_path), index_col="date", parse_dates=["date"]),
                                  old, check_freq=False)


def test_sync_prices_skips_fresh_files_and_reports_missing(tmp_path):
    sync.write_atomic(clean_prices(yahoo_frame("2020-01-01", 2, 1.0)), sync.price_path("NEW", tmp_path))
    requests = []

    def empty_download(tickers, **kwargs):
        requests.append(list(tickers))
        return pd.DataFrame()

    status = sync.sync_prices(["NEW", "GONE"], tmp_path, download=empty_download, sleep=lambda s: None)
    assert requests == [["GONE"]] * sync.RETRIES  # 剛下載過的不重抓
    assert status.failed_tickers == ["GONE"]


def test_cooldown_after_failed_price_download(tmp_path):
    """價格重試全部失敗後 60 秒內，其他訪客開頁不再重試；過了冷卻時間才再試。"""
    requests = []

    def down(tickers, **kwargs):
        requests.append(list(tickers))
        raise ConnectionError("斷網")

    sync.sync_prices(["AAA"], tmp_path, download=down, sleep=lambda s: None)
    assert len(requests) == sync.RETRIES and sync.in_cooldown()
    assert not sync.needs_download(["AAA"], tmp_path, ())  # 冷卻中：不顯示「正在下載」
    status = sync.sync_prices(["AAA"], tmp_path, download=down, sleep=lambda s: None)
    assert len(requests) == sync.RETRIES and status.failed_tickers == ["AAA"]
    assert not sync.in_cooldown(now=sync._last_price_failure + sync.COOLDOWN_SECONDS + 1)


def series_for(tmp_path, fetch):
    path = tmp_path / "data" / "fx" / "USDTWD.csv"
    return (sync.Series("fx", "美元兌新台幣匯率", path, lambda: fetch(path)),), path


def write_fx(path: Path, last: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.Series([30.0, 31.0], index=pd.DatetimeIndex(["2026-01-02", last], name="date"), name="usd_twd").to_csv(path)


def test_series_falls_back_to_backup_then_recovers(tmp_path):
    backup = tmp_path / "backup_data"
    write_fx(backup / "USDTWD.csv", "2026-12-04")

    def fail(path):
        raise OSError("FRED 連不上")

    series, path = series_for(tmp_path, fail)
    status = sync.sync_series(series, backup)
    assert status.backups == {"美元兌新台幣匯率": "2026-12-04"}  # 頁面顯示：使用備份資料，截至 2026-12-04
    assert path.exists() and sync.mark_path(path).exists()
    assert "FRED 連不上" in status.errors[0]

    os.utime(path, (0, 0))  # 過期 → 再試一次下載，這次成功：覆蓋檔案、拿掉標記
    series, _ = series_for(tmp_path, lambda p: write_fx(p, "2026-12-11"))
    status = sync.sync_series(series, backup)
    assert status.backups == {} and not sync.mark_path(path).exists()


def test_series_keeps_downloaded_file_when_refresh_fails(tmp_path):
    def fail(path):
        raise OSError("timeout")

    series, path = series_for(tmp_path, fail)
    write_fx(path, "2026-12-10")
    os.utime(path, (0, 0))
    status = sync.sync_series(series, tmp_path / "backup_data")
    assert status.backups == {}  # 舊的下載檔仍是實際資料，不是備份
    assert pd.read_csv(path)["date"].iloc[-1] == "2026-12-10"


def test_offline_mode_never_downloads(tmp_path, monkeypatch):
    monkeypatch.setenv(sync.OFFLINE_ENV, "1")
    backup = tmp_path / "backup_data"
    write_fx(backup / "USDTWD.csv", "2026-12-04")

    def boom(*args, **kwargs):
        raise AssertionError("不應連網路")

    series, _ = series_for(tmp_path, boom)
    assert not sync.needs_download(["AAA"], tmp_path / "prices", series)
    status = sync.sync_market_data(["AAA"], tmp_path / "prices", series, backup, download=boom)
    assert status.failed_tickers == ["AAA"] and status.backups == {"美元兌新台幣匯率": "2026-12-04"}


def test_needs_download_and_stamp(tmp_path):
    series, path = series_for(tmp_path, lambda p: None)
    assert sync.needs_download(["AAA"], tmp_path, series)
    sync.write_atomic(clean_prices(yahoo_frame("2020-01-01", 2, 1.0)), sync.price_path("AAA", tmp_path))
    write_fx(path, "2026-12-04")
    assert not sync.needs_download(["AAA"], tmp_path, series)
    assert sync.data_stamp(["AAA"], tmp_path, series)
    os.utime(path, (0, 0))
    assert sync.needs_download(["AAA"], tmp_path, series)


def test_update_backup_refuses_backup_copies(tmp_path):
    series, path = series_for(tmp_path, lambda p: None)
    write_fx(path, "2026-12-04")
    out = sync.update_backup(series, tmp_path / "backup_data")
    assert out[0].read_text() == path.read_text()
    sync.mark_path(path).touch()
    with pytest.raises(ValueError):
        sync.update_backup(series, tmp_path / "backup_data")


def test_repo_backup_files_match_loaders():
    """進 Git 的備份檔：三個都在、讀得回來、格式和 data/ 的快取檔相同。"""
    from src.data.fx import load_fx
    from src.data.rates import load_cp, load_dtb3

    assert load_fx(sync.BACKUP_DIR).between(10, 60).all()
    assert len(load_dtb3(sync.BACKUP_DIR)) > 1000
    assert len(load_cp(sync.BACKUP_DIR)) > 100


@pytest.mark.skipif(not os.environ.get("ETF_NETWORK_TESTS"), reason="需要網路：設定 ETF_NETWORK_TESTS=1 才執行")
@pytest.mark.parametrize("ticker", ["SPY", "VOO", "GLD", "BND"])
def test_batch_download_matches_single_download(ticker):
    """同一檔 ETF：批次下載和原本的逐檔下載（Ticker.history）比對。

    close、dividends、stock_splits 必須完全相同（close 相同也證明沒有被自動調整成還原價）。
    adj_close 用相對誤差 1e-5：Yahoo 每次回傳的 adj_close 本身就有約 1e-6 的浮動，
    逐檔下載自己連抓兩次也不會完全相同（2026-12-12 實測 SPY 有 5,499／6,777 天不同，最大相對誤差 1.1e-6）。
    """
    from src.data.prices import fetch_prices

    single = fetch_prices(ticker)
    got, failed = sync.fetch_prices_batch([ticker, "SPY" if ticker != "SPY" else "QQQ"])
    assert not failed
    batch = got[ticker]
    assert list(batch.index) == list(single.index)
    for col in ("close", "dividends", "stock_splits"):
        pd.testing.assert_series_equal(batch[col], single[col], check_exact=True)
    if (single["dividends"] > 0).any():  # 有配息的 ETF，還原價一定和原始收盤價不同（GLD 不配息，兩者相同）
        assert not batch["close"].equals(batch["adj_close"])
    pd.testing.assert_series_equal(batch["volume"], single["volume"], check_exact=True)
    np.testing.assert_allclose(batch["adj_close"], single["adj_close"], rtol=1e-5, atol=0)
