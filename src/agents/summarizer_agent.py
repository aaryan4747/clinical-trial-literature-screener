"""Summarizer Agent: extracts study details and writes a cited synthesis for included studies only."""

from __future__ import annotations

import json
import logging
from typing import Any

from langsmith import traceable

from src.agents.prompts import (
    SUMMARIZER_SYSTEM_PROMPT,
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


class SummarizerAgent:
    """Agent 3: Produces separate cited evidence tables and syntheses for synthetic vs. PubMed."""

    def __init__(
        self,
        llm_client: GeminiStructuredClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client or GeminiStructuredClient(settings=self.settings)

    @traceable(name="summarizer_agent", run_type="chain")
    def run(
        self,
        *,
        question: str,
        search_result: SearchResult,
        decisions: list[ScreeningDecision],
        critic_review: CriticReview | None = None,
        human_change_request: str = "",
        previous_report: SynthesisReport | None = None,
    ) -> tuple[SynthesisReport, dict[str, Any]]:
        """Generate (or revise) a SynthesisReport using ONLY included studies."""
        records_by_id = {
            rec.record_id: rec
            for rec in (*search_result.synthetic_records, *search_result.pubmed_records)
        }

        included_synthetic = [
            records_by_id[d.record_id]
            for d in decisions
            if d.decision == "include" and d.source_type == "synthetic" and d.record_id in records_by_id
        ]
        included_pubmed = [
            records_by_id[d.record_id]
            for d in decisions
            if d.decision == "include" and d.source_type == "pubmed" and d.record_id in records_by_id
        ]

        non_included_summary_data = [
            {
                "record_id": d.record_id,
                "source_type": d.source_type,
                "title": d.title,
                "publication_year": d.publication_year,
                "decision": d.decision,
                "failed_rules": d.failed_rules,
                "missing_details": d.missing_details,
                "rationale": d.rationale,
                "supporting_quote": d.supporting_quote,
                "url": d.url,
            }
            for d in decisions
            if d.decision != "include"
        ]

        sections = [
            f"Research Question: {question}",
            f"Search Date: {search_result.search_date}",
            f"Recent Definition: {search_result.recent_definition}",
            f"Retrieval Warnings: {json.dumps(search_result.warnings)}",
            f"Retrieval Errors: {json.dumps(search_result.errors)}",
            "",
            "=== INCLUDED SYNTHETIC STUDIES (ENTER SYNTHETIC TABLE & SYNTHESIS ONLY) ===",
            format_records_as_untrusted_evidence(included_synthetic),
            "",
            "=== INCLUDED LIVE PUBMED STUDIES (ENTER PUBMED TABLE & SYNTHESIS ONLY) ===",
            format_records_as_untrusted_evidence(included_pubmed),
            "",
            "=== EXCLUDED & NEEDS-REVIEW DECISIONS (DO NOT SYNTHESIZE; SUMMARIZE REASONS ONLY) ===",
            json.dumps(non_included_summary_data, indent=2),
        ]

        if critic_review and critic_review.verdict == "revise":
            sections.extend(
                [
                    "",
                    "=== CRITIC FEEDBACK (FIX ALL ITEMS BELOW) ===",
                    json.dumps(critic_review.model_dump(), indent=2),
                ]
            )

        if human_change_request.strip():
            sections.extend(
                [
                    "",
                    "=== HUMAN REVIEWER CHANGE REQUEST (ADDRESS CAREFULLY) ===",
                    human_change_request.strip(),
                ]
            )

        if previous_report is not None and (critic_review or human_change_request.strip()):
            sections.extend(
                [
                    "",
                    "=== PREVIOUS DRAFT (FOR REVISION REFERENCE) ===",
                    previous_report.model_dump_json(indent=2),
                ]
            )

        report, telemetry = self.llm_client.generate_structured(
            system_instruction=SUMMARIZER_SYSTEM_PROMPT,
            user_input="\n".join(sections),
            response_model=SynthesisReport,
            temperature=0.0,
        )
        telemetry["agent"] = "summarizer_agent"
        telemetry["included_synthetic_count"] = len(included_synthetic)
        telemetry["included_pubmed_count"] = len(included_pubmed)
        return report, telemetry
