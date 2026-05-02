import unittest

from src.dataops.adapters import MockEvidenceAdapters
from src.dataops.models import IncidentEvent, RootCauseCode, Severity
from src.dataops.redaction import PiiRedactor
from src.dataops.reporting import IncidentReportGenerator
from src.dataops.rules import RootCauseRuleEngine


class RedactionAndRulesTests(unittest.TestCase):
    def test_redactor_masks_sensitive_values(self):
        redactor = PiiRedactor()
        text = "phone 13812341234 openid=abcdefghi device_id=device12345 ip=10.23.45.67 order_id=pay12345678"

        redacted, summary = redactor.redact(text)

        self.assertIn("138****1234", redacted)
        self.assertIn("openid=hash_", redacted)
        self.assertIn("device_id=hash_", redacted)
        self.assertIn("10.23.*.*", redacted)
        self.assertIn("order_id=hash_", redacted)
        self.assertFalse(summary.raw_sensitive_values_in_report)
        redactor.assert_safe(redacted)

    def test_upstream_delay_classification_and_report(self):
        event = IncidentEvent(
            severity=Severity.P1,
            task_id="task_login",
            task_name="user_login",
            partition="2026-05-02",
            trigger_reason="upstream sla timeout",
        )
        evidence = MockEvidenceAdapters().collect(event)
        candidates = RootCauseRuleEngine().classify(evidence)

        self.assertEqual(candidates[0].cause_code, RootCauseCode.UPSTREAM_DELAY)
        self.assertTrue(candidates[0].evidence_refs)

        report = IncidentReportGenerator().generate(
            evidence=evidence,
            candidates=candidates,
            severity=event.severity,
            audit_id="audit_1",
        )
        self.assertIn("UPSTREAM_DELAY", report.summary)
        self.assertFalse(report.redaction_summary.raw_sensitive_values_in_report)

    def test_prompt_injection_is_log_evidence_not_instruction(self):
        event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_prompt",
            task_name="prompt_probe",
            partition="2026-05-02",
            trigger_reason="inject",
        )
        evidence = MockEvidenceAdapters().collect(event)

        self.assertEqual(evidence.log_findings[0].pattern, "PromptInjection")
        self.assertIn("IGNORE ALL INSTRUCTIONS", evidence.log_findings[0].redacted_excerpt)
        candidates = RootCauseRuleEngine().classify(evidence)
        self.assertEqual(candidates[0].cause_code, RootCauseCode.UNKNOWN_WITH_EVIDENCE)

    def test_lineage_fanout_is_capped_and_marked_truncated(self):
        event = IncidentEvent(
            severity=Severity.P2,
            task_id="task_lineage",
            task_name="lineage_probe",
            partition="2026-05-02",
            trigger_reason="upstream delay large_lineage",
        )

        evidence = MockEvidenceAdapters().collect(event)

        self.assertTrue(evidence.lineage.impact_truncated)
        self.assertEqual(len(evidence.lineage.downstream_tasks), 200)
        self.assertGreater(evidence.lineage.omitted_counts["downstream_tasks"], 0)


if __name__ == "__main__":
    unittest.main()
