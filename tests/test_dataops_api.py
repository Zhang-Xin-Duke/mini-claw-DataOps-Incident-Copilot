import unittest

from fastapi.testclient import TestClient

from api import app


class DataOpsApiTests(unittest.TestCase):
    def test_create_get_report_and_feedback(self):
        client = TestClient(app)
        payload = {
            "source": "scheduler",
            "severity": "P1",
            "task_id": "api_task",
            "task_name": "api_login",
            "partition": "2026-05-02",
            "trigger_reason": "upstream sla timeout",
        }

        created = client.post("/v1/incidents", json=payload)
        self.assertEqual(created.status_code, 200)
        body = created.json()
        incident_id = body["incident"]["incident_id"]
        report_id = body["report"]["report_id"]

        got = client.get(f"/v1/incidents/{incident_id}")
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got.json()["incident_id"], incident_id)

        report = client.get(f"/v1/incidents/{incident_id}/report")
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.json()["report_id"], report_id)

        rerun = client.get(f"/v1/incidents/{incident_id}/rerun-plan")
        self.assertEqual(rerun.status_code, 200)
        self.assertTrue(rerun.json()["requires_human_approval"])

        feedback = client.post(
            f"/v1/incidents/{incident_id}/feedback",
            json={
                "report_id": report_id,
                "incident_id": incident_id,
                "reviewer": "api_engineer",
                "root_cause_judgement": "correct",
                "true_root_cause": "upstream was late",
            },
        )
        self.assertEqual(feedback.status_code, 200)
        self.assertEqual(feedback.json()["incident"]["status"], "KNOWLEDGE_CAPTURED")


if __name__ == "__main__":
    unittest.main()

