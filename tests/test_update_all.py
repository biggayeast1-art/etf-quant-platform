"""src/data/update_all.py 的單元測試：用假的下載函式，不連網路。"""

import pandas as pd

from src.data import update_all as mod


def fake_summary(errors):
    """模擬 download_all() 的回傳：errors 為 {代號: 錯誤訊息或 None}。"""
    rows = []
    for ticker, error in errors.items():
        ok = error is None
        rows.append({
            "ticker": ticker,
            "first_date": pd.Timestamp("2020-01-02") if ok else None,
            "last_date": pd.Timestamp("2024-06-28") if ok else None,
            "n_days": 100 if ok else 0,
            "error": error,
        })
    return pd.DataFrame(rows).set_index("ticker")


def fake_fx():
    return pd.Series([30.0], index=[pd.Timestamp("2024-06-28")], name="usd_twd")


def fake_dtb3():
    return pd.Series([5.0], index=[pd.Timestamp("2024-06-28")], name="dtb3")


def fake_cp():
    return pd.Series([1.8], index=[pd.Timestamp("2024-06-01")], name="cp_31_90")


def test_all_success_returns_no_errors(monkeypatch):
    monkeypatch.setattr(mod, "download_all", lambda: fake_summary({"SPY": None, "QQQ": None}))
    monkeypatch.setattr(mod, "get_fx", lambda refresh: fake_fx())
    monkeypatch.setattr(mod, "get_dtb3", lambda refresh: fake_dtb3())
    monkeypatch.setattr(mod, "get_cp", lambda refresh: fake_cp())
    assert mod.update_all() == []


def test_price_and_fx_failures_are_all_reported(monkeypatch):
    # 一檔價格失敗、匯率也失敗：兩個都要回報，而且價格失敗不能讓匯率沒下載
    calls = []

    def failing_fx(refresh):
        calls.append(refresh)
        raise ConnectionError("FRED 連不上")

    monkeypatch.setattr(mod, "download_all", lambda: fake_summary({"SPY": None, "BAD": "查無代號"}))
    monkeypatch.setattr(mod, "get_fx", failing_fx)
    monkeypatch.setattr(mod, "get_dtb3", lambda refresh: fake_dtb3())
    monkeypatch.setattr(mod, "get_cp", lambda refresh: fake_cp())

    errors = mod.update_all()

    assert calls == [True]  # 匯率仍有嘗試下載，且是強制更新
    assert len(errors) == 2
    assert any("BAD" in e for e in errors)
    assert any("匯率" in e for e in errors)


def test_dtb3_failure_is_reported(monkeypatch):
    def failing(refresh):
        raise ConnectionError("FRED 連不上")

    monkeypatch.setattr(mod, "download_all", lambda: fake_summary({"SPY": None}))
    monkeypatch.setattr(mod, "get_fx", lambda refresh: fake_fx())
    monkeypatch.setattr(mod, "get_dtb3", failing)
    monkeypatch.setattr(mod, "get_cp", lambda refresh: fake_cp())
    errors = mod.update_all()
    assert len(errors) == 1 and "DTB3" in errors[0]


def test_cp_failure_is_reported(monkeypatch):
    def failing(refresh):
        raise ConnectionError("央行網站連不上")

    monkeypatch.setattr(mod, "download_all", lambda: fake_summary({"SPY": None}))
    monkeypatch.setattr(mod, "get_fx", lambda refresh: fake_fx())
    monkeypatch.setattr(mod, "get_dtb3", lambda refresh: fake_dtb3())
    monkeypatch.setattr(mod, "get_cp", failing)
    errors = mod.update_all()
    assert len(errors) == 1 and "商業本票" in errors[0]
