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
    assert not at.info  # 頁首提示框已拿掉
    page_at = AppTest.from_file(str(MAIN), default_timeout=180).run().switch_page(f"views/{name}.py").run()
    footer = next(e.proto.body for e in page_at.get("html") if e.proto.body.startswith("<footer"))
    assert "價格截至" in footer and "結果版本" in footer  # 資料日期與結果版本放頁尾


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
    assert any("後見之明偏誤" in c.value for c in at.caption)  # 灰色說明文字，不是黃框
    assert not any("後見之明" in w.value for w in at.warning)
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
    assert any("在穩健性檢查中的位置" in m.value and "美元 Sharpe" in m.value for m in at.markdown)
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


# ---------- 規劃工具（3-4）：只讀 results/，部署時不需要 data/ ----------
def planning_page() -> AppTest:
    at = AppTest.from_file(str(MAIN), default_timeout=180).run().switch_page("views/planning.py").run()
    assert not at.exception, at.exception
    return at


def html_text(at: AppTest) -> str:
    return "".join(e.proto.body for e in at.get("html"))


def test_planning_page_default_matches_design():
    at = planning_page()
    body = html_text(at)
    for text in ("每月定期定額的歷史結果", "① 結果範圍", "每月 1 萬、10 年共投入 120 萬，最後帳戶總值落在 113 萬～283 萬",
                 "最差：2000 年 7 月開始", "最好：2016 年 6 月開始", "202 個開始時間中有 7 個",
                 "投資越久，範圍越往上移（帳戶總值是投入本金的幾倍）", "0.92／1.05／1.14", "0.94／1.76／2.35",
                 "② 用哪種方式買", "每月 1 萬：歷史試算中，複委託買 VOO 的成本最低", "每年少約 0.5 個百分點（每月 1 萬時）",
                 "若美國股息稅降到 15%，途徑 1 在任何金額的成本都最低。",
                 "③ 遺產稅提醒：每月 1 萬，以 2015 年 12 月開始投資計算，約 8.4 年後超過 6 萬美元", "市場表現不同，需要的時間也會不同", "不是未來的機率", "20 年期有 82 個開始時間"):
        assert text in body, text
    assert not at.warning and not at.info  # 舊頁頂端的提示框已拿掉；免責聲明在頁尾
    footer = next(b for b in (e.proto.body for e in at.get("html")) if b.startswith("<footer"))
    assert "金額為名目新台幣，未扣除通膨" in footer and "以 S&amp;P 500 ETF（SPY）推估" in footer
    assert "資料：Yahoo Finance" not in footer  # 規劃工具用自己的頁尾（同設計圖）


def test_planning_page_amount_changes_range_route_and_estate():
    at = planning_page()
    at.segmented_control(key="plan_amount").set_value(50_000.0).run()
    assert not at.exception, at.exception
    body = html_text(at)
    assert "每月 5 萬、10 年共投入 600 萬，最後帳戶總值落在 564 萬～1,413 萬" in body
    assert "每月 5 萬：複委託買 VOO 和海外券商買 CSPX 差不多" in body  # 差距 < 0.1 個百分點
    assert "約 2.6 年後超過 6 萬美元" in body
    at.segmented_control(key="plan_amount").set_value(200_000.0).run()
    assert "每月 20 萬：歷史試算中，海外券商買 CSPX 的成本最低" in html_text(at)


def test_planning_page_short_horizon_uses_bad_mid_good():
    at = planning_page()
    at.segmented_control(key="plan_years").set_value(3).run()
    assert not at.exception, at.exception
    body = html_text(at)
    head = body[body.index("① 結果範圍"):body.index("投資越久")]
    assert "八成的開始時間，最後帳戶總值落在" in head and "壞：第 10 百分位" in head and "好：第 90 百分位" in head
    assert "最差" not in head and "最好" not in head
    assert 'ui-mult-row ui-selected"><span class="ui-mult-label">3 年' in body  # 醒目的那一列跟著年數


def test_planning_details_keep_old_page_content():
    from src.web.planning import ESTATE_TAX_NOTE, ONE_YEAR_ROUTE_NOTE

    at = planning_page()
    markdown = " ".join(m.value for m in at.markdown)
    captions = " ".join(c.value for c in at.caption)
    assert ESTATE_TAX_NOTE in markdown and "不是一般適用的門檻" in markdown
    assert "大約每月數萬元以上，途徑 3 才有優勢" in markdown
    assert "不是精確門檻" in captions and any("差不多" in c.value and "匯率" in c.value for c in at.caption)
    estate = next(m.value for m in at.markdown if "持有超過 6 萬美元的時間" in m.value)
    assert estate.count("\n- ") == 6  # 每月 1～20 萬都會超過
    assert "docs/PLAN.md" not in markdown  # 詳細記錄已移到 RESEARCH_LOG.md
    assert ONE_YEAR_ROUTE_NOTE not in captions
    at.radio(key="range_route").set_value("route3").run()
    assert ONE_YEAR_ROUTE_NOTE in [c.value for c in at.caption]
    at.radio(key="range_mode").set_value("lump").run()
    at.radio(key="amount_mode").set_value("lump").run()
    next(r for r in at.radio if r.label == "途徑 1 的股息預扣稅").set_value(0.15).run()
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


def test_price_pages_explain_when_no_prices(tmp_path):
    """部署後下載不到任何價格（斷網或被 Yahoo 限流）、主機上也沒有檔案：回測工具與篩選器顯示確認過的說明，
    匯率與利率改用 backup_data/。子程序在沒有 data/ 的副本裡、ETF_NO_DOWNLOAD=1 下執行。"""
    import os
    import shutil
    import subprocess
    import sys

    from app.market_data import NO_PRICES_BACKTEST, NO_PRICES_SCREENER

    root = Path(__file__).resolve().parents[1]
    proj = tmp_path / "proj"
    for name in ("app", "src", "results", "backup_data"):
        shutil.copytree(root / name, proj / name, ignore=shutil.ignore_patterns("__pycache__"))
    runner = tmp_path / "runner.py"
    runner.write_text(
        "import json, os, sys\n"
        "from streamlit.testing.v1 import AppTest\n"
        "out = {}\n"
        "for name in ('backtest', 'screener'):\n"
        "    at = AppTest.from_file(os.path.join(sys.argv[1], 'app', 'views', name + '.py'), default_timeout=120).run()\n"
        "    out[name] = {'exception': bool(at.exception), 'errors': [e.value for e in at.error]}\n"
        "print(json.dumps(out, ensure_ascii=False))\n",
        encoding="utf-8",
    )
    env = dict(os.environ, PYTHONPATH=str(proj), ETF_NO_DOWNLOAD="1", PYTHONIOENCODING="utf-8")
    done = subprocess.run([sys.executable, str(runner), str(proj)], cwd=proj, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=600)
    assert done.returncode == 0, done.stderr
    import json

    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["backtest"] == {"exception": False, "errors": [NO_PRICES_BACKTEST]}
    assert out["screener"] == {"exception": False, "errors": [NO_PRICES_SCREENER]}
    assert NO_PRICES_BACKTEST.startswith("暫時下載不到價格資料，回測工具目前無法使用。")


# ---------- 3-4 網站架構：頂部導覽列五項 ----------
def footers(at: AppTest) -> list[str]:
    return [e.proto.body for e in at.get("html") if e.proto.body.startswith("<footer")]


@pytest.mark.parametrize("view", ["home", "planning", "backtest", "screener", "findings", "robustness"])
def test_every_page_has_one_footer(view):
    """每一頁都剛好一個頁尾，包含提早停止的頁面（回測工具還沒按「執行回測」、讀不到資料時）。"""
    at = AppTest.from_file(str(MAIN), default_timeout=180).run()
    if view != "home":
        at = at.switch_page(f"views/{view}.py").run()
    assert not at.exception, (view, at.exception)
    found = footers(at)
    assert len(found) == 1, (view, len(found))
    assert "方法與原始碼（GitHub）" in found[0]
    if view not in ("findings", "robustness"):  # 全站共用的頁尾不放日期；研究頁用自己的頁尾，放結果版本與資料日期
        assert "價格截至" not in found[0]


def test_views_do_not_call_st_stop():
    """直接 st.stop() 會跳過 main.py 的頁尾；提早停止一律用 app.ui.stop_page()。"""
    views = Path(__file__).resolve().parents[1] / "app" / "views"
    offenders = [f.name for f in views.glob("*.py") if "st.stop(" in f.read_text(encoding="utf-8")]
    assert offenders == []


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


# ---------- 3-4 首頁 ----------
def test_home_page_text_and_numbers():
    at = AppTest.from_file(str(MAIN), default_timeout=180).run()  # 預設頁是首頁
    assert not at.exception, at.exception
    body = "".join(e.proto.body for e in at.get("html"))
    for text in ("台灣人買美股 ETF，<br>該在意的是哪些事", "什麼時候開始、放多久，影響最大",
                 "年化報酬可以差到 <strong class=\"ui-strong\">17.6 個百分點</strong>", "差距只有 0.4～0.6 個百分點",
                 "投資 10 年，開始時間和購買途徑各差多少", "共 202 個", "長期持續的投入，對結果的影響最大",
                 "想看看自己的情況"):
        assert text in body, text
    assert "width: 3.5%" in body and "width: 2.2%" in body


def test_home_button_goes_to_planning():
    at = AppTest.from_file(str(MAIN), default_timeout=180).run()
    at.button(key="go_planning").click().run()
    assert not at.exception, at.exception
    assert "每月定期定額的歷史結果" in html_text(at)
