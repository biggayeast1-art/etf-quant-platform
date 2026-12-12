"""研究結果版本與結論檢查（2-8）：進 Git 的 results/ 必須完整、文字與 claims 一致、claims 全部通過。"""

import json
import re
import shutil

import pandas as pd
import pytest

from src.research import snapshot as snap_mod
from src.research.claims import CLAIMS, KINDS, check_all
from src.research.snapshot import DRAFT_MARK, FILES, current_version, load, use


def test_current_version_is_complete():
    snap = load()
    assert snap.version == current_version()
    for name in FILES + ["manifest.json", "findings.md"]:
        assert (snap.path / name).exists(), name
    data = snap.manifest["data"]
    for key in ("prices_end", "dtb3_end", "twd_cp_end"):
        assert data[key]  # 頁面要顯示資料截至日期
    assert DRAFT_MARK not in snap.findings()


def test_every_claim_has_text_and_every_text_has_claim():
    text = load().findings()
    ids_in_text = re.findall(r"^## \[([\w-]+)\]", text, flags=re.M)
    assert sorted(ids_in_text) == sorted(c.id for c in CLAIMS)
    assert all(c.kind in KINDS for c in CLAIMS)
    assert len({c.id for c in CLAIMS}) == len(CLAIMS)


def test_all_claims_pass_on_current_version():
    failed = [(r.claim.id, r.detail) for r in check_all(load()) if not r.passed]
    assert failed == []


@pytest.fixture
def copied(tmp_path):
    src = load()
    dst = tmp_path / src.version
    shutil.copytree(src.path, dst)
    (tmp_path / "CURRENT").write_text(src.version, encoding="utf-8")
    return tmp_path, src.version


def test_claim_fails_when_data_contradicts_it(copied):
    root, version = copied
    path = root / version / "robustness_rolling.csv"
    r = pd.read_csv(path, encoding="utf-8-sig")
    # 假設某個不含 2008 的起點，絕對動能讓回撤大幅改善 → 「只對緩慢空頭有效」不再成立
    row = (r["策略"] == "動能＋絕對動能") & (r["起點"] == 2015) & (r["成本"] == "mainstream")
    r.loc[row, "最大回撤"] = -0.10
    r.to_csv(path, index=False, encoding="utf-8-sig")
    results = {x.claim.id: x for x in check_all(load(version, root))}
    assert not results["abs-momentum"].passed
    assert results["tax"].passed  # 其他結論不受影響


def test_use_refuses_draft_and_failed_claims(copied):
    root, version = copied
    findings = root / version / "findings.md"
    original = findings.read_text(encoding="utf-8")
    findings.write_text(DRAFT_MARK + "\n" + original, encoding="utf-8")
    with pytest.raises(ValueError, match="草稿"):
        use(version, root)
    findings.write_text(original, encoding="utf-8")
    path = root / version / "robustness_6040.csv"
    sens = pd.read_csv(path, encoding="utf-8-sig")
    sens.loc[0, "Sharpe"] += 1.0  # 讓再平衡方式的差距變大
    sens.to_csv(path, index=False, encoding="utf-8-sig")
    with pytest.raises(ValueError, match="rebalance"):
        use(version, root)


def test_build_refuses_to_overwrite(copied):
    root, version = copied
    with pytest.raises(FileExistsError, match="不可覆蓋"):
        snap_mod.build(version, results_dir=root)


class _Reached(Exception):
    pass


@pytest.mark.parametrize("dirty", [True, None])  # None = 無法確認 git 狀態
def test_build_refuses_dirty_worktree_unless_allowed(tmp_path, monkeypatch, dirty):
    from src.backtest import summary_report

    monkeypatch.setattr(snap_mod, "git_state", lambda: ("abc123", dirty))
    with pytest.raises(RuntimeError, match="--allow-dirty"):
        snap_mod.build("v9", results_dir=tmp_path)

    def reached(argv):
        raise _Reached

    monkeypatch.setattr(summary_report, "main", reached)  # 不真的重跑報告，只確認通過了檢查
    with pytest.raises(_Reached):
        snap_mod.build("v9", workers=1, results_dir=tmp_path, allow_dirty=True)
    assert not (tmp_path / "v9").exists()


def test_build_allows_clean_worktree(tmp_path, monkeypatch):
    from src.backtest import summary_report

    monkeypatch.setattr(snap_mod, "git_state", lambda: ("abc123", False))

    def reached(argv):
        raise _Reached

    monkeypatch.setattr(summary_report, "main", reached)
    with pytest.raises(_Reached):
        snap_mod.build("v9", workers=1, results_dir=tmp_path)


def test_manifest_is_json():
    m = json.loads((load().path / "manifest.json").read_text(encoding="utf-8"))
    assert m["version"] == load().version


def test_qqq_claim_fails_when_another_strategy_is_significant_in_both_currencies(copied):
    root, version = copied
    for currency in ("USD", "TWD"):
        path = root / version / f"summary_20y_{currency}.csv"
        t = pd.read_csv(path, encoding="utf-8-sig", index_col=0)
        t.loc["買進持有 SPY 60%＋IEF 40%", "alpha t"] = 2.5
        t.to_csv(path, encoding="utf-8-sig")
    results = {x.claim.id: x for x in check_all(load(version, root))}
    assert not results["qqq"].passed


def test_claim_details_are_human_readable():
    from src.research.claims import _pct

    assert _pct(-0.00001, 2, signed=True) == "0.00%"
    assert _pct(0.0034, 2, signed=True) == "+0.34%"
    for r in check_all(load()):
        for bad in ("True", "False", "[", "]", "'", "-0.00%", "+0.00%"):
            assert bad not in r.detail, (r.claim.id, bad, r.detail)


def test_counts_name_their_units():
    """滾動起點表的每一列是「策略 × 起點 × 成本情境」：計數要說清楚單位，不能寫成「起點 6 個」。"""
    details = {r.claim.id: r.detail for r in check_all(load())}
    assert "3 個起點（2006、2007、2008 年）× 2 種成本情境" in details["momentum-vs-equal"]
    assert "3 個策略 × 11 個起點 × 2 種成本情境" in details["tax"]
    assert "3 個起點 × 2 種成本情境" in details["abs-momentum"]
    assert "網格：72 組參數 × 2 種成本情境" in details["momentum-cost"]


def test_one_minute_summary_has_no_jargon():
    """一分鐘摘要給一般投資人：3～5 句、不出現 z、t、alpha 等統計術語（技術細節留在各卡片）。"""
    from src.web.research import one_minute_summary

    summary = one_minute_summary(load().findings())
    assert summary is not None
    lines = [x for x in summary.splitlines() if x.strip()]
    assert 3 <= len(lines) <= 5
    for term in ("alpha", "Sharpe", "|z|", "|t|", " z ", " t ", "t 值", "檢定", "Memmel", "beta"):
        assert term not in summary, term


def test_current_version_built_from_clean_commit():
    m = load().manifest
    assert m.get("git_dirty") is False and "未提交" not in m["git_commit"]


def test_one_minute_summary_numbers_match_current_version():
    """摘要裡的數字不在 claims 的條件中，改由這裡從版本資料重算：新版本沿用舊文字時，數字變了會失敗。"""
    from src.research.claims import PASSIVE
    from src.web.research import one_minute_summary

    snap = load()
    summary = one_minute_summary(snap.findings())
    r = snap.table("robustness_rolling.csv")
    x = r[r["策略"].isin(PASSIVE)]
    tax, other = x["預扣稅占比"], 1 - x["預扣稅占比"]
    assert f"{tax.min():.0%}".rstrip("%") + "～" + f"{tax.max():.0%}" in summary
    assert f"{other.min():.0%}".rstrip("%") + "～" + f"{other.max():.0%}" in summary
    g = snap.table("robustness_grid.csv", index_col=0)
    ranks = sorted(int(v.loc[v["樣本內排名"] == 1, "樣本外排名"].iloc[0]) for _, v in g.groupby("成本"))
    assert f"72 組中的第 {ranks[0]}～{ranks[-1]} 名" in summary
    spy = r[(r["策略"] == "SPY 買進持有") & (r["成本"] == "mainstream")]
    shallower = int((spy["最大回撤（新台幣）"] > spy["最大回撤"]).sum())
    assert f"{len(spy)} 個起點中有 {shallower} 個" in summary


def test_drawdown_gaps_are_in_percentage_points():
    """兩個回撤相減是「百分點」，不是 %（-30% 變 -20% 是改善 10 個百分點，不是 10%）。"""
    details = {r.claim.id: r.detail for r in check_all(load())}
    for cid in ("abs-momentum", "fx-cushion"):
        assert "個百分點" in details[cid] and "%～" not in details[cid], details[cid]


def test_total_cost_definition_excludes_expense_ratio():
    """「總成本」的範圍要寫清楚：交易成本、換匯價差、預扣稅，不含已反映在價格中的內扣費用（管理費）。
    v4 起摘要刪掉這句定義（TEXT_CHANGES 第 3 條），定義只留在結論「tax」的內文。"""
    from src.web.research import one_minute_summary, split_findings

    text = load().findings()
    _, sections = split_findings(text)
    for word in ("總成本", "手續費", "滑價", "換匯價差", "股息預扣稅", "不含", "內扣費用（管理費）"):
        assert word in sections["tax"][1], word
    summary = one_minute_summary(text)
    assert "總成本" in summary and "內扣費用" not in summary
