"""FastAPI router for DataOps Incident Copilot."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from .models import HumanFeedback, IncidentEvent
from .service import DataOpsIncidentService


router = APIRouter(prefix="/v1/incidents", tags=["dataops-incidents"])
service = DataOpsIncidentService()


@router.post("")
async def create_incident(
    event: IncidentEvent,
    simulate_ticket_outage: bool = Query(default=False),
    simulate_chat_outage: bool = Query(default=False),
):
    try:
        result = service.create_incident(
            event,
            simulate_ticket_outage=simulate_ticket_outage,
            simulate_chat_outage=simulate_chat_outage,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _dump(result)


@router.get("/{incident_id}")
async def get_incident(incident_id: str):
    incident = service.get_incident(incident_id)
    if incident is None:
        raise HTTPException(status_code=404, detail="incident not found")
    return incident.model_dump(mode="json")


@router.get("/{incident_id}/report")
async def get_report(incident_id: str):
    report = service.get_report_for_incident(incident_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    return report.model_dump(mode="json")


@router.get("/{incident_id}/rerun-plan")
async def get_rerun_plan(incident_id: str):
    report = service.get_report_for_incident(incident_id)
    if report is None:
        raise HTTPException(status_code=404, detail="report not found")
    return report.rerun_plan.model_dump(mode="json")


@router.post("/{incident_id}/feedback")
async def submit_feedback(incident_id: str, feedback: HumanFeedback):
    if feedback.incident_id != incident_id:
        raise HTTPException(status_code=422, detail="feedback incident_id must match path")
    try:
        result = service.submit_feedback(incident_id, feedback)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _dump(result)


def _dump(value):
    if isinstance(value, dict):
        return {key: _dump(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_dump(item) for item in value]
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value

