"""Audit helpers for DataOps incidents."""

from __future__ import annotations

from .models import Actor, AuditEvent
from .storage import DataOpsStore


class AuditLogger:
    """Append-only audit event writer."""

    def __init__(self, store: DataOpsStore):
        self.store = store

    def record(
        self,
        event_type: str,
        *,
        incident_id: str | None = None,
        trace_id: str | None = None,
        actor: Actor = Actor.SYSTEM,
        detail: dict | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            incident_id=incident_id,
            trace_id=trace_id,
            event_type=event_type,
            actor=actor,
            detail=detail or {},
        )
        self.store.audit.append(event)
        return event
