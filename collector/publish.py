"""把 data/ 推到 GitHub。凭证交给本机 SSH key / git 凭据，脚本不碰。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_WIN = sys.platform == "win32"


def _hidden() -> dict:
    """pythonw 没有控制台，直接起 git.exe 时 Windows 会给子进程新建一个控制台窗口。
    CREATE_NO_WINDOW 才是真的"不创建窗口"，比 SW_HIDE 更彻底。"""
    if not _WIN:
        return {}
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": info, "creationflags": subprocess.CREATE_NO_WINDOW}


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        **_hidden(),
    )


def pending_changes(root: Path) -> bool:
    _git(root, "add", "-A", "data")
    staged = _git(root, "diff", "--cached", "--quiet")
    return staged.returncode != 0


def unpushed(root: Path) -> bool:
    res = _git(root, "rev-list", "@{u}..HEAD", "--count")
    if res.returncode != 0:
        return True
    try:
        return int(res.stdout.strip() or "0") > 0
    except ValueError:
        return True


def publish(root: Path, message: str) -> tuple[bool, str]:
    """提交并推送；没有变化时只补推送未推的提交。"""
    if not (root / ".git").exists():
        return True, "skipped: 还没有 git 仓库"
    if pending_changes(root):
        commit = _git(root, "commit", "-m", message, "--no-verify")
        if commit.returncode != 0:
            return False, f"commit failed: {commit.stderr.strip()[:300]}"
    if unpushed(root):
        push = _git(root, "push", "origin", "HEAD")
        if push.returncode != 0:
            return False, f"push failed: {push.stderr.strip()[:300]}"
    return True, "ok"
