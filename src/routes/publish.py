"""把報告結果從 data/reports/ 發布到 results/<名稱>/（進 Git，網站只讀這裡，部署時不需要 data/）。

規則（和研究結果版本 src/research/snapshot.py 一致）：
    - 程式必須已 commit：manifest.json 記錄產生結果的 commit，有未 commit 的修改時對不到程式（--allow-dirty 才允許）。
    - 發布會覆蓋 results/<名稱>/；確認數字與 PLAN 一致後才發布、commit。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = ROOT / "data" / "reports"
RESULTS_DIR = ROOT / "results"


def dirty_files(ignore: str = "results/") -> list[str]:
    """未 commit 的檔案（results/ 底下除外：發布本身就會改那裡）。"""
    out = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, cwd=ROOT).stdout
    return [line[3:] for line in out.splitlines() if not line[3:].startswith(ignore)]


def check_clean(allow_dirty: bool) -> None:
    """要發布時先呼叫（在花時間計算之前）。"""
    dirty = dirty_files()
    if dirty and not allow_dirty:
        raise SystemExit(f"有未 commit 的檔案，manifest 的 commit 會對不到程式（加 --allow-dirty 才允許）：{dirty}")


def publish(name: str, files: list[str], params: dict) -> Path:
    """複製 data/reports/ 的 files 到 results/<name>/，並寫 manifest.json。"""
    dest = RESULTS_DIR / name
    dest.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(REPORT_DIR / f, dest / f)
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT)
    manifest = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "git_commit": commit.stdout.strip(),
        "dirty": bool(dirty_files()),
        **params,
        "files": files,
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已發布到 {dest}")
    return dest
