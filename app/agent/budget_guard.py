"""BudgetGuard：受限 Agent 步数、工具次数、时长与租户每日 Token 软/硬上限守卫"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class BudgetLimits:
    max_agent_steps: int = 8
    max_tool_calls: int = 15
    max_duration_seconds: float = 300.0
    max_run_tokens: int = 32000
    tenant_daily_token_soft_limit: int = 200_000
    tenant_daily_token_hard_limit: int = 300_000


@dataclass
class BudgetStatus:
    can_continue: bool
    hard_limit_reason: str = ""
    soft_limit_triggered: bool = False


class BudgetGuard:
    """单次诊断与租户日配额的多维预算控制器"""

    def __init__(
        self,
        limits: Optional[BudgetLimits] = None,
        tenant_daily_tokens_used: int = 0,
    ):
        self.limits = limits or BudgetLimits()
        self.tenant_daily_tokens_used = tenant_daily_tokens_used
        self.started_monotonic = time.monotonic()
        self.agent_steps = 0
        self.tool_calls = 0
        self.run_tokens = 0
        self._soft_notified = False

    def record_step(self, tokens_used: int = 0) -> None:
        self.agent_steps += 1
        self.add_tokens(tokens_used)

    def record_tool_call(self) -> None:
        self.tool_calls += 1

    def add_tokens(self, tokens: int) -> None:
        if tokens > 0:
            self.run_tokens += tokens
            self.tenant_daily_tokens_used += tokens

    def check(self) -> BudgetStatus:
        elapsed = time.monotonic() - self.started_monotonic
        soft_triggered = False
        if (
            not self._soft_notified
            and self.tenant_daily_tokens_used >= self.limits.tenant_daily_token_soft_limit
        ):
            self._soft_notified = True
            soft_triggered = True

        if self.agent_steps >= self.limits.max_agent_steps:
            return BudgetStatus(
                can_continue=False,
                hard_limit_reason=f"达到单次最大 Agent 步数上限 ({self.limits.max_agent_steps})",
                soft_limit_triggered=soft_triggered,
            )
        if self.tool_calls >= self.limits.max_tool_calls:
            return BudgetStatus(
                can_continue=False,
                hard_limit_reason=f"达到单次最大工具调用上限 ({self.limits.max_tool_calls})",
                soft_limit_triggered=soft_triggered,
            )
        if elapsed >= self.limits.max_duration_seconds:
            return BudgetStatus(
                can_continue=False,
                hard_limit_reason=f"达到单次最大诊断时长上限 ({self.limits.max_duration_seconds}s)",
                soft_limit_triggered=soft_triggered,
            )
        if self.run_tokens >= self.limits.max_run_tokens:
            return BudgetStatus(
                can_continue=False,
                hard_limit_reason=f"达到单次诊断最大 Token 上限 ({self.limits.max_run_tokens})",
                soft_limit_triggered=soft_triggered,
            )
        if self.tenant_daily_tokens_used >= self.limits.tenant_daily_token_hard_limit:
            return BudgetStatus(
                can_continue=False,
                hard_limit_reason=f"达到租户每日模型 Token 硬上限 ({self.limits.tenant_daily_token_hard_limit})",
                soft_limit_triggered=soft_triggered,
            )

        return BudgetStatus(can_continue=True, soft_limit_triggered=soft_triggered)
