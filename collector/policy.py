"""发布策略：什么时候值得产生一次 commit + GitHub Pages 重建。"""
from __future__ import annotations


def should_publish(
    *,
    first_run: bool,
    changed: bool,
    status: str,
    last_status: str | None,
    age_minutes: float,
    heartbeat_minutes: int,
) -> bool:
    """内容变了、状态变了（含恢复）立刻发；其余时间只按心跳补一次。

    心跳存在的唯一理由：这是个纯静态站，没有后端，页面能看到的"最后检查时间"
    就是最后一次 commit 的时间。没有心跳的话，"三天没新消息"和"采集已经死了"
    在页面上长得一模一样。
    """
    if first_run or changed:
        return True
    if status != last_status:
        return True
    return age_minutes >= heartbeat_minutes
