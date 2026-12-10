"""Pydantic data contracts and LangGraph workflow state definitions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# 1. Input & Retrieval Schemas
# ---------------------------------------------------------------------------


class UserQuery(BaseModel):
    """Validated user request entering the pipeline."""

    question: str = Field(..., min_length=5, max_length=1000)
    search_mode: Literal["both", "synthetic_only", "pubmed_only"] = "both"
    recipient_email: str | None = None

    @field_validator("question")
    @classmethod
    def strip_question(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 5:
            raise ValueError("Research question must be at least 5 non-space characters.")
        return cleaned


class StudyRecord(BaseModel):
    """Normalized clinical record from either local synthetic RAG or live PubMed."""

    record_id: str = Field(..., description="SYNxxx for synthetic, PMID:xxxx for PubMed")
    pmid: str | None = None
    source_type: Literal["synthetic", "pubmed"]
    title: str
    publication_year: int | None = None
    publication_types: list[str] = Field(default_factory=list)
    abstract: str
    url: str | None = Field(
        default=None, description="PubMed URL for real studies; None for synthetic"
    )
    retrieval_score: float | None = None
    search_date: str | None = None


class SearchResult(BaseModel):
    """Output of the Search / Retrieval Agent keeping synthetic and real records separate."""

    query_used_for_pubmed: str | None = None
    search_date: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    recent_definition: str = Field(
        default="Publications from the last 5 years (and meeting the >= 2015 screening rule)."
    )
    synthetic_records: list[StudyRecord] = Field(default_factory=list)
    pubmed_records: list[StudyRecord] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 2. Eligibility Agent Schemas
# ---------------------------------------------------------------------------


class ScreeningDecision(BaseModel):
    """Eligibility verdict for a single study under the assignment screening rules."""

    record_id: str
    source_type: Literal["synthetic", "pubmed"]
    title: str
    publication_year: int | None = None
    decision: Literal["include", "exclude", "needs_review"]
    failed_rules: list[str] = Field(
        default_factory=list,
        description="Explicitly named failed rule(s) when decision == 'exclude'",
    )
    missing_details: list[str] = Field(
        default_factory=list,
        description="Required detail(s) missing or unclear when decision == 'needs_review'",
    )
    rationale: str = Field(..., description="Concise explanation referencing the rules")
    supporting_quote: str = Field(
        ..., description="Verbatim supporting excerpt from the study abstract"
    )
    url: str | None = None


class EligibilityBatchOutput(BaseModel):
    """Structured output returned by the Eligibility Agent."""

    decisions: list[ScreeningDecision] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 3. Summarizer Agent Schemas
# ---------------------------------------------------------------------------


class EvidenceRow(BaseModel):
    """One row in the cited evidence table (included studies only)."""

    record_id: str
    source_type: Literal["synthetic", "pubmed"]
    title: str
    publication_year: int | None = None
    study_design: str
    sample_size: str = Field(..., description="Reported total N and arm split if stated")
    intervention_vs_comparator: str
    primary_outcome: str
    key_finding: str = Field(
        ..., description="Exact reported counts/results without inventing CIs or p-values"
    )
    limitations: str
    citation_url: str | None = None


class SynthesisReport(BaseModel):
    """Structured cited summary with strict separation of synthetic vs. live PubMed."""

    email_subject: str
    search_date: str
    recent_definition: str
    synthetic_evidence_table: list[EvidenceRow] = Field(default_factory=list)
    synthetic_plain_language_synthesis: str = Field(
        ..., description="Plain-language summary of included synthetic studies ONLY"
    )
    pubmed_evidence_table: list[EvidenceRow] = Field(default_factory=list)
    pubmed_plain_language_synthesis: str = Field(
        ..., description="Plain-language summary of included live PubMed studies ONLY"
    )
    screening_decisions_summary: str = Field(
        ..., description="Summary of excluded and needs-review studies with reasons"
    )
    limitations_and_missing_evidence: list[str] = Field(default_factory=list)
    safety_disclaimer: str = Field(
        default=(
            "Disclaimer: Synthetic records (SYN001-SYN008) are fictional test fixtures, not real "
            "clinical evidence. This prototype does not provide medical advice."
        )
    )


# ---------------------------------------------------------------------------
# 4. Critic Agent Schema
# ---------------------------------------------------------------------------


class CriticReview(BaseModel):
    """Critic Agent's audit of the Summarizer draft."""

    verdict: Literal["pass", "revise"]
    issues_found: list[str] = Field(default_factory=list)
    required_fixes: list[str] = Field(default_factory=list)
    checks_summary: str = Field(
        ..., description="Brief summary of grounding, separation, and rule-adherence checks"
    )


# ---------------------------------------------------------------------------
# 5. Human Review & Gmail Delivery Schemas
# ---------------------------------------------------------------------------


class ApprovalRecord(BaseModel):
    """Audit trail of the human-in-the-loop review decision."""

    status: Literal["pending", "approved", "rejected", "changes_requested"] = "pending"
    recipient: str = ""
    subject: str = ""
    content_hash: str = ""
    human_feedback: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)


class DeliveryRecord(BaseModel):
    """Audit trail of Gmail delivery with idempotency protection."""

    status: Literal[
        "not_sent",
        "sent",
        "failed",
        "uncertain_do_not_resend",
        "duplicate_blocked",
    ] = "not_sent"
    idempotency_key: str = ""
    recipient: str = ""
    subject: str = ""
    gmail_message_id: str | None = None
    error_message: str | None = None
    timestamp: str = Field(default_factory=utc_now_iso)


# ---------------------------------------------------------------------------
# 6. LangGraph Shared State
# ---------------------------------------------------------------------------


class ScreenerState(TypedDict, total=False):
    """State passed between nodes in the LangGraph orchestrator."""

    # Input
    question: str
    search_mode: Literal["both", "synthetic_only", "pubmed_only"]
    recipient_email: str

    # Stage 1: Search / Retrieval
    search_result: SearchResult

    # Stage 2: Eligibility
    screening_decisions: list[ScreeningDecision]

    # Stage 3: Summarizer
    report: SynthesisReport

    # Stage 4: Critic & Revision Loop
    critic_review: CriticReview
    revision_count: int
    max_revisions: int
    human_change_request: str

    # Stage 5: Human Review & Delivery
    approval: ApprovalRecord
    delivery: DeliveryRecord

    # Telemetry & Diagnostics
    errors: list[str]
    warnings: list[str]
    agent_telemetry: list[dict[str, Any]]
