import unittest

from pydantic import ValidationError

from src.dataops.models import (
    IncidentEvent,
    PublishRequest,
    RootCauseCandidate,
    RootCauseCode,
    Severity,
    stable_hash,
)


class DataOpsModelTests(unittest.TestCase):
    def test_incident_event_defaults_idempotency_key_and_fingerprint(self):
        event = IncidentEvent(
            source="scheduler",
            severity=Severity.P1,
            task_id="task_1",
            task_name="dwd_login",
            partition="2026-05-02",
            trigger_reason="upstream delay",
        )

        self.assertEqual(event.idempotency_key, "task_1:2026-05-02:upstream_delay")
        self.assertEqual(len(event.fingerprint), 24)

    def test_root_cause_requires_evidence_unless_unknown(self):
        with self.assertRaises(ValidationError):
            RootCauseCandidate(
                incident_id="inc_1",
                cause_code=RootCauseCode.UPSTREAM_DELAY,
                confidence=0.8,
                evidence_refs=[],
            )

        candidate = RootCauseCandidate(
            incident_id="inc_1",
            cause_code=RootCauseCode.UNKNOWN_WITH_EVIDENCE,
            confidence=0.2,
            evidence_refs=[],
        )
        self.assertEqual(candidate.cause_code, RootCauseCode.UNKNOWN_WITH_EVIDENCE)

    def test_publish_request_enforces_destination_scoped_idempotency(self):
        request = PublishRequest(
            incident_id="inc_1",
            report_id="rep_1",
            report_version=2,
            destination="chat",
            payload_hash=stable_hash("payload"),
            trace_id="trace_1",
        )
        self.assertEqual(request.idempotency_key, "inc_1:2:chat")

        with self.assertRaises(ValidationError):
            PublishRequest(
                incident_id="inc_1",
                report_id="rep_1",
                report_version=2,
                destination="chat",
                idempotency_key="bad-key",
                payload_hash=stable_hash("payload"),
                trace_id="trace_1",
            )


if __name__ == "__main__":
    unittest.main()

