"""Tool Gateway：独立于 Agent 的只读工具权限网关与全量审计记录

核心原则（PRD §5.1 & §12.3）：
- Tool Gateway 决定工具是否允许调用，Agent 不拥有最终权限
- 仅允许只读白名单工具；拒绝任何写操作、未授权 Topic 或跨租户参数
- 每次允许或拒绝的调用均持久化至 tool_invocations
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ToolInvocation
from app.utils.logger import mask_sensitive_text

READONLY_TOOL_ALLOWLIST: frozenset[str] = frozenset(
    {
        "query_prometheus_instant",
        "query_prometheus_range",
        "search_tencent_cls_logs",
        "retrieve_tenant_knowledge",
        "get_current_time",
    }
)

_FORBIDDEN_WRITE_KEYWORDS = (
    "restart",
    "delete",
    "drop",
    "scale",
    "rollback",
    "exec",
    "shell",
    "kubectl",
    "rm ",
    "update ",
    "insert ",
)


@dataclass(frozen=True)
class ToolAuthorizationContext:
    tenant_id: str
    run_id: str
    authorized_topic_id: str = ""
    authorized_service: str = ""
    allowed_tools: frozenset[str] = field(default_factory=lambda: READONLY_TOOL_ALLOWLIST)


@dataclass(frozen=True)
class ToolGatewayResponse:
    allowed: bool
    status: str  # SUCCESS | FAILED | DENIED
    reason: str
    output: Any = None
    invocation_id: str = ""


def _mask_args(args: dict[str, Any]) -> dict[str, Any]:
    masked: dict[str, Any] = {}
    for k, v in args.items():
        if isinstance(v, str):
            masked[k] = mask_sensitive_text(v)
        else:
            masked[k] = v
    return masked


class ToolGateway:
    """受限 Agent 的统一只读工具网关"""

    def authorize(
        self,
        ctx: ToolAuthorizationContext,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> tuple[bool, str]:
        # 1. 白名单校验（禁止任何写操作或未知工具）
        if tool_name not in ctx.allowed_tools or tool_name not in READONLY_TOOL_ALLOWLIST:
            return False, f"工具 '{tool_name}' 不在只读白名单内"

        # 2. 禁止跨租户参数篡改
        arg_tenant = arguments.get("tenant_id")
        if arg_tenant is not None and str(arg_tenant) != ctx.tenant_id:
            return False, f"拒绝跨租户工具参数: tenant_id={arg_tenant}"

        # 3. 禁止访问未授权 CLS Topic
        if tool_name == "search_tencent_cls_logs":
            req_topic = str(arguments.get("topic_id") or "")
            if not ctx.authorized_topic_id or req_topic != ctx.authorized_topic_id:
                return False, f"拒绝访问未授权 CLS Topic: {req_topic!r}"

        # 4. 禁止在查询参数中注入明显变更/写操作指令
        for key, val in arguments.items():
            if isinstance(val, str):
                low = val.lower()
                if any(kw in low for kw in _FORBIDDEN_WRITE_KEYWORDS) and key in (
                    "command",
                    "cmd",
                    "sql",
                    "action",
                ):
                    return False, f"参数 '{key}' 触发只读安全拦截"

        return True, "ALLOWED"

    async def execute(
        self,
        session: AsyncSession,
        *,
        ctx: ToolAuthorizationContext,
        tool_name: str,
        arguments: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[Any]],
    ) -> ToolGatewayResponse:
        masked_args = _mask_args(arguments)
        allowed, reason = self.authorize(ctx, tool_name, arguments)

        if not allowed:
            inv = ToolInvocation(
                tenant_id=ctx.tenant_id,
                run_id=ctx.run_id,
                tool_name=tool_name,
                arguments_masked=masked_args,
                decision="DENIED",
                status="DENIED",
                reason=reason,
                latency_ms=0,
            )
            session.add(inv)
            await session.flush()
            return ToolGatewayResponse(
                allowed=False,
                status="DENIED",
                reason=reason,
                output={"error": reason, "denied": True},
                invocation_id=inv.id,
            )

        t0 = time.monotonic()
        try:
            # 强制覆盖租户上下文，防止 handler 读取到非本租户参数
            safe_args = dict(arguments)
            safe_args["tenant_id"] = ctx.tenant_id
            result = await handler(safe_args)
            latency_ms = int((time.monotonic() - t0) * 1000)
            inv = ToolInvocation(
                tenant_id=ctx.tenant_id,
                run_id=ctx.run_id,
                tool_name=tool_name,
                arguments_masked=masked_args,
                decision="ALLOWED",
                status="SUCCESS",
                reason="OK",
                latency_ms=latency_ms,
            )
            session.add(inv)
            await session.flush()
            return ToolGatewayResponse(
                allowed=True,
                status="SUCCESS",
                reason="OK",
                output=result,
                invocation_id=inv.id,
            )
        except Exception as exc:
            latency_ms = int((time.monotonic() - t0) * 1000)
            err_msg = mask_sensitive_text(str(exc))[:300]
            inv = ToolInvocation(
                tenant_id=ctx.tenant_id,
                run_id=ctx.run_id,
                tool_name=tool_name,
                arguments_masked=masked_args,
                decision="ALLOWED",
                status="FAILED",
                reason=err_msg,
                latency_ms=latency_ms,
            )
            session.add(inv)
            await session.flush()
            return ToolGatewayResponse(
                allowed=True,
                status="FAILED",
                reason=err_msg,
                output={"error": err_msg},
                invocation_id=inv.id,
            )


tool_gateway = ToolGateway()
