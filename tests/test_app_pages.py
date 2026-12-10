"""網站頁面的冒煙測試：每一頁都能打開、沒有例外（Streamlit 內建的 AppTest，不開瀏覽器）。"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

TIMEOUT = 60
VIEWS = Path(__file__).resolve().parents[1] / "app" / "views"


def page(name: str) -> AppTest:
    return AppTest.from_file(str(VIEWS / f"{name}.py"), default_timeout=TIMEOUT)


@pytest.mark.parametrize("name", ["findings", "robustness"])
def test_research_pages_render(name):
    at = page(name).run()
    assert not at.exception, at.exception
    assert any("資料" in i.value and "版本" in i.value for i in at.info)  # 顯示資料截至日期與版本


def test_findings_page_groups_and_status():
    at = page("findings").run()
    headers = [h.value for h in at.header]
    assert any("穩健的結論" in h for h in headers)
    assert not any("確定的結論" in h for h in headers)
    assert any("無法和運氣區分" in h for h in headers)
    assert any("觀察到的現象" in h for h in headers)
    assert not at.error  # 目前版本所有結論檢查都通過


def test_robustness_page_switch_preset():
    at = page("robustness").run()
    at.radio[0].set_value("conservative").run()
    assert not at.exception, at.exception


DATA = (Path(__file__).resolve().parents[1] / "data" / "prices" / "SPY.csv").exists()
MAIN = Path(__file__).resolve().parents[1] / "app" / "main.py"


def backtest_page() -> AppTest:
    at = AppTest.from_file(str(MAIN), default_timeout=180).run()
    return at.switch_page("views/backtest.py").run()


def submit(at: AppTest) -> AppTest:
    next(b for b in at.button if b.label == "執行回測").click().run()
    assert not at.exception, at.exception
    return at


@pytest.mark.skipif(not DATA, reason="需要本地價格資料")
def test_backtest_page_weights_shows_hindsight_warning():
    at = backtest_page()
    assert not at.exception, at.exception
    at.radio[0].set_value("weights").run()
    at = submit(at)
    assert any("後見之明偏誤" in w.value for w in at.warning)
    assert any("績效指標（新台幣計價" in m.value and "商業本票" in m.value for m in at.markdown)
    at.radio[0].set_value("single").run()  # 換策略類型不會讓舊結果消失或出錯
    assert not at.exception


@pytest.mark.skipif(not DATA, reason="需要本地價格資料")
def test_backtest_page_momentum_dca_shows_grid_check():
    at = backtest_page()
    at.radio[0].set_value("momentum").run()
    at.radio[1].set_value("dca").run()
    assert next(c for c in at.checkbox if c.label == "每月調回等權重").disabled  # 定期定額不能選不重設
    at = submit(at)
    assert any("2-7" in m.value and "美元 Sharpe" in m.value for m in at.markdown)
    assert any("不可直接比較" in m.value for m in at.markdown)  # 預設幣別是新台幣
    assert not any("後見之明" in w.value for w in at.warning)


@pytest.mark.skipif(not DATA, reason="需要本地價格資料")
def test_backtest_page_custom_period():
    at = backtest_page()
    at.radio[0].set_value("weights").run()
    at.radio[2].set_value("custom").run()  # 期間：自訂（預設 2010-01-01 起；不合法輸入的錯誤訊息由 test_web_backtest 測）
    at = submit(at)
    assert not at.exception


def test_findings_page_summary_and_github_link():
    at = page("findings").run()
    assert any(h.value == "一分鐘摘要" for h in at.subheader)
    text = " ".join(m.value for m in at.markdown)
    assert "github.com/biggayeast1-art/etf-quant-platform/blob/main/src/research/claims.py" in text
