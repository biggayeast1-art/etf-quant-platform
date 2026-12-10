"""2-6 進階指標與無風險利率：每個指標都用手算得出答案的小資料驗證。"""

import math

import numpy as np
import pandas as pd
import pytest

from src.data.rates import clean_dtb3, constant_rf, discount_to_effective, period_rf, usd_rf
from src.metrics.risk import (
    calmar_ratio,
    complete_month_ends,
    downside_deviation,
    longest_recovery,
    monthly_excess,
    ols,
    sharpe_difference_test,
    sharpe_ratio,
    sharpe_standard_error,
    sortino_ratio,
)

# ---------- DTB3 換算 ----------


def test_discount_to_effective_hand():
    # d = 5%：P = 1 − 0.05 × 91/360 = 0.98736111；1/P = 1.01280068；r_eff = 1.01280068^(365/91) − 1 = 5.23413%
    assert 1 - 0.05 * 91 / 360 == pytest.approx(0.98736111, abs=1e-8)
    assert discount_to_effective(5.0) == pytest.approx(0.0523413, abs=1e-7)
    assert discount_to_effective(0.0) == 0.0


def test_period_rf_counts_calendar_days():
    # 週五 → 週一 = 3 個日曆天：(1.0523413)^(3/365) − 1 = 0.0419410%；週一 → 週二 1 天 = 0.0139784%
    dates = pd.to_datetime(["2024-01-05", "2024-01-08", "2024-01-09"])
    rf = period_rf(dates, discount_to_effective(5.0))
    assert np.isnan(rf.iloc[0])
    assert rf.iloc[1] == pytest.approx(0.000419410, abs=1e-9)
    assert rf.iloc[2] == pytest.approx(0.000139784, abs=1e-9)
    # 一整年累計剛好是有效年利率
    year = pd.date_range("2023-01-01", "2024-01-01")
    assert (1 + period_rf(year, 0.05).iloc[1:]).prod() - 1 == pytest.approx(0.05)


def test_usd_rf_uses_rate_known_at_period_start():
    # 1/8 利率從 5% 變成 10%：1/5→1/8 這段用期間起點（1/5）已知的 5%；1/8→1/9 才用 10%
    dtb3 = pd.Series([5.0, 10.0], index=pd.to_datetime(["2024-01-05", "2024-01-08"]))
    dates = pd.to_datetime(["2024-01-05", "2024-01-08", "2024-01-09"])
    rf = usd_rf(dates, dtb3)
    assert rf.iloc[1] == pytest.approx((1 + discount_to_effective(5.0)) ** (3 / 365) - 1)
    assert rf.iloc[2] == pytest.approx((1 + discount_to_effective(10.0)) ** (1 / 365) - 1)


def test_usd_rf_rejects_stale_rate():
    dtb3 = pd.Series([5.0], index=pd.to_datetime(["2024-01-01"]))
    with pytest.raises(ValueError, match="DTB3"):
        usd_rf(pd.to_datetime(["2024-01-20", "2024-01-22"]), dtb3)


def test_constant_rf_zero_and_clean():
    dates = pd.to_datetime(["2024-01-05", "2024-01-08"])
    assert constant_rf(dates).iloc[1] == 0.0
    raw = pd.DataFrame({"observation_date": ["2024-01-01", "2024-01-02", "2024-01-03"], "DTB3": ["5.1", ".", "5.2"]})
    assert clean_dtb3(raw).tolist() == [5.1, 5.2]
    with pytest.raises(ValueError):
        clean_dtb3(pd.DataFrame({"observation_date": ["2024-01-01"], "DTB3": ["520"]}))  # 單位錯（應是百分比）


# ---------- Sharpe、Sortino、Calmar ----------


def test_sharpe_hand():
    # e = [1%, −2%, 3%, 0%, 1%]：平均 0.6%；離差平方和 0.00132，÷4 = 0.00033，標準差 1.816590%
    # Sharpe = 0.006 × 252 ÷ (0.0181659 × √252) = 0.006 ÷ 0.0181659 × √252 = 5.24318
    e = pd.Series([0.01, -0.02, 0.03, 0.0, 0.01])
    assert e.std(ddof=1) == pytest.approx(0.0181659, abs=1e-7)
    assert sharpe_ratio(e) == pytest.approx(5.24318, abs=1e-5)


def test_sortino_uses_all_days():
    # e = [2%, −1%, 3%, −3%, 1%, 0%]，N = 6，平均 0.3333%
    # 正確：下檔偏差 = √((0.01² + 0.03²) ÷ 6) = √(0.001 ÷ 6) = 1.290994%
    #       Sortino = 0.003333 ÷ 0.01290994 × √252 = 4.09878
    e = pd.Series([0.02, -0.01, 0.03, -0.03, 0.01, 0.0])
    assert downside_deviation(e) == pytest.approx(0.01290994, abs=1e-8)
    assert sortino_ratio(e) == pytest.approx(4.09878, abs=1e-5)
    # 錯誤做法：只拿下跌的兩天算標準差 → std([−1%, −3%]) = 1.414214%，和正確的 1.290994% 不同
    wrong = e[e < 0].std(ddof=1)
    assert wrong == pytest.approx(0.01414214, abs=1e-8)
    assert wrong != pytest.approx(downside_deviation(e))
    # 關鍵差異：多加幾天上漲日，正確的下檔偏差會變小（分母 N 變大），錯誤做法完全不變
    more_up = pd.concat([e, pd.Series([0.01] * 6)])
    assert downside_deviation(more_up) == pytest.approx(math.sqrt(0.001 / 12))
    assert more_up[more_up < 0].std(ddof=1) == pytest.approx(wrong)


def test_calmar_hand():
    assert calmar_ratio(0.10, -0.25) == pytest.approx(0.4)
    assert calmar_ratio(0.10, 0.0) == math.inf


# ---------- 最長回本時間 ----------

REC_DATES = pd.date_range("2024-01-01", periods=10)


def test_longest_recovery_recovered():
    # 110（1/2）→ 跌到 90 → 1/5 回到 110：3 天；120（1/6）→ 100 → 1/8 119（未回本，2 天）
    v = pd.Series([100, 110, 90, 105, 110, 120, 100, 119], index=REC_DATES[:8], dtype=float)
    rec = longest_recovery(v)
    assert (rec.days, rec.peak, rec.recovered, rec.trough) == (3, REC_DATES[1], REC_DATES[4], REC_DATES[2])
    assert rec.is_recovered


def test_longest_recovery_unrecovered_at_end():
    # 同上再多兩天仍在 120 之下：1/6 → 1/10 = 4 天 > 3 天 → 最長的是「期末仍未回本」
    v = pd.Series([100, 110, 90, 105, 110, 120, 100, 119, 115, 118], index=REC_DATES, dtype=float)
    rec = longest_recovery(v)
    assert (rec.days, rec.peak, rec.recovered) == (4, REC_DATES[5], None)
    assert not rec.is_recovered


def test_longest_recovery_never_fell():
    v = pd.Series([100, 101, 101, 105], index=REC_DATES[:4], dtype=float)
    assert longest_recovery(v).days == 0


# ---------- 回歸與顯著性 ----------


def test_ols_hand():
    # x = [1,2,3,4]、y = [2,3,5,6]：x̄ = 2.5、ȳ = 4、Sxx = 5、Sxy = 7 → β = 1.4、α = 0.5
    # 殘差 [0.1, −0.3, 0.3, −0.1]，SSR = 0.2，s² = 0.2 ÷ 2 = 0.1
    # se(β) = √(0.1 ÷ 5) = 0.141421；se(α) = √(0.1 × (1/4 + 2.5²/5)) = √0.15 = 0.387298；t(α) = 1.290994
    # SST = 10 → R² = 1 − 0.2/10 = 0.98
    reg = ols(pd.Series([2, 3, 5, 6.0]), pd.Series([1, 2, 3, 4.0]))
    assert (reg.alpha, reg.beta) == (pytest.approx(0.5), pytest.approx(1.4))
    assert reg.se_beta == pytest.approx(0.141421, abs=1e-6)
    assert reg.se_alpha == pytest.approx(0.387298, abs=1e-6)
    assert reg.t_alpha == pytest.approx(1.290994, abs=1e-6)
    assert reg.r2 == pytest.approx(0.98)
    assert reg.alpha_annual == pytest.approx(6.0)  # × 12


def test_ols_perfect_fit():
    rng = np.random.default_rng(1)
    x = pd.Series(rng.normal(0.01, 0.04, 60))
    reg = ols(0.005 + 1.5 * x, x)
    assert (reg.alpha, reg.beta, reg.r2) == (pytest.approx(0.005), pytest.approx(1.5), pytest.approx(1.0))
    self_reg = ols(x, x)  # 對自己回歸：α = 0、β = 1、R² = 1，t 值不可是浮點雜訊
    assert (self_reg.alpha, self_reg.beta, self_reg.r2, self_reg.t_alpha) == (
        pytest.approx(0, abs=1e-15), pytest.approx(1.0), pytest.approx(1.0), 0.0)


def test_sharpe_standard_error_hand():
    # 年報酬估計（q = 1）：√((1 + 0.8²/2) ÷ 10) = √(1.32 ÷ 10) = 0.363318 → 95% 區間 0.0879～1.5121
    se1 = sharpe_standard_error(0.8, 10, periods_per_year=1)
    assert se1 == pytest.approx(0.363318, abs=1e-6)
    assert (0.8 - 1.96 * se1, 0.8 + 1.96 * se1) == (pytest.approx(0.08790, abs=1e-5), pytest.approx(1.51210, abs=1e-5))
    # 日報酬估計（q = 252，本專案的 Sharpe 用日報酬）：√((1 + 0.64/504) ÷ 10) = 0.316428
    assert sharpe_standard_error(0.8, 10) == pytest.approx(0.316428, abs=1e-6)


def test_sharpe_difference_test_hand():
    # a = [2%, 1%, −1%, 3%]：平均 1.25%、標準差 1.707825% → SR_a = 0.731925
    # b = [1%, 2%, −2%, 1%]：平均 0.5%、 標準差 1.732051% → SR_b = 0.288675；相關係數 ρ = 0.732467
    # 變異數 = (2 − 2ρ + ½(SR_a² + SR_b² − 2 SR_a SR_b ρ²)) ÷ 4；z = (SR_a − SR_b) ÷ √變異數 = 1.036695
    a = pd.Series([0.02, 0.01, -0.01, 0.03])
    b = pd.Series([0.01, 0.02, -0.02, 0.01])
    assert np.corrcoef(a, b)[0, 1] == pytest.approx(0.732467, abs=1e-6)
    assert sharpe_difference_test(a, b) == pytest.approx(1.036695, abs=1e-6)
    assert sharpe_difference_test(a, a) == 0.0  # 和自己比 → 0
    assert sharpe_difference_test(b, a) == pytest.approx(-1.036695, abs=1e-6)


# ---------- 月報酬 ----------


def test_monthly_excess_drops_partial_months_and_compounds_rf():
    cal = pd.bdate_range("2024-01-15", "2024-04-10")  # 1 月與 4 月都不完整
    assert complete_month_ends(cal).strftime("%m-%d").tolist() == ["01-31", "02-29", "03-29"]
    values = pd.Series(np.linspace(100, 120, len(cal)), index=cal)
    rf = period_rf(cal, 0.05)
    m = monthly_excess(values, rf, cal)
    assert m.index.strftime("%m-%d").tolist() == ["02-29", "03-29"]  # 1/31 是基準，4 月不完整不算
    # 2 月：月底淨值報酬 − 1/31 → 2/29 的 29 個日曆天無風險報酬 (1.05)^(29/365) − 1
    expected = values["2024-02-29"] / values["2024-01-31"] - 1 - (1.05 ** (29 / 365) - 1)
    assert m.iloc[0] == pytest.approx(expected)


# ---------- 回測結果上的整合 ----------

def _dtb3_for(market):
    return pd.Series(4.0, index=pd.date_range(market.dates[0] - pd.Timedelta(days=10), market.dates[-1]))


def test_result_risk_metrics_use_unit_values_independent_of_contributions():
    from src.backtest.config import ZERO_COSTS, BacktestConfig
    from src.backtest.engine import run_backtest
    from src.backtest.strategy import DollarCostAveraging
    from tests.test_backtest_engine import random_market

    market, _ = random_market(n=500)
    dtb3 = _dtb3_for(market)
    small = run_backtest(DollarCostAveraging("AAA"), market,
                         BacktestConfig(**ZERO_COSTS, initial_capital_twd=0.0, monthly_contribution_twd=10_000))
    large = run_backtest(DollarCostAveraging("AAA"), market,
                         BacktestConfig(**ZERO_COSTS, initial_capital_twd=0.0, monthly_contribution_twd=90_000))
    a, b = small.risk_metrics("USD", small, dtb3=dtb3), large.risk_metrics("USD", small, dtb3=dtb3)
    for key in ("sharpe", "sortino", "calmar", "recovery_days", "beta", "alpha"):
        assert a[key] == pytest.approx(b[key], rel=1e-9, abs=1e-12)
    assert a["cagr"] == small.metrics("USD")["twr_annualized"]


def test_benchmark_self_regression_on_backtest():
    from src.backtest.config import BacktestConfig
    from src.backtest.engine import run_backtest
    from src.backtest.strategy import BuyAndHold
    from tests.test_backtest_engine import random_market

    market, _ = random_market(n=500)
    r = run_backtest(BuyAndHold("AAA"), market, BacktestConfig())
    for currency in ("USD", "TWD"):
        cp = pd.Series(1.5, index=pd.date_range("2019-01-01", "2022-12-01", freq="MS"))
        m = r.risk_metrics(currency, r, dtb3=_dtb3_for(market), cp=cp)
        assert (m["alpha"], m["beta"], m["r2"], m["alpha_t"], m["sharpe_diff_z"]) == (
            pytest.approx(0, abs=1e-12), pytest.approx(1.0), pytest.approx(1.0), 0.0, 0.0)
    assert r.risk_metrics("TWD", rf_twd=0.0)["rf_label"] == "固定 0.00%"


def test_summary_report_helpers():
    from src.backtest.summary_report import label, significant

    assert label("每季再平衡 SPY 60%＋IEF 40%", dca=True) == "定期定額＋每季再平衡 SPY 60%＋IEF 40%"
    assert label("定期定額 SPY 100%", dca=True) == "定期定額 SPY 100%"
    df = pd.DataFrame(
        {"alpha": [0.0, 0.04, 0.01], "alpha t": [0.0, 2.3, 1.2], "beta": [1.0, 1.1, 0.6], "Sharpe 差 z": [0.0, 0.5, -2.1]},
        index=["SPY", "QQQ", "X"],
    )
    sig = significant(df)
    assert sig == ["QQQ：alpha +4.00%（t = +2.30）", "X：Sharpe 與基準差異 z = -2.10"]


def test_complete_month_ends_last_day_rule():
    # 日曆最後一天是月底（回測 end 設在 3/29，下一個營業日 4/1 跨月）→ 3 月算完整
    cal = pd.bdate_range("2024-01-15", "2024-03-29")
    assert complete_month_ends(cal).strftime("%m-%d").tolist() == ["01-31", "02-29", "03-29"]
    # 只到 3/27（下一個營業日 3/28 同月）→ 3 月不完整
    cal = pd.bdate_range("2024-01-15", "2024-03-27")
    assert complete_month_ends(cal).strftime("%m-%d").tolist() == ["01-31", "02-29"]


# ---------- 新台幣無風險利率：商業本票 31～90 天（2-8） ----------

def test_clean_cp_parses_roc_free_monthly_csv():
    from src.data.rates import CP_COLUMN, clean_cp

    raw = pd.DataFrame({"月": ["2026M09", "2026M10", "2026M08"], CP_COLUMN: ["1.84", "1.82", "-"], "其他": ["1", "2", "3"]})
    cp = clean_cp(raw)
    assert list(cp.index) == [pd.Timestamp("2026-09-01"), pd.Timestamp("2026-10-01")]  # "-" 丟掉、排序
    assert cp.tolist() == [1.84, 1.82]
    with pytest.raises(ValueError, match="必要欄位"):
        clean_cp(raw.drop(columns=[CP_COLUMN]))
    with pytest.raises(ValueError, match="月份格式"):
        clean_cp(raw.assign(月=["2026-09", "2026M10", "2026M08"]))


def test_simple_to_effective_hand():
    from src.data.rates import simple_to_effective

    # r = 1.82%：91 天報酬 = 0.0182 × 91/365 = 0.45375%；有效年利率 = 1.0045375^(365/91) − 1 = 1.83247%
    assert 0.0182 * 91 / 365 == pytest.approx(0.0045375342)
    assert simple_to_effective(1.82) == pytest.approx(0.0183247070, rel=1e-8)
    assert simple_to_effective(0.0) == 0.0


def test_twd_rate_uses_previous_month_average():
    from src.data.rates import simple_to_effective, twd_rate_known_on, twd_rf

    cp = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2026-01-01", "2026-02-01", "2026-03-01"]))
    dates = pd.to_datetime(["2026-02-27", "2026-03-02", "2026-03-31", "2026-04-01"])
    known = twd_rate_known_on(dates, cp)
    # 2 月用 1 月平均、3 月用 2 月平均、4 月用 3 月平均（不用當月，因為月底後才公布）
    assert known.tolist() == [1.0, 2.0, 2.0, 3.0]
    rf = twd_rf(dates, cp)
    # 2/27 → 3/2：期間起點在 2 月 → 用 1 月的 1.0%，共 3 個日曆天
    assert rf.iloc[1] == pytest.approx((1 + simple_to_effective(1.0)) ** (3 / 365) - 1)
    # 3/31 → 4/1：起點在 3 月 → 用 2 月的 2.0%
    assert rf.iloc[3] == pytest.approx((1 + simple_to_effective(2.0)) ** (1 / 365) - 1)


def test_twd_rate_stale_limit():
    from src.data.rates import twd_rate_known_on, twd_rf

    cp = pd.Series([1.0], index=pd.to_datetime(["2026-01-01"]))
    # 可用的是「當月之前 3 個月內」最新的月平均（M−1 ～ M−3）：只有 1 月的資料時
    # 2～4 月可用（1 月 = M−1 ～ M−3），5 月不可（1 月已是 M−4）
    known = twd_rate_known_on(pd.to_datetime(["2026-02-15", "2026-04-30", "2026-05-01"]), cp)
    assert known.iloc[0] == 1.0 and known.iloc[1] == 1.0 and np.isnan(known.iloc[2])
    with pytest.raises(ValueError, match="請先更新"):
        twd_rf(pd.to_datetime(["2026-05-15", "2026-05-16"]), cp)
    with pytest.raises(ValueError, match="請先更新"):  # 資料開始之前也不可用
        twd_rf(pd.to_datetime(["2025-06-15", "2025-06-16"]), cp)


def test_twd_label_and_default_uses_cp():
    from src.backtest.config import BacktestConfig
    from src.backtest.engine import run_backtest
    from src.backtest.strategy import BuyAndHold
    from tests.test_backtest_engine import random_market

    market, _ = random_market(n=300)
    r = run_backtest(BuyAndHold("AAA"), market, BacktestConfig())
    cp = pd.Series(2.0, index=pd.date_range("2019-01-01", "2022-12-01", freq="MS"))
    with_cp = r.risk_metrics("TWD", cp=cp)
    zero = r.risk_metrics("TWD", rf_twd=0.0)
    assert with_cp["rf_label"] == "商業本票 31～90 天"
    assert with_cp["sharpe"] < zero["sharpe"]  # 扣掉正的無風險利率，Sharpe 變小
