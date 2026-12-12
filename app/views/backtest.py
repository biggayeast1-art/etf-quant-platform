"""回測工具頁（2-8）：自選策略、期間、投入方式、成本，和 SPY 基準比較。

計算全部在 src/web/backtest.py 與 src/web/strategies.py（有單元測試），這裡只負責表單與顯示。
可選的「策略 × 投入方式 × 成交時點」組合都列在 strategies.COMBINATIONS，每一組都有測試。
"""

import logging

import pandas as pd
import streamlit as st

from app.market_data import NO_PRICES_BACKTEST, ensure_market_data, no_prices, show_backup_notice
from app.ui import card_container, page_header, stop_page

from src.backtest.market import load_market
from src.backtest.robustness_report import full_start
from src.data.rates import get_cp, get_dtb3
from src.data.sync import price_path
from src.research.snapshot import load as load_snapshot
from src.screener.universe import load_etf_list
from src.web import backtest as bt
from src.web.charts import drawdown_chart, drawdown_series, line_chart
from src.web.strategies import REBALANCE, StrategySpec

FINDINGS_PAGE = "views/findings.py"
EXECUTION_LABELS = {"next_open": "隔天開盤成交", "next_close": "隔天收盤成交"}


@st.cache_resource(show_spinner="讀取價格與利率資料…", max_entries=2)
def resources(stamp: str):
    """stamp：資料檔的最後修改時間，資料更新後重新讀取。"""
    etfs = load_etf_list()
    etfs = etfs[[price_path(t).exists() for t in etfs.index]]  # 這次沒下載成功的 ETF 暫時不能選（不再逐檔重抓）
    market = load_market(list(etfs.index))
    return etfs, market, get_dtb3(), get_cp(), full_start(market)


@st.cache_data(show_spinner="回測中…", max_entries=50)
def cached_run(inputs: bt.ToolInputs, data_end: str) -> bt.ToolRun:
    """同樣的輸入（含資料最後日期）只算一次。"""
    etfs, market, *_ = resources(data_stamp)
    return bt.run_tool(inputs, market, list(etfs.index))


all_tickers = list(load_etf_list().index)
sync_status, data_stamp = ensure_market_data(all_tickers)
if no_prices(sync_status, all_tickers):
    st.error(NO_PRICES_BACKTEST)
    stop_page()
try:
    etfs, market, dtb3, cp, grid_start = resources(data_stamp)
except Exception:  # 例如基準 SPY 沒下載到：同樣的說明；細節記在伺服器紀錄
    logging.getLogger(__name__).exception("回測工具讀取資料失敗")
    st.error(NO_PRICES_BACKTEST)
    stop_page()
tickers = list(etfs.index)
label_of = {t: f"{t}｜{etfs.loc[t, 'name']}" for t in tickers}
data_end = market.dates[-1]

page_header("回測工具", "自選策略、期間和投入方式，和同樣投入方式的 SPY 比較，並計入手續費、匯率與股息預扣稅；"
                       f"訊號在收盤後產生，最快隔天成交。價格資料截至 {data_end:%Y-%m-%d}。")
show_backup_notice(sync_status)

with card_container("backtest"):
    c1, c2 = st.columns(2)
    kind = c1.radio("策略", ["single", "weights", "momentum"], horizontal=True,
                    format_func={"single": "單一 ETF 買進持有", "weights": "自訂權重組合", "momentum": "動能輪動"}.get)
    mode = c2.radio("投入方式", ["lump", "dca"], horizontal=True, format_func={"lump": "單筆投入", "dca": "每月定期定額"}.get)

    with st.form("inputs", border=False):  # 外層已是白底卡片，表單不再加框
        # ---------- 策略 ----------
        if kind == "single":
            ticker = st.selectbox("ETF", tickers, index=tickers.index("SPY"), format_func=label_of.get)
            spec = StrategySpec("single", weights=((ticker, 1.0),))
        elif kind == "weights":
            st.markdown("**權重**（只能選現有 ETF 清單內的代號，總和必須是 100%）")
            rows = st.data_editor(
                pd.DataFrame({"ETF": ["SPY", "IEF"], "權重（%）": [60.0, 40.0]}), num_rows="dynamic", hide_index=True,
                column_config={"ETF": st.column_config.SelectboxColumn(options=tickers, required=True),
                               "權重（%）": st.column_config.NumberColumn(min_value=0.0, max_value=100.0, step=1.0, required=True)},
            )
            r1, r2 = st.columns(2)
            rebalance = r1.selectbox("再平衡", list(REBALANCE), format_func=REBALANCE.get, index=2)
            band = r2.slider("偏離門檻（只在「偏離超過門檻」時使用）", 1, 20, 5, format="%d%%") / 100
            rows = rows.dropna()
            spec = StrategySpec("weights", weights=tuple((str(t), float(w) / 100) for t, w in zip(rows["ETF"], rows["權重（%）"])),
                                rebalance=rebalance, band=band)
        else:
            m1, m2, m3 = st.columns(3)
            lookback = m1.selectbox("回看月數", list(range(1, 13)), index=11)
            skip = m2.selectbox("跳過最近幾個月", [0, 1, 2], index=1)
            top_n = m3.selectbox("持有檔數", list(range(1, 9)), index=2)
            m4, m5, m6 = st.columns(3)
            bond = m4.radio("標的池中的債券", ["IEF", "TLT"], horizontal=True)
            reset = m5.checkbox("每月調回等權重", value=True, disabled=(mode == "dca"),
                                help="不勾 = 繼續入選的部位任其漂移、只換掉變動的。定期定額只能用「每月調回」（否則新入金會閒置）。")
            absolute = m6.checkbox("絕對動能（弱於 SHY 時改持有 SHY）")
            spec = StrategySpec("momentum", lookback=lookback, skip=skip, top_n=top_n, bond=bond,
                                reset=reset or mode == "dca", absolute=absolute)
            st.caption("標的池：SPY、QQQ、VTV、IWM、EFA、EEM、IEF（或 TLT）、GLD、VNQ。每月最後一個交易日收盤決定，下個月第一個交易日成交。")

        # ---------- 期間與金額 ----------
        p1, p2, p3 = st.columns(3)
        period = p1.radio("期間", ["5", "10", "20", "custom"], index=1, horizontal=True,
                          format_func=lambda p: "自訂" if p == "custom" else f"近 {p} 年")
        start_custom = p2.date_input("自訂起始日", value=pd.Timestamp("2010-01-01"), min_value=market.dates[0], max_value=data_end)
        end_custom = p3.date_input("自訂結束日", value=data_end, min_value=market.dates[0], max_value=data_end)
        a1, a2 = st.columns(2)
        default_amount = 10_000 if mode == "dca" else 1_000_000
        amount = a1.number_input("每月投入（新台幣）" if mode == "dca" else "投入金額（新台幣）",
                                 min_value=1_000, max_value=100_000_000, value=default_amount, step=1_000)
        execution = a2.radio("成交時點", list(EXECUTION_LABELS), format_func=EXECUTION_LABELS.get, horizontal=True)

        # ---------- 成本 ----------
        with st.expander("成本與稅（預設：主流成本、股息預扣稅 30%）"):
            preset = st.radio("手續費情境", list(bt.COST_LABELS), format_func=bt.COST_LABELS.get, horizontal=True)
            k1, k2, k3, k4, k5 = st.columns(5)
            rate = k1.number_input("手續費率（%）", 0.0, 2.0, 0.1, 0.01, disabled=preset != "custom")
            minimum = k2.number_input("最低手續費（美元）", 0.0, 100.0, 0.0, 1.0, disabled=preset != "custom")
            slippage = k3.number_input("滑價（bps，每邊）", 0.0, 100.0, 5.0, 1.0, disabled=preset != "custom")
            spread = k4.number_input("換匯價差（%）", 0.0, 2.0, 0.2, 0.05, disabled=preset != "custom")
            tax = k5.number_input("股息預扣稅（%）", 0.0, 100.0, 30.0, 1.0, disabled=preset != "custom")
            st.markdown("逐檔覆寫預扣稅率（例如債券 ETF 的利息部分可能免扣，各券商處理不同）")
            overrides = st.data_editor(
                pd.DataFrame({"ETF": pd.Series([], dtype=str), "稅率（%）": pd.Series([], dtype=float)}), num_rows="dynamic",
                hide_index=True, column_config={"ETF": st.column_config.SelectboxColumn(options=tickers, required=True),
                                                 "稅率（%）": st.column_config.NumberColumn(min_value=0.0, max_value=100.0, required=True)},
            ).dropna()
        submitted = st.form_submit_button("執行回測", type="primary")

if submitted:
    if period == "custom":
        start, end = pd.Timestamp(start_custom), pd.Timestamp(end_custom)
    else:
        start, end = bt.preset_start(market, int(period)), None
    costs = bt.CostInputs(preset, rate / 100, minimum, slippage, spread / 100, tax / 100,
                          tuple((str(t), float(r) / 100) for t, r in zip(overrides["ETF"], overrides["稅率（%）"])))
    st.session_state["backtest_inputs"] = bt.ToolInputs(
        spec, mode, str(start.date()), None if end is None or end >= data_end else str(end.date()), float(amount), execution, costs)

inputs: bt.ToolInputs | None = st.session_state.get("backtest_inputs")
if inputs is None:
    st.info("選好設定後按「執行回測」。")
    stop_page()
try:
    run = cached_run(inputs, str(data_end.date()))
except ValueError as exc:
    st.error(str(exc))
    stop_page()

# ---------- 結果 ----------
st.divider()
s = inputs.spec
st.subheader(f"{run.strategy.strategy_name}　vs　基準：{run.benchmark.strategy_name}")
st.caption(f"期間 {run.start:%Y-%m-%d} ～ {run.end:%Y-%m-%d}（{run.years:.1f} 年）｜"
           f"{'單筆' if inputs.mode == 'lump' else '每月'} NT${inputs.amount_twd:,.0f}｜{EXECUTION_LABELS[inputs.execution]}｜"
           f"{bt.COST_LABELS[inputs.costs.preset]}成本"
           + ("｜動能的起始日對到當天或之前最後一個月底" if s.kind == "momentum" else ""))
if s.kind in ("single", "weights"):
    if bt.shows_hindsight_note(s):
        st.caption(bt.HINDSIGHT_WARNING)
    st.page_link(FINDINGS_PAGE, label="看研究結論：哪些差異無法和運氣區分")
for w in bt.warnings_for(run):
    st.warning(w)

v1, v2 = st.columns(2)
currency = v1.radio("幣別", ["TWD", "USD"], horizontal=True, format_func={"TWD": "新台幣", "USD": "美元"}.get)
log = v2.checkbox("對數刻度", value=True)
benchmark_label = f"基準：{run.benchmark.strategy_name}"
units = pd.DataFrame({run.strategy.strategy_name: run.strategy.unit_values(currency),
                      benchmark_label: run.benchmark.unit_values(currency)})
colors = bt.chart_colors(run.strategy.strategy_name, benchmark_label)
st.altair_chart(line_chart(units, "單位淨值（期初 = 1；扣除每月入金的影響，只看投資本身的表現）", "單位淨值", log=log,
                           colors=colors),
                width="stretch")
marks = bt.drawdown_marks(units.iloc[:, 0].dropna())
st.altair_chart(drawdown_chart(units.apply(drawdown_series), marks, "回撤（紅底：策略最大回撤；灰底：策略最長回本期間）",
                               colors=colors),
                width="stretch")

st.markdown(f"**{bt.metrics_title(currency)}**")
table = bt.metrics_table(run, currency, dtb3, cp)
pct = ["年化報酬（時間加權）", "年化波動", "最大回撤", "alpha（年化）"] + [c for c in table.columns if c.startswith("XIRR")]
shown = table.copy()
for c in pct:
    shown[c] = shown[c].map(lambda x: f"{x:.2%}" if pd.notna(x) else "—")
for c in ("Sharpe", "Sortino", "Sharpe 差 z（vs 基準）", "alpha t", "beta"):
    shown[c] = shown[c].map(lambda x: f"{x:.2f}" if pd.notna(x) else "—")
st.dataframe(shown.T, width="stretch")
st.caption("Sharpe 差 z：Memmel 檢定（月超額報酬），|z| < 2 視為與基準無法區分。" + bt.MULTIPLE_TESTING
           + ("　XIRR 是金額加權報酬，會受入金時點影響；比較策略優劣看時間加權。" if inputs.mode == "dca" else ""))

d1, d2 = st.columns(2)
with d1:
    st.markdown("**新台幣報酬拆解**（策略）")
    dec = bt.twd_decomposition(run.strategy)
    st.dataframe(pd.DataFrame({"": [f"{v:+.2%}" for v in dec.values()]}, index=list(dec)), width="stretch")
    st.caption("(1 + 新台幣報酬) = (1 + 美元報酬) × (1 + 匯率影響)，是相乘不是相加。")
with d2:
    st.markdown("**成本明細**（策略，累計）")
    costs_df = bt.cost_table(run.strategy)
    st.dataframe(costs_df, hide_index=True, width="stretch", column_config={
        "金額（新台幣）": st.column_config.NumberColumn(format="%,.0f"),
        "占總成本": st.column_config.NumberColumn(format="percent"),
        "占投入金額（累計）": st.column_config.NumberColumn(format="percent")})

if s.kind == "momentum":
    st.markdown("**這組動能參數在穩健性檢查中的位置（美元 Sharpe）**")
    check = bt.momentum_check(s, load_snapshot(), inputs.costs.preset, run.start, run.end, grid_start, currency)
    for line in check.lines:
        st.markdown(f"- {line}")
    if check.warning:
        st.warning(check.warning)
    st.page_link("views/robustness.py", label="看完整的參數網格與樣本外結果")
