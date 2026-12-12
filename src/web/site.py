"""全站共用的文字（頁尾）。資料日期從 results/ 的 manifest 讀，不寫死，資料更新後頁尾跟著變。"""

from __future__ import annotations

import json
from pathlib import Path

RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"
REPO_URL = "https://github.com/biggayeast1-art/etf-quant-platform"

DISCLAIMER = "以上是過去資料的整理，不代表未來的結果，也不構成投資建議。成本與稅率是目前的假設，套用在過去的資料上。"
SOURCES = "資料：Yahoo Finance、FRED、元大投信、中央銀行"


def price_end_date(results_dir: Path = RESULTS_DIR) -> str | None:
    """價格資料的截至日：途徑比較與結果範圍共用的固定結束日（results/ranges 的 manifest）。讀不到時回傳 None。"""
    try:
        manifest = json.loads((results_dir / "ranges" / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return manifest.get("end")


def footer_lines(results_dir: Path = RESULTS_DIR) -> tuple[str, str]:
    """頁尾兩行：免責聲明；資料來源｜價格截至日（讀不到就省略）。GitHub 連結由畫面加上。"""
    end = price_end_date(results_dir)
    second = SOURCES + (f"｜價格截至 {end}" if end else "")
    return DISCLAIMER, second
