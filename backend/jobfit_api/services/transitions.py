"""applications.status 状态机（contract §1.7）。

非法流转 → ``422 INVALID_TRANSITION``，``details.allowed`` 给出允许值。
"""

from __future__ import annotations

from jobfit_api.errors import invalid_transition

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "todo": frozenset({"applied", "ghosted", "rejected"}),
    "applied": frozenset({"interview", "rejected", "ghosted", "todo"}),
    "interview": frozenset({"offer", "rejected", "ghosted"}),
    "offer": frozenset(),  # 终态：只允许改 notes / next_action_at
    "rejected": frozenset({"todo"}),
    "ghosted": frozenset({"applied", "rejected"}),
}


def allowed_targets(current: str) -> list[str]:
    return sorted(ALLOWED_TRANSITIONS.get(current, frozenset()))


def assert_transition(current: str, target: str) -> None:
    """同状态重复提交视为合法（允许 PATCH 只改备注）。"""

    if current == target:
        return
    if target not in ALLOWED_TRANSITIONS.get(current, frozenset()):
        raise invalid_transition(
            current=current, target=target, allowed=allowed_targets(current)
        )
