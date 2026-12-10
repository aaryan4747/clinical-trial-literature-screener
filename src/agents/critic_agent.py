"""Critic Agent: audits the synthesis draft for grounding, contradictions, and rule compliance."""

from __future__ import annotations

import json
import logging
from typing import Any

from langsmith import traceable

from src.agents.prompts import (
    CRITIC_SYSTEM_PROMPT,
    format_records_as_untrusted_evidence,
)
from src.config import GeminiStructuredClient, Settings, get_settings
from src.schemas import (
    CriticReview,
    ScreeningDecision,
    SearchResult,
    SynthesisReport,
)

logger = logging.getLogger(__name__)


class CriticAgent:
    """Agent 4: Verifies claims, separation of sources, and completeness before human review."""

    def __init__(
        self,
        llm_client: GeminiStructuredClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or GeminiStructuredClient(settings=self.settings)

    @traceable(name="critic_agent", run_type="chain")
    def run(
        self,
        *,
        question: str,
        search_result: SearchResult,
        decisions: list[ScreeningDecision],
        report: SynthesisReport,
        human_change_request: str = "",
    ) -> tuple[CriticReview, dict[str, Any]]:
        """Audit `report` against source abstracts and screening decisions."""
        all_records = [*search_result.synthetic_records, *search_result.pubmed_records]

        sections = [
            f"Research Question: {question}",
            f"Search Date: {search_result.search_date}",
            f"Recent Definition: {search_result.recent_definition}",
            "",
            "=== SOURCE ABSTRACTS ===",
            format_records_as_untrusted_evidence(all_records),
            "",
            "=== ELIGIBILITY DECISIONS ===",
            json.dumps([d.model_dump() for d in decisions], indent=2),
            "",
            "=== DRAFT SYNTHESIS REPORT TO AUDIT ===",
            report.model_dump_json(indent=2),
        ]

        if human_change_request.strip():
            sections.extend(
                [
                    "",
                    "=== HUMAN CHANGE REQUEST THAT DRAFT MUST SATISFY ===",
                    human_change_request.strip(),
                ]
            )

        review, telemetry = self.llm_client.generate_structured(
            system_instruction=CRITIC_SYSTEM_PROMPT,
            user_input="\n".join(sections),
            response_model=CriticReview,
            temperature=0.0,
        )
        telemetry["agent"] = "critic_agent"
        telemetry["verdict"] = review.verdict
        return review, telemetry
