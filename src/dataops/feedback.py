"""Human feedback and rule suggestion workflow."""

from __future__ import annotations

from .models import FeedbackJudgement, HumanFeedback, RuleSuggestion
from .storage import DataOpsStore


class FeedbackService:
    """Captures engineer feedback without auto-publishing rules."""

    def __init__(self, store: DataOpsStore):
        self.store = store

    def submit(self, feedback: HumanFeedback, evidence_refs: list[str]) -> RuleSuggestion | None:
        self.store.feedback.put(feedback.feedback_id, feedback)
        if feedback.root_cause_judgement not in {FeedbackJudgement.WRONG, FeedbackJudgement.PARTIALLY_CORRECT}:
            return None

        summary = feedback.true_root_cause or feedback.review_note or "Root cause correction requires owner review."
        suggestion = RuleSuggestion(
            incident_id=feedback.incident_id,
            report_id=feedback.report_id,
            candidate_summary=summary,
            evidence_refs=evidence_refs,
        )
        self.store.rule_suggestions.put(suggestion.suggestion_id, suggestion)
        return suggestion

