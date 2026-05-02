"""Incident orchestration service for DataOps Incident Copilot."""

from __future__ import annotations

from pathlib import Path

from .adapters import MockEvidenceAdapters
from .audit import AuditLogger
from .feedback import FeedbackService
from .models import (
    Actor,
    HumanFeedback,
    IncidentEvent,
    IncidentRecord,
    IncidentReport,
    IncidentStatus,
    PublishResult,
    StateTransition,
    utc_now,
)
from .publishing import IncidentPublisher
from .redaction import PiiRedactor
from .reporting import IncidentReportGenerator
from .rules import RootCauseRuleEngine
from .storage import DataOpsStore


class DataOpsIncidentService:
    """Coordinates incident ingestion, evidence, reporting, publishing and feedback.

    Pipeline:
      event -> incident lock -> evidence -> redaction -> rules -> report
            -> ticket/chat publish -> feedback -> rule suggestion
    """

    def __init__(self, store: DataOpsStore | None = None):
        self.store = store or DataOpsStore(Path("runtime/dataops"))
        self.audit = AuditLogger(self.store)
        self.redactor = PiiRedactor()
        self.adapters = MockEvidenceAdapters(self.redactor)
        self.rules = RootCauseRuleEngine()
        self.reporter = IncidentReportGenerator()
        self.publisher = IncidentPublisher(self.store, self.reporter)
        self.feedback = FeedbackService(self.store)

    def create_incident(
        self,
        event: IncidentEvent,
        *,
        simulate_ticket_outage: bool = False,
        simulate_chat_outage: bool = False,
    ) -> dict:
        existing = self.store.incidents.find_one("fingerprint", event.fingerprint)
        if existing and existing.get("status") not in {
            IncidentStatus.CANCELLED.value,
            IncidentStatus.DEAD_LETTER.value,
            IncidentStatus.KNOWLEDGE_CAPTURED.value,
        }:
            record = IncidentRecord(**existing)
            audit = self.audit.record(
                "incident.duplicate_suppressed",
                incident_id=record.incident_id,
                trace_id=record.trace_id,
                detail={"incoming_incident_id": event.incident_id, "fingerprint": event.fingerprint},
            )
            record.audit_ids.append(audit.audit_id)
            self.store.incidents.put(record.incident_id, record)
            report = self.get_report(record.report_id) if record.report_id else None
            return {"incident": record, "report": report, "publish_results": [], "duplicate": True}

        record = IncidentRecord(incident_id=event.incident_id, fingerprint=event.fingerprint, event=event)
        self._transition(record, IncidentStatus.QUEUED, "incident accepted")
        self._transition(record, IncidentStatus.COLLECTING_EVIDENCE, "collecting evidence")

        evidence = self.adapters.collect(event)
        self.store.evidence.put(record.incident_id, evidence)
        if evidence.missing_evidence:
            record.missing_evidence = evidence.missing_evidence
            self._transition(record, IncidentStatus.PARTIAL_EVIDENCE, "partial evidence collected")

        self.audit.record(
            "evidence.collected",
            incident_id=record.incident_id,
            trace_id=record.trace_id,
            detail={"missing_evidence": evidence.missing_evidence, "redaction": evidence.redaction.model_dump(mode="json")},
        )

        candidates = self.rules.classify(evidence)
        self._transition(record, IncidentStatus.RULE_CLASSIFIED, "root cause candidates generated")
        audit = self.audit.record(
            "rules.classified",
            incident_id=record.incident_id,
            trace_id=record.trace_id,
            detail={"candidates": [candidate.model_dump(mode="json") for candidate in candidates]},
        )

        try:
            report = self.reporter.generate(evidence=evidence, candidates=candidates, severity=event.severity, audit_id=audit.audit_id)
        except ValueError as exc:
            self._transition(record, IncidentStatus.REDACTION_BLOCKED, f"report validation blocked: {exc}")
            self.store.incidents.put(record.incident_id, record)
            raise

        self.store.reports.put(report.report_id, report)
        record.report_id = report.report_id
        self._transition(record, IncidentStatus.REPORT_GENERATED, "report generated")

        self._transition(record, IncidentStatus.PUBLISHING, "publishing report")
        ticket = self.publisher.publish_ticket(report, record.trace_id, simulate_outage=simulate_ticket_outage)
        chat = self.publisher.publish_chat(
            report,
            evidence,
            record.trace_id,
            ticket_ref=ticket.external_ref or "ticket pending",
            simulate_outage=simulate_chat_outage,
        )
        publish_results = [ticket, chat]
        self.audit.record(
            "report.published",
            incident_id=record.incident_id,
            trace_id=record.trace_id,
            detail={"results": [result.model_dump(mode="json") for result in publish_results]},
        )

        if any(result.status == "retry_pending" for result in publish_results):
            self._transition(record, IncidentStatus.PUBLISH_RETRY, "publish retry pending")
        else:
            self._transition(record, IncidentStatus.PUBLISHED, "report published")
            self._transition(record, IncidentStatus.AWAITING_FEEDBACK, "waiting for engineer feedback")

        self.store.incidents.put(record.incident_id, record)
        return {"incident": record, "report": report, "publish_results": publish_results, "duplicate": False}

    def get_incident(self, incident_id: str) -> IncidentRecord | None:
        row = self.store.incidents.get(incident_id)
        return IncidentRecord(**row) if row else None

    def get_report(self, report_id: str | None) -> IncidentReport | None:
        if not report_id:
            return None
        row = self.store.reports.get(report_id)
        return IncidentReport(**row) if row else None

    def get_report_for_incident(self, incident_id: str) -> IncidentReport | None:
        incident = self.get_incident(incident_id)
        if not incident:
            return None
        return self.get_report(incident.report_id)

    def submit_feedback(self, incident_id: str, feedback: HumanFeedback) -> dict:
        record = self.get_incident(incident_id)
        if record is None:
            raise KeyError(f"incident not found: {incident_id}")
        report = self.get_report(record.report_id)
        if report is None:
            raise KeyError(f"report not found for incident: {incident_id}")

        suggestion = self.feedback.submit(feedback, report.evidence_refs)
        self.audit.record(
            "feedback.received",
            incident_id=incident_id,
            trace_id=record.trace_id,
            actor=Actor.ENGINEER,
            detail={"feedback": feedback.model_dump(mode="json"), "rule_suggestion": suggestion.model_dump(mode="json") if suggestion else None},
        )
        self._transition(record, IncidentStatus.FEEDBACK_RECEIVED, "engineer feedback received", actor=Actor.ENGINEER)
        self._transition(record, IncidentStatus.KNOWLEDGE_CAPTURED, "feedback captured for learning loop")
        self.store.incidents.put(record.incident_id, record)
        return {"incident": record, "feedback": feedback, "rule_suggestion": suggestion}

    def _transition(
        self,
        record: IncidentRecord,
        to_status: IncidentStatus,
        reason: str,
        *,
        actor: Actor = Actor.SYSTEM,
    ) -> StateTransition:
        audit = self.audit.record(
            "incident.state_transition",
            incident_id=record.incident_id,
            trace_id=record.trace_id,
            actor=actor,
            detail={"from": record.status.value, "to": to_status.value, "reason": reason},
        )
        transition = StateTransition(
            incident_id=record.incident_id,
            from_status=record.status,
            to_status=to_status,
            state_version=record.state_version + 1,
            transition_reason=reason,
            actor=actor,
            trace_id=record.trace_id,
            audit_id=audit.audit_id,
        )
        record.status = to_status
        record.state_version = transition.state_version
        record.audit_ids.append(audit.audit_id)
        record.updated_at = utc_now()
        return transition

