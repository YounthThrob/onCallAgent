"""M4 Change 2: add-agent-tracing-and-offline-eval-gate 单元测试"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.metrics import DIAGNOSIS_RUNS_TOTAL, WEBHOOK_REQUESTS_TOTAL
from app.core.telemetry import AgentTracer
from app.main import app
from evals.run_eval import run_offline_eval


def test_agent_tracer_records_parent_child_spans_and_survives_exporter_failure():
    """Tracing 应记录完整父子 Span 与 Token 归因，且导出器故障绝不阻断主业务。"""

    def broken_exporter(_span):
        raise ConnectionError("OTLP backend unreachable")

    tracer = AgentTracer(exporter=broken_exporter)
    tid = tracer.new_trace_id()

    with tracer.start_span(trace_id=tid, name="diagnosis.run", kind="workflow") as root:
        with tracer.start_span(
            trace_id=tid,
            name="llm.planner",
            kind="llm",
            parent_span_id=root.span_id,
            attributes={"model": "qwen-max"},
        ) as llm_span:
            llm_span.prompt_tokens = 420
            llm_span.completion_tokens = 180

    assert len(tracer.recorded_spans) == 2
    child = tracer.recorded_spans[0]
    parent = tracer.recorded_spans[1]
    assert child.trace_id == tid
    assert child.parent_span_id == parent.span_id
    assert child.prompt_tokens == 420
    assert child.completion_tokens == 180


def test_prometheus_metrics_endpoint_exposes_core_business_metrics():
    """GET /metrics 应返回 HTTP 200 并包含核心业务指标。"""
    WEBHOOK_REQUESTS_TOTAL.labels(tenant_id="t1", outcome="accepted").inc()
    DIAGNOSIS_RUNS_TOTAL.labels(tenant_id="t1", status="COMPLETED").inc()

    with patch("app.main.milvus_manager.connect", side_effect=RuntimeError("no milvus")):
        with TestClient(app) as client:
            resp = client.get("/metrics")
            assert resp.status_code == 200
            text = resp.text
            assert "oncall_webhook_requests_total" in text
            assert "oncall_diagnosis_runs_total" in text
            assert "oncall_outbox_pending_events" in text
            assert "oncall_unnotified_alerts_discrepancy" in text


@pytest.mark.asyncio
async def test_offline_golden_eval_gate_passes_100_percent():
    """离线故障回放评测集必须 100% 通过且 Evidence 有效率 100%。"""
    summary = await run_offline_eval()
    assert summary["total_cases"] >= 3
    assert summary["all_passed"] is True
    assert summary["pass_rate"] == 1.0
    assert all(c["evidence_validity_rate"] == 1.0 for c in summary["cases"])
