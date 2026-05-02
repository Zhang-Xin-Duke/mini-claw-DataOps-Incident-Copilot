import tempfile
import unittest
from pathlib import Path

from src.dataops.models import FeedbackJudgement, FinalAction, HumanFeedback, IncidentEvent, IncidentStatus, Severity
from src.dataops.reporting import IncidentReportGenerator
from src.dataops.service import DataOpsIncidentService
from src.dataops.storage import DataOpsStore


class DataOpsServiceTests(unittest.TestCase):
    def make_service(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return DataOpsIncidentService(DataOpsStore(Path(tmp.name)))

    def test_full_incident_to_report_publish_feedback_path(self):
        service = self.make_service()
        event = IncidentEvent(
            severity=Severity.P1,
            task_id="task_login",
            task_name="user_login",
            partition="2026-05-02",
            trigger_reason="upstream sla timeout",
        )

        result = service.create_incident(event)

        incident = result["incident"]
        report = result["report"]
        publish_results = result["publish_results"]
        self.assertEqual(incident.status, IncidentStatus.AWAITING_FEEDBACK)
        self.assertEqual(report.primary_root_cause.cause_code.value, "UPSTREAM_DELAY")
        self.assertEqual([item.status for item in publish_results], ["published", "published"])

        feedback = HumanFeedback(
            report_id=report.report_id,
            incident_id=incident.incident_id,
            reviewer="engineer_a",
            root_cause_judgement=FeedbackJudgement.CORRECT,
            true_root_cause="upstream finished late",
            final_action=FinalAction.WAIT_UPSTREAM,
        )
        feedback_result = service.submit_feedback(incident.incident_id, feedback)
        self.assertEqual(feedback_result["incident"].status, IncidentStatus.KNOWLEDGE_CAPTURED)
        self.assertIsNone(feedback_result["rule_suggestion"])

    def test_duplicate_alert_suppressed(self):
        service = self.make_service()
        event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_dup",
            task_name="duplicate_task",
            partition="2026-05-02",
            trigger_reason="upstream delay",
        )

        first = service.create_incident(event)
        duplicate_event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_dup",
            task_name="duplicate_task",
            partition="2026-05-02",
            trigger_reason="upstream delay",
        )
        second = service.create_incident(duplicate_event)

        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(first["incident"].incident_id, second["incident"].incident_id)

    def test_adapter_timeout_creates_partial_report(self):
        service = self.make_service()
        event = IncidentEvent(
            severity=Severity.P1,
            task_id="task_partial",
            task_name="partial_task",
            partition="2026-05-02",
            trigger_reason="upstream delay log_timeout",
        )

        result = service.create_incident(event)

        report = result["report"]
        self.assertIn("logs", report.missing_evidence)
        chat_result = result["publish_results"][1]
        ledger = service.store.publish_ledger.get(chat_result.idempotency_key)
        self.assertIn("证据状态: partial", ledger["payload"])

    def test_ticket_outage_queues_outbox_and_retry_is_idempotent(self):
        service = self.make_service()
        event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_outbox",
            task_name="outbox_task",
            partition="2026-05-02",
            trigger_reason="resource oom",
        )

        result = service.create_incident(event, simulate_ticket_outage=True)

        self.assertEqual(result["incident"].status, IncidentStatus.PUBLISH_RETRY)
        self.assertEqual(result["publish_results"][0].status, "retry_pending")

        retry_results = service.publisher.retry_outbox()
        self.assertEqual(retry_results[0].status, "published")
        retry_results_again = service.publisher.retry_outbox()
        self.assertEqual(retry_results_again[0].status, "duplicate")

    def test_wrong_feedback_creates_rule_suggestion_only(self):
        service = self.make_service()
        event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_feedback",
            task_name="feedback_task",
            partition="2026-05-02",
            trigger_reason="sql error",
        )
        result = service.create_incident(event)
        report = result["report"]

        feedback = HumanFeedback(
            report_id=report.report_id,
            incident_id=event.incident_id,
            reviewer="engineer_b",
            root_cause_judgement=FeedbackJudgement.WRONG,
            true_root_cause="schema changed upstream",
        )
        feedback_result = service.submit_feedback(event.incident_id, feedback)

        self.assertIsNotNone(feedback_result["rule_suggestion"])
        self.assertEqual(feedback_result["rule_suggestion"].status, "candidate")

    def test_report_validator_rejects_unsupported_entities(self):
        service = self.make_service()
        event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_validator",
            task_name="validator_task",
            partition="2026-05-02",
            trigger_reason="upstream delay",
        )
        evidence = service.adapters.collect(event)
        candidates = service.rules.classify(evidence)
        report = IncidentReportGenerator().generate(
            evidence=evidence,
            candidates=candidates,
            severity=event.severity,
            audit_id="audit_1",
        )
        report.impact.downstream_tasks.append("hallucinated_task")

        with self.assertRaises(ValueError):
            IncidentReportGenerator().validator.validate(report, evidence)


if __name__ == "__main__":
    unittest.main()
