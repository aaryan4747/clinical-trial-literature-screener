"""Streamlit Web UI for the Clinical Trial Literature Screener with Human-in-the-Loop Gmail Review."""

from __future__ import annotations

import streamlit as st

from src.config import AppError, get_settings, redact_secrets
from src.orchestrator import ScreenerOrchestrator

st.set_page_config(
    page_title="Clinical Trial Literature Screener",
    page_icon="🩺",
    layout="wide",
)

SAMPLE_QUESTIONS = {
    "Custom question": ("", "both"),
    "Sample 1: Eligible synthetic trials (metformin & CV outcomes)": (
        "What do the eligible synthetic trials report about metformin and cardiovascular outcomes?",
        "synthetic_only",
    ),
    "Sample 2: Which synthetic studies qualify under screening rules?": (
        "Which synthetic studies qualify under the screening rules?",
        "synthetic_only",
    ),
    "Sample 3: Recent PubMed trials (metformin & CV in T2D)": (
        "Which recent PubMed trials investigate metformin and cardiovascular outcomes in adults with type 2 diabetes?",
        "pubmed_only",
    ),
}


def _get_orchestrator() -> ScreenerOrchestrator:
    """Lazily initialize and cache the orchestrator in session state."""
    if "orchestrator" not in st.session_state:
        st.session_state["orchestrator"] = ScreenerOrchestrator(settings=get_settings())
    return st.session_state["orchestrator"]


def main() -> None:
    """Render the Streamlit screening, audit, and human approval workflow."""
    settings = get_settings()
    st.title("🩺 GenAI Multi-Agent Clinical Trial Literature Screener")
    st.caption(
        "LangGraph (Search → Eligibility → Summarizer ↔ Critic) • Local FAISS RAG + Live PubMed • "
        "Human Approval Gate → Gmail API (gmail.send)"
    )

    with st.sidebar:
        st.header("Configuration")
        st.write(f"**Model:** `{settings.gemini_model}`")
        tracing_status = (
            "Enabled"
            if settings.langsmith_tracing and settings.langsmith_api_key
            else "Off"
        )
        st.write(f"**LangSmith Tracing:** `{tracing_status}`")
        st.write(f"**Max Critic Revisions:** `{settings.max_critic_revisions}`")
        st.divider()

        sample_label = st.selectbox("Quick-load Sample Question", list(SAMPLE_QUESTIONS.keys()))
        sample_q, sample_mode = SAMPLE_QUESTIONS[sample_label]

        search_mode = st.radio(
            "Retrieval Sources",
            options=["both", "synthetic_only", "pubmed_only"],
            index=["both", "synthetic_only", "pubmed_only"].index(sample_mode),
        )
        recipient_default = st.text_input(
            "Recipient Email (Gmail)",
            value=settings.default_recipient_email,
            placeholder="you@gmail.com",
        )
        st.info(
            "Synthetic records (SYN001–SYN008) are fictional test fixtures, not medical evidence."
        )

    question = st.text_area(
        "Research Question",
        value=sample_q,
        placeholder="e.g., What do the eligible synthetic trials report about metformin and cardiovascular outcomes?",
        height=90,
    )

    if st.button("Run Multi-Agent Screening", type="primary"):
        if not question.strip():
            st.error("Please enter a research question.")
        else:
            with st.spinner("Running Search → Eligibility → Summarizer ↔ Critic..."):
                try:
                    orchestrator = _get_orchestrator()
                    state = orchestrator.run_screening(
                        question=question.strip(),
                        search_mode=search_mode,
                        recipient_email=recipient_default.strip() or None,
                    )
                    st.session_state["screener_state"] = state
                except (AppError, ValueError) as exc:
                    st.error(f"Pipeline error: {redact_secrets(str(exc))}")

    state = st.session_state.get("screener_state")
    if not state:
        return

    report = state["report"]
    search_result = state["search_result"]

    if state.get("warnings"):
        for warn in state["warnings"]:
            st.warning(warn)
    if state.get("errors"):
        for err in state["errors"]:
            st.error(err)

    tab_syn, tab_pm, tab_screen, tab_critic = st.tabs(
        [
            f"Synthetic Findings ({len(report.synthetic_evidence_table)} included)",
            f"Live PubMed Findings ({len(report.pubmed_evidence_table)} included)",
            f"Screening Decisions ({len(state.get('screening_decisions', []))})",
            "Critic Audit & Telemetry",
        ]
    )

    with tab_syn:
        st.warning(
            "Fictional test fixtures (SYN001–SYN008) — kept strictly separate from real clinical evidence."
        )
        st.subheader("Plain-Language Synthesis (Synthetic Included Trials Only)")
        st.write(report.synthetic_plain_language_synthesis)
        if report.synthetic_evidence_table:
            st.dataframe(
                [r.model_dump() for r in report.synthetic_evidence_table],
                use_container_width=True,
            )
        else:
            st.info("No synthetic studies included in this run.")

    with tab_pm:
        st.write(
            f"**Search Date:** `{report.search_date}` | **'Recent' Definition:** {report.recent_definition}"
        )
        if search_result.query_used_for_pubmed:
            st.code(search_result.query_used_for_pubmed, language="text")
        st.subheader("Plain-Language Synthesis (Live PubMed Included Trials Only)")
        st.write(report.pubmed_plain_language_synthesis)
        if report.pubmed_evidence_table:
            st.dataframe(
                [r.model_dump() for r in report.pubmed_evidence_table],
                use_container_width=True,
            )
        else:
            st.info("No live PubMed studies qualified under the screening rules.")

    with tab_screen:
        decisions = state.get("screening_decisions", [])
        if decisions:
            rows = [
                {
                    "record_id": d.record_id,
                    "source_type": d.source_type,
                    "year": d.publication_year,
                    "decision": d.decision.upper(),
                    "failed_rules": "; ".join(d.failed_rules),
                    "missing_details": "; ".join(d.missing_details),
                    "rationale": d.rationale,
                    "supporting_quote": d.supporting_quote,
                    "url": d.url or "",
                }
                for d in decisions
            ]
            st.dataframe(rows, use_container_width=True)
        st.subheader("Excluded & Needs-Review Summary")
        st.write(report.screening_decisions_summary)

    with tab_critic:
        critic = state.get("critic_review")
        if critic:
            col1, col2 = st.columns(2)
            col1.metric("Critic Verdict", critic.verdict.upper())
            col2.metric(
                "Revisions Used",
                f"{state.get('revision_count', 0)} / {state.get('max_revisions', 2)}",
            )
            st.write(f"**Checks Summary:** {critic.checks_summary}")
            if critic.issues_found:
                st.write("**Issues Noted:**")
                for issue in critic.issues_found:
                    st.write(f"- {issue}")
        st.subheader("Agent Telemetry")
        st.json(state.get("agent_telemetry", []))

    # ------------------------------------------------------------------
    # Human Review Gate & Gmail Delivery
    # ------------------------------------------------------------------
    st.divider()
    st.header("✉️ Human Review & Gmail Delivery Gate")

    try:
        orchestrator = _get_orchestrator()
        preview = orchestrator.build_email_preview(state)
    except (AppError, ValueError) as exc:
        st.error(f"Orchestrator unavailable: {redact_secrets(str(exc))}")
        return

    st.write(f"**Recipient:** `{preview['recipient'] or '(not set)'}`")
    st.write(f"**Subject:** `{preview['subject']}`")
    st.write(
        f"**Exact Content Hash:** `{preview['content_hash'][:24]}...`"
        if preview["content_hash"]
        else "**Exact Content Hash:** *(set a recipient first)*"
    )
    st.text_area(
        "Exact Email Body to Be Sent Upon Approval",
        value=preview["body"],
        height=320,
        disabled=True,
    )

    with st.expander("Request Content Changes or Update Recipient (Requires Fresh Approval)"):
        new_recipient = st.text_input("Updated Recipient Email", value=preview["recipient"])
        change_request = st.text_area(
            "Requested Changes for Summarizer",
            placeholder="e.g., Make the plain-language summary shorter and highlight that CIs are missing.",
        )
        if st.button("Apply Changes & Reset Approval"):
            with st.spinner("Updating draft & resetting approval..."):
                try:
                    state = orchestrator.apply_human_changes(
                        state,
                        change_request=change_request,
                        new_recipient=new_recipient,
                    )
                    st.session_state["screener_state"] = state
                    st.rerun()
                except (AppError, ValueError) as exc:
                    st.error(f"Revision failed: {redact_secrets(str(exc))}")

    col_approve, col_reject = st.columns(2)
    with col_approve:
        if st.button(
            "✅ Approve & Send Exact Version via Gmail",
            type="primary",
            use_container_width=True,
        ):
            if not preview["recipient"]:
                st.error(
                    "Set a recipient email first (above) so the final version can be reviewed and approved."
                )
            else:
                try:
                    state = orchestrator.approve_and_send(state)
                    st.session_state["screener_state"] = state
                    st.rerun()
                except (AppError, ValueError) as exc:
                    st.error(f"Delivery error: {redact_secrets(str(exc))}")

    with col_reject:
        if st.button("🚫 Reject (Do Not Send)", use_container_width=True):
            state = orchestrator.reject_delivery(state, reason="Rejected in Streamlit UI")
            st.session_state["screener_state"] = state
            st.rerun()

    approval = state.get("approval")
    delivery = state.get("delivery")
    if approval and delivery:
        st.subheader("Approval & Delivery Audit Record")
        c1, c2, c3 = st.columns(3)
        c1.metric("Approval Status", approval.status.upper())
        c2.metric("Delivery Status", delivery.status.upper())
        c3.metric("Gmail Message ID", delivery.gmail_message_id or "None")
        if delivery.error_message:
            st.info(delivery.error_message)


if __name__ == "__main__":
    main()
