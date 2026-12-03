"""Agent 全链路非阻塞 Tracing（支持 OTLP / 本地 JSONL 导出，导出故障绝不阻断业务）"""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from loguru import logger


@dataclass
class SpanRecord:
    trace_id: str
    span_id: str
    parent_span_id: Optional[str]
    name: str
    kind: str  # workflow | llm | tool
    start_ts: float
    end_ts: float = 0.0
    latency_ms: int = 0
    status: str = "OK"
    attributes: dict[str, Any] = field(default_factory=dict)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated_cost_usd: float = 0.0


class AgentTracer:
    """轻量非阻塞 Agent Tracer：保证导出器异常绝不中断诊断主链路。"""

    def __init__(
        self,
        exporter: Optional[Callable[[SpanRecord], None]] = None,
        jsonl_path: Optional[Path] = None,
    ):
        self._exporter = exporter
        self._jsonl_path = jsonl_path
        self.recorded_spans: list[SpanRecord] = []

    def new_trace_id(self) -> str:
        return uuid.uuid4().hex

    def _safe_export(self, span: SpanRecord) -> None:
        self.recorded_spans.append(span)
        try:
            if self._exporter is not None:
                self._exporter(span)
            elif self._jsonl_path is not None:
                self._jsonl_path.parent.mkdir(parents=True, exist_ok=True)
                with self._jsonl_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(asdict(span), ensure_ascii=False) + "\n")
        except Exception as exc:
            # 非阻塞降级：导出器故障绝不影响主链路执行
            logger.warning(f"Tracing Span 导出失败（已安全忽略）: {exc}")

    @contextmanager
    def start_span(
        self,
        *,
        trace_id: str,
        name: str,
        kind: str = "workflow",
        parent_span_id: Optional[str] = None,
        attributes: Optional[dict[str, Any]] = None,
    ) -> Iterator[SpanRecord]:
        span = SpanRecord(
            trace_id=trace_id,
            span_id=uuid.uuid4().hex[:16],
            parent_span_id=parent_span_id,
            name=name,
            kind=kind,
            start_ts=time.time(),
            attributes=dict(attributes or {}),
        )
        t0 = time.monotonic()
        try:
            yield span
        except Exception as exc:
            span.status = f"ERROR:{type(exc).__name__}"
            span.attributes["error"] = str(exc)[:300]
            raise
        finally:
            span.end_ts = time.time()
            span.latency_ms = int((time.monotonic() - t0) * 1000)
            self._safe_export(span)


agent_tracer = AgentTracer()
