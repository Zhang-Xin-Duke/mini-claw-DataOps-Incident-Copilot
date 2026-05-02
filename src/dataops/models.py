"""Data contracts for the DataOps Incident Copilot."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    """Create a short stable-looking identifier for local runtime objects."""
    return f"{prefix}_{uuid4().hex[:12]}"


def stable_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class Severity(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class IncidentSource(str, Enum):
    SCHEDULER = "scheduler"
    MONITOR = "monitor"
    DQ = "dq"
    MANUAL = "manual"


class IncidentStatus(str, Enum):
    NEW = "NEW"
    QUEUED = "QUEUED"
    COLLECTING_EVIDENCE = "COLLECTING_EVIDENCE"
    PARTIAL_EVIDENCE = "PARTIAL_EVIDENCE"
    RULE_CLASSIFIED = "RULE_CLASSIFIED"
    REPORT_GENERATED = "REPORT_GENERATED"
    PUBLISHING = "PUBLISHING"
    PUBLISH_RETRY = "PUBLISH_RETRY"
    PUBLISHED = "PUBLISHED"
    AWAITING_FEEDBACK = "AWAITING_FEEDBACK"
    FEEDBACK_RECEIVED = "FEEDBACK_RECEIVED"
    KNOWLEDGE_CAPTURED = "KNOWLEDGE_CAPTURED"
    CANCELLED = "CANCELLED"
    REDACTION_BLOCKED = "REDACTION_BLOCKED"
    DEAD_LETTER = "DEAD_LETTER"


class Actor(str, Enum):
    SYSTEM = "system"
    ENGINEER = "engineer"
    OWNER = "owner"


class RootCauseCode(str, Enum):
    UPSTREAM_DELAY = "UPSTREAM_DELAY"
    RESOURCE_INSUFFICIENT = "RESOURCE_INSUFFICIENT"
    SQL_RUNTIME_ERROR = "SQL_RUNTIME_ERROR"
    SCHEMA_CHANGE = "SCHEMA_CHANGE"
    DATA_QUALITY_ANOMALY = "DATA_QUALITY_ANOMALY"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    INFRA_TIMEOUT = "INFRA_TIMEOUT"
    UNKNOWN_WITH_EVIDENCE = "UNKNOWN_WITH_EVIDENCE"


class ActionRisk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FeedbackJudgement(str, Enum):
    CORRECT = "correct"
    PARTIALLY_CORRECT = "partially_correct"
    WRONG = "wrong"
    UNKNOWN = "unknown"


class Usefulness(str, Enum):
    USEFUL = "useful"
    PARTIALLY_USEFUL = "partially_useful"
    NOT_USEFUL = "not_useful"


class FinalAction(str, Enum):
    RERUN = "rerun"
    FIX_SQL = "fix_sql"
    INCREASE_RESOURCE = "increase_resource"
    WAIT_UPSTREAM = "wait_upstream"
    ROLLBACK = "rollback"
    MANUAL_FIX = "manual_fix"
    OTHER = "other"


class IncidentEvent(BaseModel):
    incident_id: str = Field(default_factory=lambda: new_id("inc"))
    idempotency_key: str | None = None
    source: IncidentSource = IncidentSource.SCHEDULER
    severity: Severity = Severity.P2
    task_id: str
    task_name: str
    project: str = "ieg-data-platform"
    biz_domain: str = "game"
    partition: str
    event_time: str = Field(default_factory=utc_now)
    trigger_reason: str
    raw_ref: str = ""
    requester: str = "oncall"

    @field_validator("task_id", "task_name", "partition", "trigger_reason")
    @classmethod
    def non_empty(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("field must be non-empty")
        return value.strip()

    @model_validator(mode="after")
    def set_default_idempotency_key(self) -> "IncidentEvent":
        if self.idempotency_key is None:
            normalized_reason = re.sub(r"\W+", "_", self.trigger_reason.lower()).strip("_")
            self.idempotency_key = f"{self.task_id}:{self.partition}:{normalized_reason}"
        return self

    @property
    def fingerprint(self) -> str:
        normalized_reason = re.sub(r"\W+", "_", self.trigger_reason.lower()).strip("_")
        return stable_hash(f"{self.task_id}:{self.partition}:{normalized_reason}")[:24]


class StateTransition(BaseModel):
    incident_id: str
    from_status: IncidentStatus | None = None
    to_status: IncidentStatus
    state_version: int
    transition_reason: str
    actor: Actor = Actor.SYSTEM
    trace_id: str
    audit_id: str
    created_at: str = Field(default_factory=utc_now)


class IncidentRecord(BaseModel):
    incident_id: str
    fingerprint: str
    event: IncidentEvent
    status: IncidentStatus = IncidentStatus.NEW
    state_version: int = 0
    report_id: str | None = None
    trace_id: str = Field(default_factory=lambda: new_id("trace"))
    audit_ids: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)


class AdapterBudget(BaseModel):
    incident_id: str
    adapter: Literal["scheduler", "logs", "metrics", "lineage", "metadata", "dq"]
    priority: Severity
    timeout_ms: int
    max_retries: int = 0
    max_result_bytes: int = 256_000
    freshness_requirement: Literal["strict", "best_effort"] = "best_effort"
    fallback_allowed: bool = True


class EvidenceRef(BaseModel):
    ref_id: str
    source: str
    summary: str


class SchedulerEvent(BaseModel):
    ref_id: str
    event_type: str
    event_time: str
    summary: str


class LogFinding(BaseModel):
    ref_id: str
    pattern: str
    redacted_excerpt: str
    line_range: str = "1-1"
    confidence: float = Field(ge=0, le=1)


class MetricFinding(BaseModel):
    ref_id: str
    metric: str
    window: str
    value: float
    threshold: float


class LineageData(BaseModel):
    upstream_tasks: list[str] = Field(default_factory=list)
    downstream_tasks: list[str] = Field(default_factory=list)
    downstream_tables: list[str] = Field(default_factory=list)
    downstream_reports: list[str] = Field(default_factory=list)
    downstream_owners: list[str] = Field(default_factory=list)
    impact_truncated: bool = False
    omitted_counts: dict[str, int] = Field(default_factory=dict)


class MetadataTable(BaseModel):
    name: str
    schema_version: str = "v1"
    data_labels: list[str] = Field(default_factory=list)


class DQFinding(BaseModel):
    ref_id: str
    rule_id: str
    partition: str
    actual: str
    expected: str


class RedactionSummary(BaseModel):
    policy_version: str = "pii-v1"
    matched_types: list[str] = Field(default_factory=list)
    raw_sensitive_values_removed: bool = True
    raw_sensitive_values_in_report: bool = False


class EvidencePacket(BaseModel):
    incident_id: str
    task: dict[str, Any]
    scheduler_events: list[SchedulerEvent] = Field(default_factory=list)
    log_findings: list[LogFinding] = Field(default_factory=list)
    metric_findings: list[MetricFinding] = Field(default_factory=list)
    lineage: LineageData = Field(default_factory=LineageData)
    metadata: list[MetadataTable] = Field(default_factory=list)
    dq_findings: list[DQFinding] = Field(default_factory=list)
    redaction: RedactionSummary = Field(default_factory=RedactionSummary)
    missing_evidence: list[str] = Field(default_factory=list)

    def evidence_ids(self) -> set[str]:
        ids: set[str] = set()
        ids.update(item.ref_id for item in self.scheduler_events)
        ids.update(item.ref_id for item in self.log_findings)
        ids.update(item.ref_id for item in self.metric_findings)
        ids.update(item.ref_id for item in self.dq_findings)
        return ids

    def known_entities(self) -> set[str]:
        values = {
            str(self.task.get("task_id", "")),
            str(self.task.get("task_name", "")),
            str(self.task.get("owner", "")),
        }
        values.update(self.lineage.upstream_tasks)
        values.update(self.lineage.downstream_tasks)
        values.update(self.lineage.downstream_tables)
        values.update(self.lineage.downstream_reports)
        values.update(self.lineage.downstream_owners)
        values.update(table.name for table in self.metadata)
        return {value for value in values if value}


class SuggestedAction(BaseModel):
    action: str
    risk: ActionRisk = ActionRisk.LOW
    requires_human_approval: bool = True


class RootCauseCandidate(BaseModel):
    incident_id: str
    cause_code: RootCauseCode
    confidence: float = Field(ge=0, le=1)
    evidence_refs: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    suggested_actions: list[SuggestedAction] = Field(default_factory=list)

    @model_validator(mode="after")
    def require_evidence_unless_unknown(self) -> "RootCauseCandidate":
        if self.cause_code != RootCauseCode.UNKNOWN_WITH_EVIDENCE and not self.evidence_refs:
            raise ValueError("root cause candidate requires evidence_refs")
        return self


class RerunPlan(BaseModel):
    required: bool = False
    partitions: list[str] = Field(default_factory=list)
    dependency_order: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True


class IncidentImpact(BaseModel):
    downstream_tasks: list[str] = Field(default_factory=list)
    downstream_tables: list[str] = Field(default_factory=list)
    downstream_reports: list[str] = Field(default_factory=list)
    business_impact: str = ""


class IncidentReport(BaseModel):
    report_id: str = Field(default_factory=lambda: new_id("rep"))
    incident_id: str
    report_version: int = 1
    idempotency_key: str | None = None
    severity: Severity
    summary: str
    primary_root_cause: RootCauseCandidate
    alternative_causes: list[RootCauseCandidate] = Field(default_factory=list)
    impact: IncidentImpact = Field(default_factory=IncidentImpact)
    repair_suggestions: list[SuggestedAction] = Field(default_factory=list)
    rerun_plan: RerunPlan = Field(default_factory=RerunPlan)
    redaction_summary: RedactionSummary = Field(default_factory=RedactionSummary)
    audit_id: str
    feedback_required: bool = True
    evidence_refs: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def set_idempotency_and_validate_redaction(self) -> "IncidentReport":
        if self.idempotency_key is None:
            self.idempotency_key = f"{self.incident_id}:{self.report_version}:report"
        if self.redaction_summary.raw_sensitive_values_in_report:
            raise ValueError("raw sensitive values are not allowed in reports")
        return self


class PublishRequest(BaseModel):
    incident_id: str
    report_id: str
    report_version: int = 1
    destination: Literal["ticket", "chat"]
    idempotency_key: str | None = None
    payload_hash: str
    retry_count: int = 0
    trace_id: str

    @model_validator(mode="after")
    def set_and_validate_key(self) -> "PublishRequest":
        expected = f"{self.incident_id}:{self.report_version}:{self.destination}"
        if self.idempotency_key is None:
            self.idempotency_key = expected
        if self.idempotency_key != expected:
            raise ValueError(f"idempotency_key must be {expected}")
        return self


class PublishResult(BaseModel):
    destination: Literal["ticket", "chat"]
    idempotency_key: str
    status: Literal["published", "duplicate", "retry_pending", "rejected"]
    external_ref: str | None = None
    message: str = ""


class HumanFeedback(BaseModel):
    report_id: str
    incident_id: str
    feedback_id: str = Field(default_factory=lambda: new_id("fb"))
    reviewer: str
    root_cause_judgement: FeedbackJudgement
    true_root_cause: str = ""
    suggestion_usefulness: Usefulness = Usefulness.PARTIALLY_USEFUL
    rerun_needed: Literal["yes", "no", "executed", "not_applicable"] = "not_applicable"
    final_action: FinalAction = FinalAction.OTHER
    review_note: str = ""
    created_at: str = Field(default_factory=utc_now)


class RuleSuggestion(BaseModel):
    suggestion_id: str = Field(default_factory=lambda: new_id("rule"))
    incident_id: str
    report_id: str
    candidate_summary: str
    evidence_refs: list[str] = Field(default_factory=list)
    status: Literal["candidate", "approved", "rejected"] = "candidate"
    created_at: str = Field(default_factory=utc_now)


class AuditEvent(BaseModel):
    audit_id: str = Field(default_factory=lambda: new_id("audit"))
    incident_id: str | None = None
    event_type: str
    actor: Actor = Actor.SYSTEM
    trace_id: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now)
