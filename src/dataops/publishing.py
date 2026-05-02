"""Ticket/chat publishing with local outbox and idempotency."""

from __future__ import annotations

from .models import IncidentReport, PublishRequest, PublishResult, stable_hash
from .reporting import IncidentReportGenerator
from .storage import DataOpsStore


class IncidentPublisher:
    """Publishes reports to local mock ticket/chat destinations."""

    def __init__(self, store: DataOpsStore, reporter: IncidentReportGenerator | None = None):
        self.store = store
        self.reporter = reporter or IncidentReportGenerator()

    def publish_ticket(self, report: IncidentReport, trace_id: str, *, simulate_outage: bool = False) -> PublishResult:
        payload = report.model_dump_json()
        request = PublishRequest(
            incident_id=report.incident_id,
            report_id=report.report_id,
            report_version=report.report_version,
            destination="ticket",
            payload_hash=stable_hash(payload),
            trace_id=trace_id,
        )
        return self._publish(request, external_ref=f"ticket://{report.incident_id}", simulate_outage=simulate_outage)

    def publish_chat(
        self,
        report: IncidentReport,
        evidence,
        trace_id: str,
        *,
        ticket_ref: str | None = None,
        simulate_outage: bool = False,
    ) -> PublishResult:
        payload = self.reporter.group_summary(report, evidence, ticket_ref=ticket_ref)
        request = PublishRequest(
            incident_id=report.incident_id,
            report_id=report.report_id,
            report_version=report.report_version,
            destination="chat",
            payload_hash=stable_hash(payload),
            trace_id=trace_id,
        )
        return self._publish(request, external_ref=f"chat://oncall/{report.incident_id}", simulate_outage=simulate_outage, payload=payload)

    def _publish(
        self,
        request: PublishRequest,
        *,
        external_ref: str,
        simulate_outage: bool = False,
        payload: str | None = None,
    ) -> PublishResult:
        existing = self.store.publish_ledger.get(request.idempotency_key or "")
        if existing:
            if existing.get("payload_hash") == request.payload_hash:
                return PublishResult(
                    destination=request.destination,
                    idempotency_key=request.idempotency_key or "",
                    status="duplicate",
                    external_ref=existing.get("external_ref"),
                    message="duplicate publish suppressed",
                )
            return PublishResult(
                destination=request.destination,
                idempotency_key=request.idempotency_key or "",
                status="rejected",
                message="idempotency key reused with different payload hash",
            )

        if simulate_outage:
            self.store.outbox.put(
                request.idempotency_key or "",
                {
                    "request": request.model_dump(mode="json"),
                    "external_ref": external_ref,
                    "payload": payload,
                    "status": "retry_pending",
                },
            )
            return PublishResult(
                destination=request.destination,
                idempotency_key=request.idempotency_key or "",
                status="retry_pending",
                external_ref=None,
                message="destination outage; queued in outbox",
            )

        row = {
            "payload_hash": request.payload_hash,
            "external_ref": external_ref,
            "destination": request.destination,
            "report_id": request.report_id,
        }
        if payload is not None:
            row["payload"] = payload
        self.store.publish_ledger.put(request.idempotency_key or "", row)
        return PublishResult(
            destination=request.destination,
            idempotency_key=request.idempotency_key or "",
            status="published",
            external_ref=external_ref,
        )

    def retry_outbox(self) -> list[PublishResult]:
        results: list[PublishResult] = []
        for item in list(self.store.outbox.all()):
            request = PublishRequest(**item["request"])
            result = self._publish(request, external_ref=item["external_ref"], payload=item.get("payload"))
            results.append(result)
        return results

