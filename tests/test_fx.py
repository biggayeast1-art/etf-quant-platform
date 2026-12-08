"""src/data/fx.py 的單元測試，全部用手做的小資料，不連網路。"""

import pandas as pd
import pytest

from src.data import fx as fxmod


def make_raw(rows):
    """模擬 FRED CSV 格式：observation_date、DEXTAUS 兩欄，假日是空值。"""
    return pd.DataFrame(rows, columns=["observation_date", "DEXTAUS"])


def make_fx(mapping):
    s = pd.Series(mapping, name="usd_twd")
    s.index = pd.to_datetime(s.index)
    s.index.name = "date"
    return s


# ---------- clean_fx ----------

def test_clean_drops_holidays_and_sorts():
    raw = make_raw([
        ["2024-01-03", "31.0"],
        ["2024-01-01", None],   # 元旦，FRED 留空
        ["2024-01-02", "30.9"],
        ["2024-01-15", "."],    # 舊格式的空值寫法
    ])
    fx = fxmod.clean_fx(raw)

    assert fx.name == "usd_twd"
    assert list(fx.index) == [pd.Timestamp("2024-01-02"), pd.Timestamp("2024-01-03")]
    assert list(fx) == [30.9, 31.0]


def test_clean_rejects_inverted_direction():
    # 若有人誤用「1 新台幣 = 多少美元」（約 0.03），應該被擋下
    raw = make_raw([["2024-01-02", "0.0323"]])
    with pytest.raises(ValueError, match="合理範圍"):
        fxmod.clean_fx(raw)


def test_clean_rejects_missing_column():
    with pytest.raises(ValueError):
        fxmod.clean_fx(pd.DataFrame({"date": ["2024-01-02"], "rate": [31.0]}))


# ---------- align_fx_to_dates ----------

def test_align_uses_same_day_rate_when_available():
    fx = make_fx({"2024-01-02": 30.9, "2024-01-03": 31.0})
    out = fxmod.align_fx_to_dates(fx, pd.DatetimeIndex(["2024-01-03"]))
    assert out.loc["2024-01-03", "usd_twd"] == 31.0


def test_align_fills_fx_holiday_with_previous_rate():
    # 2023-10-09 哥倫布日：聯準會沒有匯率，美股照常開盤 → 用前一個營業日 10/06 的匯率
    fx = make_fx({"2023-10-06": 32.2, "2023-10-10": 32.1})
    out = fxmod.align_fx_to_dates(fx, pd.DatetimeIndex(["2023-10-09"]))
    assert out.loc["2023-10-09", "usd_twd"] == 32.2
    assert out.loc["2023-10-09", "fx_date"] == pd.Timestamp("2023-10-06")


def test_align_never_uses_future_rate():
    # 第一個交易日之前沒有任何匯率：寧可留空，也不能拿隔天的匯率來補
    fx = make_fx({"2024-01-03": 31.0, "2024-01-04": 31.2})
    dates = pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-04"])
    out = fxmod.align_fx_to_dates(fx, dates)

    assert pd.isna(out.loc["2024-01-02", "usd_twd"])
    assert (out["fx_date"].dropna() <= out["fx_date"].dropna().index).all()


def test_align_leaves_stale_rate_empty():
    # 匯率停在 1/2，到 1/12 已經超過 7 天 → 留空，不用過期資料
    fx = make_fx({"2024-01-02": 30.9})
    dates = pd.DatetimeIndex(["2024-01-09", "2024-01-12"])
    out = fxmod.align_fx_to_dates(fx, dates, max_stale_days=7)

    assert out.loc["2024-01-09", "usd_twd"] == 30.9  # 剛好 7 天，還可以用
    assert pd.isna(out.loc["2024-01-12", "usd_twd"])


def test_align_keeps_input_order_and_length():
    fx = make_fx({"2024-01-02": 30.9, "2024-01-03": 31.0})
    dates = pd.DatetimeIndex(["2024-01-03", "2024-01-02"])  # 故意亂序
    out = fxmod.align_fx_to_dates(fx, dates)
    assert list(out.index) == list(dates)
    assert list(out["usd_twd"]) == [31.0, 30.9]


def test_align_handles_different_datetime_resolutions():
    # 剛從 yfinance 抓的價格日期是「秒」精度，CSV 讀回的匯率是「微秒」，不能因此報錯
    fx = make_fx({"2024-01-02": 30.9, "2024-01-03": 31.0})
    fx.index = fx.index.as_unit("us")
    dates = pd.DatetimeIndex(["2024-01-03"]).as_unit("s")
    out = fxmod.align_fx_to_dates(fx, dates)
    assert out["usd_twd"].iloc[0] == 31.0


def test_align_handles_duplicate_dates():
    fx = make_fx({"2024-01-02": 30.9})
    dates = pd.DatetimeIndex(["2024-01-02", "2024-01-02"])
    out = fxmod.align_fx_to_dates(fx, dates)
    assert list(out["usd_twd"]) == [30.9, 30.9]


# ---------- 快取 ----------

def test_get_fx_uses_cache(tmp_path, monkeypatch):
    fxmod.save_fx(make_fx({"2024-01-02": 30.9, "2024-01-03": 31.0}), data_dir=tmp_path)

    def fail_fetch(*args, **kwargs):
        raise AssertionError("有快取時不應該上網下載")

    monkeypatch.setattr(fxmod, "fetch_usdtwd", fail_fetch)
    out = fxmod.get_fx(start="2024-01-03", data_dir=tmp_path)
    assert list(out) == [31.0]
