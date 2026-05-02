"""Deterministic root-cause classification."""

from __future__ import annotations

from .models import (
    ActionRisk,
    EvidencePacket,
    RootCauseCandidate,
    RootCauseCode,
    SuggestedAction,
)


class RootCauseRuleEngine:
    """Classifies incidents using evidence-backed deterministic rules."""

    def classify(self, evidence: EvidencePacket) -> list[RootCauseCandidate]:
        candidates: list[RootCauseCandidate] = []
        log_patterns = {finding.pattern.lower(): finding for finding in evidence.log_findings}
        metric_names = {finding.metric.lower(): finding for finding in evidence.metric_findings}
        scheduler_types = {event.event_type.lower(): event for event in evidence.scheduler_events}

        if "upstream_blocked" in scheduler_types or "sla_timeout" in scheduler_types or "upstream_delay_minutes" in metric_names:
            refs = self._refs(evidence, scheduler=True, metrics=True)
            candidates.append(
                RootCauseCandidate(
                    incident_id=evidence.incident_id,
                    cause_code=RootCauseCode.UPSTREAM_DELAY,
                    confidence=0.86,
                    evidence_refs=refs,
                    suggested_actions=[
                        SuggestedAction(action="Wait for upstream completion, then rerun affected partitions in dependency order", risk=ActionRisk.MEDIUM),
                    ],
                )
            )

        if "outofmemoryerror" in log_patterns or "yarn_queue_memory_usage" in metric_names:
            candidates.append(
                RootCauseCandidate(
                    incident_id=evidence.incident_id,
                    cause_code=RootCauseCode.RESOURCE_INSUFFICIENT,
                    confidence=0.88,
                    evidence_refs=self._refs(evidence, logs=True, metrics=True),
                    suggested_actions=[
                        SuggestedAction(action="Increase queue memory or reduce shuffle pressure before rerun", risk=ActionRisk.HIGH),
                    ],
                )
            )

        if "sqlruntimeerror" in log_patterns or "columnnotfound" in log_patterns:
            code = RootCauseCode.SCHEMA_CHANGE if "columnnotfound" in log_patterns else RootCauseCode.SQL_RUNTIME_ERROR
            candidates.append(
                RootCauseCandidate(
                    incident_id=evidence.incident_id,
                    cause_code=code,
                    confidence=0.84,
                    evidence_refs=self._refs(evidence, logs=True),
                    suggested_actions=[
                        SuggestedAction(action="Review SQL and schema version before creating a code change", risk=ActionRisk.HIGH),
                    ],
                )
            )

        if "permissiondenied" in log_patterns:
            candidates.append(
                RootCauseCandidate(
                    incident_id=evidence.incident_id,
                    cause_code=RootCauseCode.PERMISSION_DENIED,
                    confidence=0.9,
                    evidence_refs=self._refs(evidence, logs=True),
                    suggested_actions=[
                        SuggestedAction(action="Ask table owner to verify read permission for the task service account", risk=ActionRisk.MEDIUM),
                    ],
                )
            )

        if evidence.dq_findings:
            candidates.append(
                RootCauseCandidate(
                    incident_id=evidence.incident_id,
                    cause_code=RootCauseCode.DATA_QUALITY_ANOMALY,
                    confidence=0.87,
                    evidence_refs=[finding.ref_id for finding in evidence.dq_findings],
                    suggested_actions=[
                        SuggestedAction(action="Investigate dirty source partitions before rerun", risk=ActionRisk.MEDIUM),
                    ],
                )
            )

        if not candidates:
            candidates.append(
                RootCauseCandidate(
                    incident_id=evidence.incident_id,
                    cause_code=RootCauseCode.UNKNOWN_WITH_EVIDENCE,
                    confidence=0.25,
                    evidence_refs=[],
                    missing_evidence=evidence.missing_evidence or ["human_confirmation"],
                    suggested_actions=[
                        SuggestedAction(action="Human engineer must inspect missing evidence before any production action", risk=ActionRisk.LOW),
                    ],
                )
            )

        return sorted(candidates, key=lambda item: item.confidence, reverse=True)

    def _refs(
        self,
        evidence: EvidencePacket,
        *,
        scheduler: bool = False,
        logs: bool = False,
        metrics: bool = False,
    ) -> list[str]:
        refs: list[str] = []
        if scheduler:
            refs.extend(event.ref_id for event in evidence.scheduler_events)
        if logs:
            refs.extend(finding.ref_id for finding in evidence.log_findings)
        if metrics:
            refs.extend(finding.ref_id for finding in evidence.metric_findings)
        return refs

