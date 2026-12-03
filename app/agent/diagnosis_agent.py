"""受限 DiagnosisAgent：仅在确定性基础采集之后按需发起受控补充查询

遵守 PRD §12.3 与 §16：
- 所有补充查询必须经 ToolGateway 鉴权并留痕
- 所有步数、工具调用与 Token 均受 BudgetGuard 强约束
- 触达硬上限时停止扩查并标明 degraded_reason，绝不丢弃已有真实 Evidence
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.budget_guard import BudgetGuard
from app.agent.tool_gateway import ToolAuthorizationContext, ToolGateway, tool_gateway
from app.db.models import DiagnosisRun, Evidence


@dataclass
class AgentProposedCall:
    tool_name: str
    arguments: dict[str, Any]
    rationale: str = ""


@dataclass
class AgentStepDecision:
    done: bool
    tokens_used: int = 0
    proposed_calls: list[AgentProposedCall] = field(default_factory=list)
    hypothesis_note: str = ""


@dataclass
class RestrictedAgentOutcome:
    degraded: bool
    degraded_reason: str = ""
    soft_limit_alert: bool = False
    notes: list[str] = field(default_factory=list)


class RestrictedDiagnosisAgent:
    """受 ToolGateway 与 BudgetGuard 双重约束的补充排查 Agent"""

    def __init__(self, gateway: Optional[ToolGateway] = None):
        self.gateway = gateway or tool_gateway

    async def run_bounded(
        self,
        session: AsyncSession,
        *,
        run: DiagnosisRun,
        auth_ctx: ToolAuthorizationContext,
        budget: BudgetGuard,
        planner_fn: Callable[[list[str]], Awaitable[AgentStepDecision]],
        tool_handlers: dict[str, Callable[[dict[str, Any]], Awaitable[Any]]],
    ) -> RestrictedAgentOutcome:
        notes: list[str] = []
        soft_alert = False

        while True:
            status = budget.check()
            if status.soft_limit_triggered:
                soft_alert = True
            if not status.can_continue:
                run.total_tokens = budget.run_tokens
                run.tool_call_count = budget.tool_calls
                run.agent_step_count = budget.agent_steps
                return RestrictedAgentOutcome(
                    degraded=True,
                    degraded_reason=status.hard_limit_reason,
                    soft_limit_alert=soft_alert,
                    notes=notes,
                )

            decision = await planner_fn(notes)
            budget.record_step(tokens_used=decision.tokens_used)
            if decision.hypothesis_note:
                notes.append(decision.hypothesis_note)

            if decision.done or not decision.proposed_calls:
                break

            for call in decision.proposed_calls:
                post_check = budget.check()
                if post_check.soft_limit_triggered:
                    soft_alert = True
                if not post_check.can_continue:
                    run.total_tokens = budget.run_tokens
                    run.tool_call_count = budget.tool_calls
                    run.agent_step_count = budget.agent_steps
                    return RestrictedAgentOutcome(
                        degraded=True,
                        degraded_reason=post_check.hard_limit_reason,
                        soft_limit_alert=soft_alert,
                        notes=notes,
                    )

                budget.record_tool_call()
                handler = tool_handlers.get(call.tool_name)
                if handler is None:
                    async def _missing_handler(_args: dict[str, Any]) -> Any:
                        raise RuntimeError(f"工具处理器未注册: {call.tool_name}")
                    handler = _missing_handler

                gw_resp = await self.gateway.execute(
                    session,
                    ctx=auth_ctx,
                    tool_name=call.tool_name,
                    arguments=call.arguments,
                    handler=handler,
                )
                if gw_resp.allowed and gw_resp.status == "SUCCESS":
                    ev = Evidence(
                        tenant_id=auth_ctx.tenant_id,
                        run_id=auth_ctx.run_id,
                        source_type=call.tool_name,
                        source_name="restricted_agent_supplemental",
                        query_parameters=call.arguments,
                        collection_status="SUCCESS",
                        summary=f"受限 Agent 补充查询成功 ({call.tool_name})",
                        raw_result_reference={"output": gw_resp.output},
                    )
                    session.add(ev)
                    notes.append(f"[{call.tool_name}] SUCCESS")
                else:
                    notes.append(f"[{call.tool_name}] {gw_resp.status}: {gw_resp.reason}")

        run.total_tokens = budget.run_tokens
        run.tool_call_count = budget.tool_calls
        run.agent_step_count = budget.agent_steps
        final_check = budget.check()
        if final_check.soft_limit_triggered:
            soft_alert = True
        return RestrictedAgentOutcome(
            degraded=False,
            soft_limit_alert=soft_alert,
            notes=notes,
        )


restricted_diagnosis_agent = RestrictedDiagnosisAgent()
