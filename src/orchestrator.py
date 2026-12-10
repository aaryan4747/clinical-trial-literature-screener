"""LangGraph Orchestrator coordinating the 4 agents, revision loops, human review, and Gmail delivery."""

from __future__ import annotations

import logging
from typing import Any, Callable, Literal

from langgraph.graph import END, START, StateGraph
from langsmith import traceable

from src.agents import (
    CriticAgent,
    EligibilityAgent,
    SearchRetrievalAgent,
    SummarizerAgent,
)
from src.config import (
    AppError,
    GeminiStructuredClient,
    Settings,
    get_settings,
    redact_secrets,
)
from src.delivery.gmail_sender import (
    GmailSender,
    compute_content_hash,
    render_email_body,
)
from src.retrieval import PubMedClient, SyntheticRAGStore
from src.schemas import (
    ApprovalRecord,
    CriticReview,
    DeliveryRecord,
    ScreenerState,
    SearchResult,
    SynthesisReport,
    UserQuery,
    utc_now_iso,
)

logger = logging.getLogger(__name__)


class ScreenerOrchestrator:
    """Coordinates Search -> Eligibility -> Summarizer <-> Critic -> Human Review -> Gmail Delivery."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        llm_client: GeminiStructuredClient | None = None,
        rag_store: SyntheticRAGStore | None = None,
        pubmed_client: PubMedClient | None = None,
        search_agent: SearchRetrievalAgent | None = None,
        eligibility_agent: EligibilityAgent | None = None,
        summarizer_agent: SummarizerAgent | None = None,
        critic_agent: CriticAgent | None = None,
        gmail_sender: GmailSender | None = None,
        on_progress: Callable[[str], None] | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.llm_client = llm_client
        self._on_progress = on_progress

        # Lazily create shared LLM client only if agents weren't injected (helps mocked tests)
        if llm_client is None and any(
            a is None for a in (search_agent, eligibility_agent, summarizer_agent, critic_agent)
        ):
            self.llm_client = GeminiStructuredClient(settings=self.settings)

        self.search_agent = search_agent or SearchRetrievalAgent(
            rag_store=rag_store or SyntheticRAGStore(settings=self.settings),
            pubmed_client=pubmed_client or PubMedClient(settings=self.settings),
            llm_client=self.llm_client,
            settings=self.settings,
        )
        self.eligibility_agent = eligibility_agent or EligibilityAgent(
            llm_client=self.llm_client, settings=self.settings
        )
        self.summarizer_agent = summarizer_agent or SummarizerAgent(
            llm_client=self.llm_client, settings=self.settings
        )
        self.critic_agent = critic_agent or CriticAgent(
            llm_client=self.llm_client, settings=self.settings
        )
        self.gmail_sender = gmail_sender or GmailSender(settings=self.settings)

        self._screening_graph = self._build_screening_graph()
        self._revision_graph = self._build_revision_graph()

    # ------------------------------------------------------------------
    # LangGraph Node Definitions
    # ------------------------------------------------------------------

    def _emit_progress(self, message: str) -> None:
        """Emit live stage progress if a UI/CLI callback was supplied."""
        if self._on_progress is not None:
            self._on_progress(message)

    def _node_search(self, state: ScreenerState) -> dict[str, Any]:
        mode = state.get("search_mode", "both")
        self._emit_progress(f"[1/4] Search / Retrieval Agent: querying sources (mode={mode})...")
        query = UserQuery(
            question=state["question"],
            search_mode=mode,
            recipient_email=state.get("recipient_email") or None,
        )
        result, telemetry = self.search_agent.run(query)
        self._emit_progress(
            f"[1/4] Search complete: {len(result.synthetic_records)} synthetic, "
            f"{len(result.pubmed_records)} PubMed records."
        )
        return {
            "search_result": result,
            "warnings": [*state.get("warnings", []), *result.warnings],
            "errors": [*state.get("errors", []), *result.errors],
            "agent_telemetry": [*state.get("agent_telemetry", []), *telemetry],
        }

    def _node_eligibility(self, state: ScreenerState) -> dict[str, Any]:
        search_result = state["search_result"]
        total = len(search_result.synthetic_records) + len(search_result.pubmed_records)
        self._emit_progress(
            f"[2/4] Eligibility Agent: screening {total} candidate studies against rules..."
        )
        decisions, telemetry = self.eligibility_agent.run(
            question=state["question"],
            search_result=search_result,
        )
        included = sum(1 for d in decisions if d.decision == "include")
        self._emit_progress(
            f"[2/4] Eligibility complete: {included} included out of {len(decisions)} screened."
        )
        return {
            "screening_decisions": decisions,
            "agent_telemetry": [*state.get("agent_telemetry", []), telemetry],
        }

    def _node_summarizer(self, state: ScreenerState) -> dict[str, Any]:
        rev = state.get("revision_count", 0)
        suffix = f" (revision {rev})" if rev > 0 else ""
        self._emit_progress(
            f"[3/4] Summarizer Agent: drafting cited evidence tables & synthesis{suffix}..."
        )
        report, telemetry = self.summarizer_agent.run(
            question=state["question"],
            search_result=state["search_result"],
            decisions=state.get("screening_decisions", []),
            critic_review=state.get("critic_review"),
            human_change_request=state.get("human_change_request", ""),
            previous_report=state.get("report"),
        )
        self._emit_progress("[3/4] Summarizer complete.")
        return {
            "report": report,
            "agent_telemetry": [*state.get("agent_telemetry", []), telemetry],
        }

    def _node_critic(self, state: ScreenerState) -> dict[str, Any]:
        self._emit_progress(
            "[4/4] Critic Agent: auditing claims, citations & synthetic/PubMed separation..."
        )
        review, telemetry = self.critic_agent.run(
            question=state["question"],
            search_result=state["search_result"],
            decisions=state.get("screening_decisions", []),
            report=state["report"],
            human_change_request=state.get("human_change_request", ""),
        )
        self._emit_progress(f"[4/4] Critic verdict: {review.verdict.upper()}.")
        revision_count = state.get("revision_count", 0)
        warnings = list(state.get("warnings", []))

        if review.verdict == "revise":
            revision_count += 1
            max_revisions = state.get("max_revisions", self.settings.max_critic_revisions)
            if revision_count > max_revisions:
                warnings.append(
                    f"Stopped after reaching max Critic revision limit ({max_revisions}). "
                    f"Remaining Critic notes: {'; '.join(review.issues_found)}"
                )

        return {
            "critic_review": review,
            "revision_count": revision_count,
            "warnings": warnings,
            "agent_telemetry": [*state.get("agent_telemetry", []), telemetry],
        }

    def _route_after_critic(self, state: ScreenerState) -> Literal["summarizer", "__end__"]:
        """Bounded revision loop: revise if Critic requests fixes and budget remains."""
        review: CriticReview | None = state.get("critic_review")
        if review is None or review.verdict == "pass":
            return END

        revision_count = state.get("revision_count", 0)
        max_revisions = state.get("max_revisions", self.settings.max_critic_revisions)
        if revision_count <= max_revisions:
            logger.info(
                "Critic requested revision (%d/%d): %s",
                revision_count,
                max_revisions,
                review.required_fixes,
            )
            return "summarizer"

        logger.warning("Critic revision budget (%d) exhausted; pausing for human review.", max_revisions)
        return END

    def _build_screening_graph(self):
        graph = StateGraph(ScreenerState)
        graph.add_node("search", self._node_search)
        graph.add_node("eligibility", self._node_eligibility)
        graph.add_node("summarizer", self._node_summarizer)
        graph.add_node("critic", self._node_critic)

        graph.add_edge(START, "search")
        graph.add_edge("search", "eligibility")
        graph.add_edge("eligibility", "summarizer")
        graph.add_edge("summarizer", "critic")
        graph.add_conditional_edges(
            "critic",
            self._route_after_critic,
            {"summarizer": "summarizer", END: END},
        )
        return graph.compile()

    def _build_revision_graph(self):
        """Sub-graph used when the human requests changes (skips redundant retrieval/screening)."""
        graph = StateGraph(ScreenerState)
        graph.add_node("summarizer", self._node_summarizer)
        graph.add_node("critic", self._node_critic)

        graph.add_edge(START, "summarizer")
        graph.add_edge("summarizer", "critic")
        graph.add_conditional_edges(
            "critic",
            self._route_after_critic,
            {"summarizer": "summarizer", END: END},
        )
        return graph.compile()

    # ------------------------------------------------------------------
    # Public Orchestration API (for CLI, Streamlit UI, and Tests)
    # ------------------------------------------------------------------

    @staticmethod
    def build_email_preview(state: ScreenerState) -> dict[str, str]:
        """Build the exact recipient, subject, body, and content_hash shown to the human."""
        report: SynthesisReport = state["report"]
        recipient = state.get("recipient_email", "").strip()
        subject = report.email_subject
        body = render_email_body(report, question=state["question"])
        content_hash = compute_content_hash(recipient, subject, body) if recipient else ""
        return {
            "recipient": recipient,
            "subject": subject,
            "body": body,
            "content_hash": content_hash,
        }

    @traceable(name="clinical_screener_pipeline", run_type="chain")
    def run_screening(
        self,
        *,
        question: str,
        search_mode: Literal["both", "synthetic_only", "pubmed_only"] = "both",
        recipient_email: str | None = None,
    ) -> ScreenerState:
        """Validate input and execute Search -> Eligibility -> Summarizer <-> Critic."""
        validated = UserQuery(
            question=question,
            search_mode=search_mode,
            recipient_email=recipient_email or self.settings.default_recipient_email or None,
        )

        initial_state: ScreenerState = {
            "question": validated.question,
            "search_mode": validated.search_mode,
            "recipient_email": validated.recipient_email or "",
            "revision_count": 0,
            "max_revisions": self.settings.max_critic_revisions,
            "human_change_request": "",
            "approval": ApprovalRecord(status="pending"),
            "delivery": DeliveryRecord(status="not_sent"),
            "errors": [],
            "warnings": [],
            "agent_telemetry": [],
        }

        try:
            final_state: ScreenerState = self._screening_graph.invoke(initial_state)
        except AppError as exc:
            # Capture permanent/exhausted errors cleanly in state for observability
            logger.error("Pipeline error: %s", redact_secrets(str(exc)))
            initial_state["errors"] = [*initial_state["errors"], redact_secrets(str(exc))]
            raise

        preview = self.build_email_preview(final_state)
        final_state["approval"] = ApprovalRecord(
            status="pending",
            recipient=preview["recipient"],
            subject=preview["subject"],
            content_hash=preview["content_hash"],
            timestamp=utc_now_iso(),
        )
        return final_state

    @traceable(name="human_request_changes", run_type="chain")
    def apply_human_changes(
        self,
        state: ScreenerState,
        *,
        change_request: str = "",
        new_recipient: str | None = None,
    ) -> ScreenerState:
        """Apply human-requested edits or recipient change and reset approval to pending."""
        updated_state: ScreenerState = dict(state)  # type: ignore[assignment]
        if new_recipient is not None:
            updated_state["recipient_email"] = new_recipient.strip()

        if change_request.strip():
            updated_state["human_change_request"] = change_request.strip()
            updated_state["revision_count"] = 0
            updated_state["critic_review"] = None  # type: ignore[typeddict-item]
            updated_state = self._revision_graph.invoke(updated_state)

        preview = self.build_email_preview(updated_state)
        # CRITICAL: Any change to content or recipient requires fresh approval!
        updated_state["approval"] = ApprovalRecord(
            status="pending",
            recipient=preview["recipient"],
            subject=preview["subject"],
            content_hash=preview["content_hash"],
            human_feedback=change_request.strip(),
            timestamp=utc_now_iso(),
        )
        updated_state["delivery"] = DeliveryRecord(status="not_sent")
        return updated_state

    @traceable(name="human_approve_and_send", run_type="chain")
    def approve_and_send(
        self,
        state: ScreenerState,
        *,
        recipient: str | None = None,
        subject: str | None = None,
        body: str | None = None,
    ) -> ScreenerState:
        """Record human approval for the exact previewed version and send once via Gmail."""
        preview = self.build_email_preview(state)
        final_recipient = (recipient or preview["recipient"]).strip()
        final_subject = subject if subject is not None else preview["subject"]
        final_body = body if body is not None else preview["body"]

        # If caller altered recipient/subject/body relative to preview without re-approving,
        # the hash mismatch inside GmailSender will block sending.
        approved_hash = compute_content_hash(final_recipient, final_subject, final_body)
        approval = ApprovalRecord(
            status="approved",
            recipient=final_recipient,
            subject=final_subject,
            content_hash=approved_hash,
            human_feedback=state.get("human_change_request", ""),
            timestamp=utc_now_iso(),
        )

        delivery = self.gmail_sender.send_approved_email(
            approval=approval,
            recipient=final_recipient,
            subject=final_subject,
            body=final_body,
        )

        updated_state: ScreenerState = dict(state)  # type: ignore[assignment]
        updated_state["recipient_email"] = final_recipient
        updated_state["approval"] = approval
        updated_state["delivery"] = delivery
        return updated_state

    @traceable(name="human_reject_delivery", run_type="chain")
    def reject_delivery(self, state: ScreenerState, reason: str = "") -> ScreenerState:
        """Record human rejection; guarantee that nothing is sent."""
        preview = self.build_email_preview(state)
        updated_state: ScreenerState = dict(state)  # type: ignore[assignment]
        updated_state["approval"] = ApprovalRecord(
            status="rejected",
            recipient=preview["recipient"],
            subject=preview["subject"],
            content_hash=preview["content_hash"],
            human_feedback=reason.strip(),
            timestamp=utc_now_iso(),
        )
        updated_state["delivery"] = DeliveryRecord(
            status="not_sent",
            idempotency_key=preview["content_hash"],
            recipient=preview["recipient"],
            subject=preview["subject"],
            error_message="Not sent: rejected by human reviewer.",
            timestamp=utc_now_iso(),
        )
        return updated_state
