"""计划任务入口：用 pythonw.exe 跑，不弹任何控制台窗口。

pythonw 没有控制台，所以这里把 stdout/stderr 自己接到 logs/run.log。
手动调试请用 scripts/run.cmd（有控制台，能看见报错）。
"""
from __future__ import annotations

import asyncio
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "logs" / "run.log"


def main() -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))

    with LOG.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(f"==== {datetime.now():%Y-%m-%d %H:%M:%S} ====\n")
        fh.flush()
        out, err = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = fh  # type: ignore[assignment]
        code = 1
        try:
            from collector.main import run

            code = asyncio.run(run())
        except Exception:
            traceback.print_exc()
        finally:
            sys.stdout, sys.stderr = out, err  # type: ignore[assignment]
            fh.write(f"[exit {code}]\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
