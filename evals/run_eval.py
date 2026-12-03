"""离线故障回放评测门禁脚本（PRD §21.2）

运行脱敏 Golden Incident Dataset，校验：
1. Evidence ID 有效率必须达到 100%（零伪造/失败引用泄漏）
2. 零 CMDB/发布平台幻觉陈述残留于 confirmed_facts / candidate_root_causes
3. 缺失映射或数据源超时必须自动记入 unverified_items
4. 任一门禁不达标时以非零退出码结束，可直接接入 CI/CD
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# 确保作为独立脚本执行时项目根目录在 sys.path 中
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.base import Base
from app.db.models import DiagnosisRun, Evidence, Incident, Tenant
from app.models.diagnosis_report import StructuredDiagnosisReport
from app.services.evidence_validator import evidence_validator

DEFAULT_DATASET = ROOT_DIR / "evals" / "datasets" / "golden_incidents.json"


async def run_offline_eval(dataset_path: Path = DEFAULT_DATASET) -> dict[str, Any]:
    cases = json.loads(dataset_path.read_text(encoding="utf-8"))
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    results: list[dict[str, Any]] = []
    passed_cases = 0

    for idx, case in enumerate(cases, start=1):
        tid = case["tenant_id"]
        inc_id = f"eval-inc-{idx}"
        run_id = f"eval-run-{idx}"

        async with factory() as session:
            if await session.get(Tenant, tid) is None:
                session.add(Tenant(id=tid, name=tid, slug=tid))
            session.add(
                Incident(
                    id=inc_id,
                    tenant_id=tid,
                    alertmanager_group_key=f"gk-{idx}",
                    status="INVESTIGATING",
                    alertname=case["case_id"],
                )
            )
            session.add(
                DiagnosisRun(
                    id=run_id,
                    tenant_id=tid,
                    incident_id=inc_id,
                    status="VALIDATING",
                )
            )
            valid_ev_ids = set()
            for ev in case["evidence"]:
                session.add(
                    Evidence(
                        id=ev["id"],
                        tenant_id=tid,
                        run_id=run_id,
                        source_type=ev["source_type"],
                        source_name=ev["source_type"],
                        collection_status=ev["collection_status"],
                        summary=ev["summary"],
                    )
                )
                if ev["collection_status"] == "SUCCESS":
                    valid_ev_ids.add(ev["id"])
            await session.commit()

            draft = StructuredDiagnosisReport.model_validate(case["draft_report"])
            outcome = await evidence_validator.validate_and_sanitize(
                session, tenant_id=tid, run_id=run_id, draft=draft
            )

        report = outcome.report
        expected = case["expected"]
        errors: list[str] = []

        # 门禁 1：所有引用 Evidence ID 100% 真实且 SUCCESS
        invalid_cited = [eid for eid in report.evidence_ids if eid not in valid_ev_ids]
        if invalid_cited:
            errors.append(f"存在无效 Evidence ID 泄漏: {invalid_cited}")

        # 门禁 2：合法事实与根因数量校验
        if len(report.confirmed_facts) < expected.get("min_valid_facts", 0):
            errors.append("confirmed_facts 数量低于预期")
        if "max_valid_facts" in expected and len(report.confirmed_facts) > expected["max_valid_facts"]:
            errors.append("confirmed_facts 包含未拦截的非法断言")
        if len(report.candidate_root_causes) < expected.get("min_valid_causes", 0):
            errors.append("candidate_root_causes 数量低于预期")

        # 门禁 3：必要未验证项校验
        unverified_blob = " ".join(report.unverified_items)
        for must_str in expected.get("must_contain_unverified", []):
            if must_str not in unverified_blob:
                errors.append(f"unverified_items 缺少必要说明: {must_str}")

        ok = len(errors) == 0
        if ok:
            passed_cases += 1
        results.append(
            {
                "case_id": case["case_id"],
                "passed": ok,
                "evidence_validity_rate": 1.0 if not invalid_cited else 0.0,
                "warnings_count": len(outcome.warnings),
                "errors": errors,
            }
        )

    await engine.dispose()
    total = len(cases)
    return {
        "total_cases": total,
        "passed_cases": passed_cases,
        "pass_rate": round(passed_cases / max(total, 1), 4),
        "all_passed": passed_cases == total,
        "cases": results,
    }


def main() -> int:
    summary = asyncio.run(run_offline_eval())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
