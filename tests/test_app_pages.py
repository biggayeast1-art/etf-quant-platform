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


# ---------- 投資規劃頁（3-3）：只讀 results/，部署時不需要 data/ ----------
def test_planning_page_renders_with_required_notes():
    from src.web.planning import REQUIRED_NOTES

    at = page("planning").run()
    assert not at.exception, at.exception
    warning = " ".join(w.value for w in at.warning)
    for note in REQUIRED_NOTES:
        assert note in warning
    captions = " ".join(c.value for c in at.caption)
    assert "不是精確門檻" in captions  # 損益兩平點以範圍呈現
    from src.web.planning import ESTATE_TAX_NOTE
    assert any(ESTATE_TAX_NOTE in m.value for m in at.markdown)
    assert all("稅率 18%～40%）" not in m.value for m in at.markdown)  # 舊寫法（把 6 萬美元當成整體稅率門檻）已移除
    estate = [w.value for w in at.warning if "美國遺產稅提醒" in w.value]
    markdown = " ".join(m.value for m in at.markdown)
    assert "大約每月數萬元以上，途徑 3 才有優勢" in markdown and "不是一般適用的門檻" in markdown
    assert any("差不多" in c.value and "匯率" in c.value for c in at.caption)
    assert len(estate) == 1 and estate[0].count("\n- ") == 6  # 合併成一個框；每月 1～20 萬都會超過 6 萬美元


def test_planning_page_switch_route_and_tax():
    from src.web.planning import ONE_YEAR_ROUTE_NOTE

    at = page("planning").run()
    assert ONE_YEAR_ROUTE_NOTE not in [c.value for c in at.caption]  # 預設途徑 1，不顯示途徑比較的提醒
    at.radio(key="range_route").set_value("route3").run()
    assert not at.exception, at.exception
    assert ONE_YEAR_ROUTE_NOTE in [c.value for c in at.caption]
    at.radio(key="range_mode").set_value("lump").run()
    at.radio(key="amount_mode").set_value("lump").run()
    at.radio(key="ratio_mode").set_value("lump").run()
    assert not at.exception, at.exception


def test_pages_work_without_data_folder(tmp_path):
    """把 app/、src/、results/ 複製到沒有 data/ 的資料夾，在子程序跑研究與規劃頁（網路導向無效的 proxy，
    頁面若偷偷讀價格或下載資料會失敗）。部署到 Streamlit Community Cloud 時就是這個情況。"""
    import os
    import shutil
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    proj = tmp_path / "proj"
    ignore = shutil.ignore_patterns("__pycache__")
    for name in ("app", "src", "results"):
        shutil.copytree(root / name, proj / name, ignore=ignore)
    runner = tmp_path / "runner.py"
    runner.write_text(
        "import os, sys\n"
        "import src\n"
        "root = os.path.normcase(os.path.realpath(sys.argv[1]))\n"
        "assert os.path.normcase(os.path.realpath(src.__file__)).startswith(root), src.__file__\n"
        "from streamlit.testing.v1 import AppTest\n"
        "for name in ('home', 'planning', 'findings', 'robustness'):\n"
        "    at = AppTest.from_file(os.path.join(sys.argv[1], 'app', 'views', name + '.py'), default_timeout=120).run()\n"
        "    if at.exception:\n"
        "        print('EXCEPTION', name, at.exception)\n"
        "        sys.exit(1)\n"
        "print('OK')\n",
        encoding="utf-8",
    )
    env = dict(os.environ, PYTHONPATH=str(proj), HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
               NO_PROXY="", PYTHONIOENCODING="utf-8")
    done = subprocess.run([sys.executable, str(runner), str(proj)], cwd=proj, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "OK" in done.stdout
    assert not (proj / "data").exists()  # 沒有任何頁面建立 data/（下載快取）


# ---------- 3-4 網站架構：頂部導覽列五項 ----------
def test_main_navigation_and_footer():
    at = AppTest.from_file(str(MAIN), default_timeout=180).run()
    assert not at.exception, at.exception
    assert any("首頁內容製作中" in c.value for c in at.caption)  # 預設頁是首頁
    assert any("方法與原始碼（GitHub）" in getattr(e, "proto", None).body for e in at.get("html")
               if "ui-footer" in getattr(e, "proto", None).body)
    for view in ("planning", "backtest", "screener", "findings", "robustness"):
        page = AppTest.from_file(str(MAIN), default_timeout=180).run().switch_page(f"views/{view}.py").run()
        assert not page.exception, (view, page.exception)


def test_main_navigation_layout():
    """五項：首頁、規劃工具、回測工具、ETF 篩選器，以及「研究方法」分組（研究結論、穩健性檢查）。"""
    import ast
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    pages = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "pages":
            for k, v in zip(node.value.keys, node.value.values):
                pages[k.value] = [kw.value.value for call in v.elts for kw in call.keywords if kw.arg == "title"]
    assert pages == {"": ["首頁", "規劃工具", "回測工具", "ETF 篩選器"], "研究方法": ["研究結論", "穩健性檢查"]}
    assert 'position="top"' in MAIN.read_text(encoding="utf-8")
