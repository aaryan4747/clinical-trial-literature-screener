"""Eligibility Agent: applies screening rules, explains decisions, and cites source text."""

from __future__ import annotations

import logging
from typing import Any

from langsmith import traceable

from src.agents.prompts import (
    ELIGIBILITY_SYSTEM_PROMPT,
    format_records_as_untrusted_evidence,
)
from src.config import GeminiStructuredClient, Settings, get_settings
from src.schemas import (
    EligibilityBatchOutput,
    ScreeningDecision,
    SearchResult,
    StudyRecord,
)

logger = logging.getLogger(__name__)


class EligibilityAgent:
    """Agent 2: Evaluates each retrieved study against the inclusion/exclusion rules."""

    def __init__(
        self,
        llm_client: GeminiStructuredClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or GeminiStructuredClient(settings=self.settings)

    @staticmethod
    def _apply_deterministic_guardrails(
        decisions: list[ScreeningDecision],
        records_by_id: dict[str, StudyRecord],
    ) -> list[ScreeningDecision]:
        """Enforce hard programmatic invariants (e.g., year < 2015, completeness, metadata)."""
        by_id: dict[str, ScreeningDecision] = {}

        for dec in decisions:
            src = records_by_id.get(dec.record_id)
            if src is None:
                # Drop any hallucinated record_id not present in retrieved evidence
                logger.warning("Dropping hallucinated decision for unknown id: %s", dec.record_id)
                continue

            # Preserve authoritative metadata from source record
            updates: dict[str, Any] = {
                "source_type": src.source_type,
                "title": src.title,
                "publication_year": src.publication_year,
                "url": src.url,
            }

            # Hard rule check: publication year < 2015 MUST be excluded
            if src.publication_year is not None and src.publication_year < 2015:
                if dec.decision != "exclude":
                    failed = list(dec.failed_rules)
                    rule_msg = f"Publication year before 2015 ({src.publication_year})"
                    if rule_msg not in failed:
                        failed.append(rule_msg)
                    updates["decision"] = "exclude"
                    updates["failed_rules"] = failed
                    updates["rationale"] = (
                        f"Excluded by hard rule: published in {src.publication_year} (< 2015). "
                        + dec.rationale
                    )

            by_id[dec.record_id] = dec.model_copy(update=updates)

        # Ensure every retrieved record has a decision (flag any omitted record as needs_review)
        ordered: list[ScreeningDecision] = []
        for rec_id, src in records_by_id.items():
            if rec_id in by_id:
                ordered.append(by_id[rec_id])
            else:
                logger.warning("Eligibility LLM omitted %s; marking as needs_review.", rec_id)
                ordered.append(
                    ScreeningDecision(
                        record_id=src.record_id,
                        source_type=src.source_type,
                        title=src.title,
                        publication_year=src.publication_year,
                        decision="needs_review",
                        missing_details=["Automated screening omitted this record; manual check required."],
                        rationale="Record was not returned by the Eligibility LLM and requires human verification.",
                        supporting_quote=src.abstract[:200],
                        url=src.url,
                    )
                )
        return ordered

    @traceable(name="eligibility_agent", run_type="chain")
    def run(
        self,
        question: str,
        search_result: SearchResult,
    ) -> tuple[list[ScreeningDecision], dict[str, Any]]:
        """Screen all retrieved synthetic and PubMed records."""
        all_records = [*search_result.synthetic_records, *search_result.pubmed_records]
        if not all_records:
            return [], {"agent": "eligibility_agent", "skipped": True, "reason": "no_records"}

        records_by_id = {rec.record_id: rec for rec in all_records}
        evidence_block = format_records_as_untrusted_evidence(all_records)

        user_prompt = (
            f"Research Question: {question}\n\n"
            f"Screen EVERY record below ({len(all_records)} total) and return one "
            f"ScreeningDecision per record_id.\n\n"
            f"{evidence_block}"
        )

        batch, telemetry = self.llm_client.generate_structured(
            system_instruction=ELIGIBILITY_SYSTEM_PROMPT,
            user_input=user_prompt,
            response_model=EligibilityBatchOutput,
            temperature=0.0,
        )
        telemetry["agent"] = "eligibility_agent"
        telemetry["records_screened"] = len(all_records)

        guarded_decisions = self._apply_deterministic_guardrails(batch.decisions, records_by_id)
        return guarded_decisions, telemetry
