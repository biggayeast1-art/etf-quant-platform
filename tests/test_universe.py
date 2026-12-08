"""src/screener/universe.py 的單元測試。"""

import pandas as pd
import pytest

from src.screener.universe import load_etf_list

HEADER = "ticker,name,category,reason\n"


def write_csv(tmp_path, body, encoding="utf-8-sig"):
    path = tmp_path / "etf_list.csv"
    path.write_text(HEADER + body, encoding=encoding)
    return path


def test_real_list_is_valid():
    # 專案裡真正的清單：讀得進來、包含基準 SPY、每檔都有理由
    # 不寫死檔數，之後增減 ETF 不需要改測試
    etfs = load_etf_list()
    assert len(etfs) > 0
    assert "SPY" in etfs.index
    assert etfs["reason"].notna().all()


def test_reads_chinese_and_normalizes_ticker(tmp_path):
    path = write_csv(tmp_path, " spy ,SPDR S&P 500 ETF Trust,美國大盤,基準\n")
    etfs = load_etf_list(path)
    assert list(etfs.index) == ["SPY"]
    assert etfs.loc["SPY", "category"] == "美國大盤"


def test_rejects_duplicate_ticker(tmp_path):
    path = write_csv(tmp_path, "SPY,A,美國大盤,x\nspy,B,美國大盤,y\n")
    with pytest.raises(ValueError, match="重複"):
        load_etf_list(path)


def test_rejects_blank_required_field(tmp_path):
    path = write_csv(tmp_path, "SPY,,美國大盤,x\n")
    with pytest.raises(ValueError, match="空白"):
        load_etf_list(path)


@pytest.mark.parametrize("row", ["   ,SPDR,美國大盤,x\n", "SPY,   ,美國大盤,x\n"])
def test_rejects_whitespace_only_field(tmp_path, row):
    path = write_csv(tmp_path, row)
    with pytest.raises(ValueError, match="空白"):
        load_etf_list(path)


def test_big5_file_fails_loudly(tmp_path):
    # 用 Excel 存成 Big5 時，要明確報錯，而不是讀出亂碼
    path = write_csv(tmp_path, "SPY,SPDR,美國大盤,基準\n", encoding="cp950")
    with pytest.raises(UnicodeDecodeError):
        load_etf_list(path)
