"""研究結果的固定版本（2-8）：把 2-6 總表與 2-7 穩健性檢查的結果存成 results/<版本>/，會進 Git。

為什麼要固定版本：
    研究結論頁的文字是人寫的、根據某一天的資料。資料更新後重跑，數字會變，文字可能不再成立。
    所以網頁只讀 results/CURRENT 指定的版本；新資料要產生新版本（不覆蓋舊的），
    跑 claims 檢查、人工確認文字仍成立後，才手動切換 CURRENT。

指令：
    產生新版本：.venv\\Scripts\\python -m src.research.snapshot build v2（工作目錄須已 commit；否則加 --allow-dirty）
    切換版本：  .venv\\Scripts\\python -m src.research.snapshot use v2（claims 全部通過、文字已確認才可以）
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = PROJECT_ROOT / "results"
REPORT_DIR = PROJECT_ROOT / "data" / "reports"
FINDINGS = "findings.md"
DRAFT_MARK = "<!-- 草稿：尚未確認 -->"

SUMMARY_FILES = [
    f"summary_{kind}{y}y_{c}.csv"
    for kind in ("", "momentum_vs_equal_", "curves_")
    for y in (10, 20)
    for c in ("USD", "TWD")
]
ROBUSTNESS_FILES = [
    "robustness_grid.csv", "robustness_rolling.csv", "robustness_leave_one_out.csv",
    "robustness_6040.csv", "robustness_tests.csv",
]
FILES = SUMMARY_FILES + ROBUSTNESS_FILES


@dataclass
class Snapshot:
    version: str
    path: Path
    manifest: dict

    def table(self, name: str, **kwargs) -> pd.DataFrame:
        file = self.path / name
        if not file.exists():
            raise FileNotFoundError(f"版本 {self.version} 沒有 {name}")
        return pd.read_csv(file, encoding="utf-8-sig", **kwargs)

    def summary(self, years: int, currency: str) -> pd.DataFrame:
        return self.table(f"summary_{years}y_{currency}.csv", index_col=0)

    def curves(self, years: int, currency: str) -> pd.DataFrame:
        df = self.table(f"summary_curves_{years}y_{currency}.csv", index_col=0, parse_dates=[0])
        return df

    def findings(self) -> str:
        return (self.path / FINDINGS).read_text(encoding="utf-8")


def current_version(results_dir: Path = RESULTS_DIR) -> str:
    return (Path(results_dir) / "CURRENT").read_text(encoding="utf-8").strip()


def load(version: str | None = None, results_dir: Path = RESULTS_DIR) -> Snapshot:
    version = version or current_version(results_dir)
    path = Path(results_dir) / version
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    return Snapshot(version, path, manifest)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, check=True).stdout.strip()


def git_state() -> tuple[str, bool | None]:
    """(目前 commit, 是否有未提交的修改)；沒有 git 時回傳 ("unknown", None)。"""
    try:
        return _git("rev-parse", "HEAD"), bool(_git("status", "--porcelain"))
    except (OSError, subprocess.CalledProcessError):
        return "unknown", None


def data_dates() -> dict[str, str]:
    """各資料的最後日期（研究結論依據的資料截至日）。"""
    from src.backtest.market import load_market
    from src.data.rates import get_cp, get_dtb3

    market = load_market(["SPY"])
    return {
        "prices_end": str(market.dates[-1].date()),
        "dtb3_end": str(get_dtb3().index[-1].date()),
        "twd_cp_end": f"{get_cp().index[-1]:%Y-%m}",
    }


def build(version: str, workers: int | None = None, results_dir: Path = RESULTS_DIR, allow_dirty: bool = False) -> Path:
    """重跑 2-6 總表與 2-7 穩健性檢查，存成新版本。已存在的版本不可覆蓋。

    預設要求工作目錄乾淨（沒有未提交的修改）：manifest 記錄的 commit 才能完整重現這個版本。
    """
    from src.backtest import robustness_report, summary_report
    from src.backtest.robustness import default_workers

    target = Path(results_dir) / version
    if target.exists():
        raise FileExistsError(f"{target} 已存在：版本不可覆蓋，請用新的版本名稱")
    commit, dirty = git_state()
    if dirty is not False and not allow_dirty:
        reason = "有未提交的修改" if dirty else "無法確認 git 狀態"
        raise RuntimeError(f"工作目錄{reason}：先 commit，結果才能用 commit 重現；確定要產生的話加 --allow-dirty")
    workers = workers or default_workers()
    started = datetime.now()
    summary_report.main([])
    robustness_report.main(["--workers", str(workers)])
    target.mkdir(parents=True)
    for name in FILES:
        shutil.copy2(REPORT_DIR / name, target / name)
    manifest = {
        "version": version,
        "created_at": started.isoformat(timespec="seconds"),
        "data": data_dates(),
        "git_commit": commit + ("（有未提交的修改）" if dirty else ""),
        "git_dirty": dirty,
        "commands": [
            ".venv\\Scripts\\python -m src.backtest.summary_report",
            f".venv\\Scripts\\python -m src.backtest.robustness_report --workers {workers}",
        ],
        "notes": "主流成本為主；單筆 NT$1,000,000、定期定額每月 NT$10,000；美元 Sharpe 用 DTB3，新台幣用商業本票 31～90 天。",
    }
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    # 結論文字：沿用目前版本當草稿，必須人工確認後移除草稿標記
    try:
        previous = load(results_dir=results_dir).findings()
    except FileNotFoundError:
        previous = ""
    (target / FINDINGS).write_text(DRAFT_MARK + "\n" + previous.replace(DRAFT_MARK + "\n", ""), encoding="utf-8")
    return target


def use(version: str, results_dir: Path = RESULTS_DIR) -> None:
    """切換網頁使用的版本：claims 必須全部通過、結論文字不可是草稿。"""
    from src.research.claims import check_all

    snap = load(version, results_dir)
    if DRAFT_MARK in snap.findings():
        raise ValueError(f"{version} 的 {FINDINGS} 仍是草稿：確認文字仍成立後，刪除第一行的草稿標記")
    failed = [r for r in check_all(snap) if not r.passed]
    if failed:
        raise ValueError("以下結論在這個版本不成立，請修改文字或 claims 後再切換：" + "、".join(r.claim.id for r in failed))
    (Path(results_dir) / "CURRENT").write_text(version + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="研究結果的固定版本")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="重跑報告並存成新版本")
    b.add_argument("version")
    b.add_argument("--workers", type=int, default=None)
    b.add_argument("--allow-dirty", action="store_true", help="允許在有未提交修改時產生（manifest 會註記）")
    u = sub.add_parser("use", help="切換網頁使用的版本")
    u.add_argument("version")
    args = parser.parse_args(argv)
    if args.command == "build":
        path = build(args.version, args.workers, allow_dirty=args.allow_dirty)
        print(f"\n已存成 {path}。下一步：python -m src.research.claims {args.version}，確認文字後 snapshot use {args.version}")
    else:
        use(args.version)
        print(f"網頁改用 {args.version}")


if __name__ == "__main__":
    main()
