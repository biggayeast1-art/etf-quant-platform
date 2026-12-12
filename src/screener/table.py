"""篩選器表格：在「同一段期間」計算清單內每檔 ETF 的績效指標。

為什麼一定要用同一段期間？
    各 ETF 上市時間不同（SPY 1993、SCHD 2011）。如果 SPY 算 15 年、SCHD 只算 13 年，
    兩者經歷的市場環境不同（例如有沒有包含 2008 金融海嘯），排名就沒有意義。

期間怎麼決定（所有 ETF 共用）：
    結束日 end   = min(匯率最後一天, 所有 ETF 中最新的價格日)。
                   匯率每週才更新，所以 end 通常比最新股價早幾天，但美元與新台幣用的是同一段期間，切換幣別時可以直接比較。
                   刻意「不」取所有 ETF 的最早結束日：否則只要一檔資料停更（下市、下載失敗），全部 ETF 都會被拖到過去。
    目標起始日   = end 往回推 N 年。
    共同起始日   = 目標起始日當天或之後的第一個交易日（所有 ETF 中最早的那個交易日）。
                   目標起始日若是週末，週一才上市的 ETF 也和其他 ETF 同一天起算，不會被誤判為資料不足。

資料不夠長怎麼辦（兩端都檢查）：
    第一筆資料晚於共同起始日 → 期間開始時還沒上市；
    最後一筆資料早於結束日   → 資料停更或缺漏。
    兩種都標示「資料不足」、指標留空，絕不改用比較短的期間偷偷計算。

網頁（app/main.py）只負責顯示；計算都在這裡，方便測試。
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from src.data.fx import get_fx
from src.data.prices import get_prices
from src.metrics.performance import summarize
from src.metrics.returns import compute_twd_returns
from src.screener.universe import load_etf_list

CURRENCIES = ("USD", "TWD")
METRICS = ("annual_return", "annual_volatility", "max_drawdown", "mdd_peak", "mdd_trough")


@dataclass
class ScreenerResult:
    """篩選結果。

    table:        每檔 ETF 一列；美元指標欄位以 usd_ 開頭、新台幣以 twd_ 開頭
    target_start: 目標起始日（end 往回 N 年）
    start:        共同起始日（目標起始日當天或之後的第一個交易日）
    end:          共同結束日
    years:        期間年數
    """

    table: pd.DataFrame
    target_start: pd.Timestamp
    start: pd.Timestamp
    end: pd.Timestamp
    years: int


def common_window(
    prices: dict[str, pd.Series], fx: pd.Series, years: int
) -> tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp]:
    """決定所有 ETF 共用的 (目標起始日, 共同起始日, 結束日)。"""
    series = [p.dropna() for p in prices.values() if not p.dropna().empty]
    if not series:
        raise ValueError("沒有任何 ETF 的價格資料")
    end = min(max(p.index.max() for p in series), fx.dropna().index.max())
    target_start = end - pd.DateOffset(years=years)

    first_days = [p.index[p.index >= target_start][0] for p in series if (p.index >= target_start).any()]
    start = min(first_days) if first_days else target_start
    return target_start, start, end


def compute_screener_table(
    prices: dict[str, pd.Series],
    fx: pd.Series,
    etf_list: pd.DataFrame,
    years: int,
) -> ScreenerResult:
    """計算篩選表格。

    prices:   {代號: 美元還原價格 Series}
    fx:       usd_twd 匯率 Series
    etf_list: load_etf_list() 的結果（index 為代號，含 name、category）
    """
    target_start, start, end = common_window(prices, fx, years)

    rows = []
    for ticker, info in etf_list.iterrows():
        row = {"ticker": ticker, "name": info["name"], "category": info["category"]}
        price = prices.get(ticker, pd.Series(dtype=float)).dropna().sort_index()

        if price.empty:
            row.update(sufficient=False, data_start=pd.NaT, note="沒有價格資料")
        elif price.index[0] > start:
            row.update(
                sufficient=False,
                data_start=price.index[0],
                note=f"資料不足：{price.index[0]:%Y-%m-%d} 才開始，不滿 {years} 年",
            )
        elif price.index[-1] < end:
            row.update(
                sufficient=False,
                data_start=price.index[0],
                note=f"資料不足：價格只到 {price.index[-1]:%Y-%m-%d}，未涵蓋到 {end:%Y-%m-%d}",
            )
        else:
            window = price[(price.index >= start) & (price.index <= end)]
            result = compute_twd_returns(window, fx)
            summary = summarize(result)
            row.update(
                sufficient=True,
                data_start=price.index[0],
                window_start=result.daily.index[0],
                window_end=result.daily.index[-1],
                n_excluded=result.n_excluded,
                note="",
            )
            for currency in CURRENCIES:
                for metric in METRICS:
                    row[f"{currency.lower()}_{metric}"] = summary.loc[currency, metric]
        rows.append(row)

    table = pd.DataFrame(rows).set_index("ticker")
    # 資料不足的列沒有指標欄位；統一轉成正確型態（數字 float、日期 datetime），
    # 避免「全部都資料不足」時欄位變成 object，網頁格式化出錯
    for currency in CURRENCIES:
        for metric in METRICS:
            col = f"{currency.lower()}_{metric}"
            values = table[col] if col in table.columns else pd.Series(index=table.index, dtype=float)
            if metric.startswith("mdd_"):
                table[col] = pd.to_datetime(values)
            else:
                table[col] = pd.to_numeric(values).astype(float)
    return ScreenerResult(table=table, target_start=target_start, start=start, end=end, years=years)


def currency_view(table: pd.DataFrame, currency: str) -> pd.DataFrame:
    """取出某一種幣別的指標，欄位名稱去掉 usd_／twd_ 前綴。"""
    currency = currency.upper()
    if currency not in CURRENCIES:
        raise ValueError(f"幣別只能是 {CURRENCIES}")
    prefix = currency.lower() + "_"
    columns = {f"{prefix}{m}": m for m in METRICS}
    view = table[["name", "category", *columns.keys(), "sufficient", "note"]].rename(columns=columns)
    return view


# 每個指標「數字越大越好」嗎？用來把「最好的在前」翻譯成升冪或降冪。
# 最大回撤是負數，−10% 比 −30% 好，所以也是越大越好；波動則是越小越好。
HIGHER_IS_BETTER = {
    "annual_return": True,
    "annual_volatility": False,
    "max_drawdown": True,
}


def ascending_for(sort_by: str, best_first: bool) -> bool:
    """把使用者的「最好的在前／最差的在前」換成 sort_values 要的 ascending。

    文字欄位（代號、類別）沒有好壞之分：best_first=True 代表 A→Z。
    """
    higher_is_better = HIGHER_IS_BETTER.get(sort_by)
    if higher_is_better is None:
        return best_first
    return not higher_is_better if best_first else higher_is_better


def filter_and_sort(
    view: pd.DataFrame,
    categories: list[str] | None = None,
    sort_by: str = "annual_return",
    ascending: bool = False,
) -> pd.DataFrame:
    """依類別篩選、依任一欄排序。資料不足（空值）的列一律排在最後。"""
    if categories:
        view = view[view["category"].isin(categories)]
    if sort_by not in view.columns:
        raise ValueError(f"沒有欄位 {sort_by}")
    return view.sort_values(sort_by, ascending=ascending, na_position="last", kind="stable")


def load_screener(years: int, download_missing: bool = True) -> ScreenerResult:
    """讀取本地資料（沒有才下載）並計算篩選表格。網頁會呼叫這個函式並快取結果。

    download_missing=False：網站已先批次下載過（src/data/sync.py），還缺的檔案不再逐檔重抓，直接顯示沒有資料。"""
    from src.data.prices import DEFAULT_DATA_DIR

    etf_list = load_etf_list()
    prices = {}
    for ticker in etf_list.index:
        if not download_missing and not (DEFAULT_DATA_DIR / f"{ticker.upper()}.csv").exists():
            prices[ticker] = pd.Series(dtype=float)
            continue
        try:
            prices[ticker] = get_prices(ticker)["adj_close"]
        except Exception:  # 單檔下載或讀取失敗：該檔顯示「沒有價格資料」，不讓整頁壞掉
            prices[ticker] = pd.Series(dtype=float)
    return compute_screener_table(prices, get_fx(), etf_list, years)
