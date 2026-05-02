"""Evidence-bounded report generation and validation."""

from __future__ import annotations

from .models import (
    EvidencePacket,
    IncidentImpact,
    IncidentReport,
    RerunPlan,
    RootCauseCandidate,
    RootCauseCode,
    Severity,
    SuggestedAction,
)


class ReportValidator:
    """Reject reports that violate evidence-bounded constraints."""

    def validate(self, report: IncidentReport, evidence: EvidencePacket) -> None:
        if report.redaction_summary.raw_sensitive_values_in_report:
            raise ValueError("report contains raw sensitive values")

        evidence_ids = evidence.evidence_ids()
        for candidate in [report.primary_root_cause, *report.alternative_causes]:
            if candidate.cause_code != RootCauseCode.UNKNOWN_WITH_EVIDENCE:
                missing = [ref for ref in candidate.evidence_refs if ref not in evidence_ids]
                if missing:
                    raise ValueError(f"unsupported evidence refs: {missing}")

        known = evidence.known_entities()
        referenced = set(report.impact.downstream_tasks + report.impact.downstream_tables + report.impact.downstream_reports)
        unknown = {value for value in referenced if value and value not in known}
        if unknown:
            raise ValueError(f"report references unsupported entities: {sorted(unknown)}")


class IncidentReportGenerator:
    """Deterministic V1 reporter with the same boundary expected from the LLM reporter."""

    def __init__(self, validator: ReportValidator | None = None):
        self.validator = validator or ReportValidator()

    def generate(
        self,
        *,
        evidence: EvidencePacket,
        candidates: list[RootCauseCandidate],
        severity: Severity,
        audit_id: str,
    ) -> IncidentReport:
        primary = candidates[0]
        summary = self._summary(evidence, primary)
        actions: list[SuggestedAction] = []
        for candidate in candidates:
            actions.extend(candidate.suggested_actions)

        report = IncidentReport(
            incident_id=evidence.incident_id,
            severity=severity,
            summary=summary,
            primary_root_cause=primary,
            alternative_causes=candidates[1:],
            impact=IncidentImpact(
                downstream_tasks=evidence.lineage.downstream_tasks,
                downstream_tables=evidence.lineage.downstream_tables,
                downstream_reports=evidence.lineage.downstream_reports,
                business_impact=self._impact_summary(evidence),
            ),
            repair_suggestions=actions,
            rerun_plan=RerunPlan(
                required=primary.cause_code in {RootCauseCode.UPSTREAM_DELAY, RootCauseCode.DATA_QUALITY_ANOMALY},
                partitions=[str(evidence.task.get("partition", ""))] if evidence.task.get("partition") else [],
                dependency_order=[*evidence.lineage.upstream_tasks, str(evidence.task.get("task_name", "")), *evidence.lineage.downstream_tasks],
                risks=["Requires human approval; do not auto-rerun production tasks"],
                requires_human_approval=True,
            ),
            redaction_summary=evidence.redaction,
            audit_id=audit_id,
            evidence_refs=sorted(evidence.evidence_ids()),
            missing_evidence=evidence.missing_evidence,
        )
        self.validator.validate(report, evidence)
        return report

    def group_summary(self, report: IncidentReport, evidence: EvidencePacket, ticket_ref: str | None = None) -> str:
        task_name = evidence.task.get("task_name", "unknown")
        partition = evidence.task.get("partition", "unknown")
        cause = report.primary_root_cause.cause_code.value
        confidence = int(report.primary_root_cause.confidence * 100)
        missing = f"证据状态: partial 缺失 {','.join(report.missing_evidence)}\n" if report.missing_evidence else ""
        return (
            f"[DataOps Incident] {report.severity.value} 数据任务异常\n"
            f"任务: {task_name} / {partition}\n"
            f"疑似根因: {cause} ({confidence}%)\n"
            f"{missing}"
            f"影响: {len(report.impact.downstream_tasks)} 个下游任务、{len(report.impact.downstream_reports)} 个报表\n"
            "建议: 查看工单并由人类工程师确认后再执行补数/重跑\n"
            f"完整报告: {ticket_ref or report.report_id}"
        )

    def _summary(self, evidence: EvidencePacket, primary: RootCauseCandidate) -> str:
        task = evidence.task.get("task_name", "unknown")
        partition = evidence.task.get("partition", "unknown")
        if primary.cause_code == RootCauseCode.UNKNOWN_WITH_EVIDENCE:
            return f"{task} / {partition} failed, but evidence is insufficient. Human confirmation is required."
        return f"{task} / {partition} failed. Primary evidence-backed root cause is {primary.cause_code.value}."

    def _impact_summary(self, evidence: EvidencePacket) -> str:
        return (
            f"{len(evidence.lineage.downstream_tasks)} downstream tasks, "
            f"{len(evidence.lineage.downstream_tables)} downstream tables, "
            f"{len(evidence.lineage.downstream_reports)} downstream reports may be affected."
        )

