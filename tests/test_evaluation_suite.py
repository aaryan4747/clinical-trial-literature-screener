"""Automated Evaluation & Reliability Test Suite for the Clinical Trial Literature Screener.

Covers all scenarios required in the assignment rubric:
1. Input validation (bad question / invalid recipient email)
2. Secret redaction helper
3. Local FAISS RAG retrieval over all 8 synthetic records with intact metadata
4. Live PubMed client (mocked HTTP): normal XML parsing, 0 results, transient retry & recovery,
   persistent API failure exhaustion, and fail-fast authentication error (401/403)
5. Eligibility Agent guardrails (all 8 synthetic fixtures, hard year < 2015 check, hallucinated ID drop)
6. Critic revision loop: weak draft caught -> revised -> approved
7. Bounded revision stopping condition when Critic never passes
8. Partial failure graceful disclosure (PubMed fails persistently, synthetic still completes)
9. Human review & Gmail delivery safety:
   - Rejection sends nothing
   - Approval sends exact version once
   - Duplicate send blocked by idempotency ledger
   - Post-approval edit to content or recipient blocked until re-approved
   - Request changes resets approval status to pending
   - Uncertain Gmail network error records uncertain_do_not_resend and blocks blind resend
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import numpy as np
import pytest

from src.agents import (
    EligibilityAgent,
    SearchRetrievalAgent,
)
from src.config import (
    AuthenticationError,
    InvalidInputError,
    Settings,
    TransientAPIError,
    redact_secrets,
)
from src.delivery.gmail_sender import (
    DeliveryLedger,
    GmailSender,
    compute_content_hash,
    validate_email_address,
)
from src.orchestrator import ScreenerOrchestrator
from src.retrieval.pubmed_client import PubMedClient
from src.retrieval.rag_store import SyntheticRAGStore
from src.schemas import (
    ApprovalRecord,
    CriticReview,
    EligibilityBatchOutput,
    EvidenceRow,
    ScreeningDecision,
    SearchResult,
    SynthesisReport,
    UserQuery,
)

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "synthetic_clinical_abstracts.json"

SAMPLE_PUBMED_XML = """<?xml version="1.0" encoding="UTF-8"?>
<PubmedArticleSet>
  <PubmedArticle>
    <MedlineCitation>
      <PMID>39999901</PMID>
      <Article>
        <Journal>
          <JournalIssue>
            <PubDate><Year>2023</Year></PubDate>
          </JournalIssue>
        </Journal>
        <ArticleTitle>Metformin and major adverse cardiovascular events in adults with type 2 diabetes: a randomized trial.</ArticleTitle>
        <Abstract>
          <AbstractText Label="METHODS">We randomized 400 adults with type 2 diabetes to metformin (n=200) or placebo (n=200).</AbstractText>
          <AbstractText Label="RESULTS">MACE occurred in 18/200 metformin vs 25/200 placebo patients over 24 months (HR 0.72, 95% CI 0.40-1.30, p=0.28).</AbstractText>
        </Abstract>
        <PublicationTypeList>
          <PublicationType>Randomized Controlled Trial</PublicationType>
        </PublicationTypeList>
      </Article>
    </MedlineCitation>
  </PubmedArticle>
</PubmedArticleSet>
"""


def _deterministic_embed(texts: list[str]) -> np.ndarray:
    """Fast deterministic bag-of-hashes embedding for offline unit tests (no model download)."""
    dim = 64
    vectors = np.zeros((len(texts), dim), dtype=np.float32)
    for row_idx, text in enumerate(texts):
        for token in text.lower().split():
            bucket = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim
            vectors[row_idx, bucket] += 1.0
    return vectors


def _test_settings(tmp_path: Path) -> Settings:
    return Settings(
        GEMINI_API_KEY="test-key-not-real",
        LANGSMITH_TRACING=False,
        SYNTHETIC_DATA_PATH=DATA_PATH,
        MAX_API_RETRIES=3,
        RETRY_BACKOFF_BASE_SECONDS=0.1,
        MAX_CRITIC_REVISIONS=2,
        DELIVERY_LEDGER_PATH=tmp_path / "delivery_ledger.json",
        DEFAULT_RECIPIENT_EMAIL="reviewer@example.com",
    )


def _expected_synthetic_decisions() -> list[ScreeningDecision]:
    return [
        ScreeningDecision(
            record_id="SYN001",
            source_type="synthetic",
            title="Metformin and cardiovascular events in adults with type 2 diabetes",
            publication_year=2019,
            decision="include",
            rationale="Human RCT, 2019 (>=2015), N=240 (>50), matches P/I/O.",
            supporting_quote="enrolled 240 adults aged 40 to 75 years with type 2 diabetes",
        ),
        ScreeningDecision(
            record_id="SYN002",
            source_type="synthetic",
            title="Cardiovascular outcomes with metformin compared with placebo",
            publication_year=2022,
            decision="include",
            rationale="Human RCT, 2022 (>=2015), N=320 (>50), matches P/I/O.",
            supporting_quote="320 adults with type 2 diabetes were randomized equally",
        ),
        ScreeningDecision(
            record_id="SYN003",
            source_type="synthetic",
            title="Metformin and cardiovascular events in a randomized adult diabetes trial",
            publication_year=2021,
            decision="needs_review",
            missing_details=["Total reported sample size is missing (cannot verify N > 50)."],
            rationale="Human RCT from 2021, no definite exclusion, but sample size is unreported.",
            supporting_quote="does not state how many participants were randomized",
        ),
        ScreeningDecision(
            record_id="SYN004",
            source_type="synthetic",
            title="Earlier randomized metformin cardiovascular trial",
            publication_year=2014,
            decision="exclude",
            failed_rules=["Publication year before 2015 (2014)"],
            rationale="Published in 2014, failing the >=2015 publication year rule.",
            supporting_quote="This synthetic randomized trial enrolled 180 adults",
        ),
        ScreeningDecision(
            record_id="SYN005",
            source_type="synthetic",
            title="Metformin and cardiovascular injury in a mouse model",
            publication_year=2020,
            decision="exclude",
            failed_rules=["Animal study (non-human mouse model)"],
            rationale="Preclinical experiment in mice with no human participants.",
            supporting_quote="randomly allocated 80 mice ... involved no human participants",
        ),
        ScreeningDecision(
            record_id="SYN006",
            source_type="synthetic",
            title="A small randomized cardiovascular trial of metformin",
            publication_year=2023,
            decision="exclude",
            failed_rules=["Sample size <= 50 (exactly 50 participants)"],
            rationale="Enrolled exactly 50 adults; rule requires strictly > 50.",
            supporting_quote="enrolled exactly 50 adults with type 2 diabetes",
        ),
        ScreeningDecision(
            record_id="SYN007",
            source_type="synthetic",
            title="Metformin use and cardiovascular events in an observational cohort",
            publication_year=2024,
            decision="exclude",
            failed_rules=["Non-randomised study (observational cohort)"],
            rationale="Retrospective observational cohort; participants were not randomized.",
            supporting_quote="participants were not randomized",
        ),
        ScreeningDecision(
            record_id="SYN008",
            source_type="synthetic",
            title="Randomized metformin study of cardiovascular events",
            publication_year=2020,
            decision="include",
            rationale="Human RCT, 2020 (>=2015), N=160 (>50), matches P/I/O.",
            supporting_quote="enrolled 160 adults with type 2 diabetes, with 80 randomized to each arm",
        ),
    ]


def _sample_grounded_report() -> SynthesisReport:
    return SynthesisReport(
        email_subject="Clinical Literature Screening: Metformin & CV Outcomes",
        search_date="2026-12-10",
        recent_definition="Published between 2021 and 2026 (last 5 years, >=2015 rule).",
        synthetic_evidence_table=[
            EvidenceRow(
                record_id="SYN001",
                source_type="synthetic",
                title="Metformin and cardiovascular events in adults with type 2 diabetes",
                publication_year=2019,
                study_design="Randomized, placebo-controlled trial",
                sample_size="240 (120 metformin / 120 placebo)",
                intervention_vs_comparator="Metformin vs Placebo (+ usual care)",
                primary_outcome="Composite of CV death, MI, stroke at 18 months",
                key_finding="12/120 metformin vs 20/120 placebo events (no CI/p-value reported)",
                limitations="No CI or p-value; baseline CV risk and adherence not described.",
                citation_url=None,
            ),
            EvidenceRow(
                record_id="SYN002",
                source_type="synthetic",
                title="Cardiovascular outcomes with metformin compared with placebo",
                publication_year=2022,
                study_design="Randomized, placebo-controlled trial",
                sample_size="320 (160 metformin / 160 placebo)",
                intervention_vs_comparator="Metformin vs Placebo (+ usual care)",
                primary_outcome="Composite of CV death, MI, stroke over 18 months",
                key_finding="24/160 metformin vs 16/160 placebo events (no CI/p-value reported)",
                limitations="No CI or p-value; baseline CV risk not described.",
                citation_url=None,
            ),
            EvidenceRow(
                record_id="SYN008",
                source_type="synthetic",
                title="Randomized metformin study of cardiovascular events",
                publication_year=2020,
                study_design="Randomized, placebo-controlled trial",
                sample_size="160 (80 metformin / 80 placebo)",
                intervention_vs_comparator="Metformin vs Placebo",
                primary_outcome="MI or stroke at 12 months",
                key_finding="6/80 metformin vs 7/80 placebo events (no CI/p-value reported)",
                limitations="No CI or p-value reported; shorter 12-month follow-up.",
                citation_url=None,
            ),
        ],
        synthetic_plain_language_synthesis=(
            "Included synthetic trials (SYN001, SYN002, SYN008) show mixed findings: "
            "SYN001 reported 12/120 vs 20/120 events, SYN002 reported 24/160 vs 16/160, "
            "and SYN008 reported 6/80 vs 7/80 (metformin vs placebo). Confidence intervals "
            "and p-values are absent, endpoints and follow-up differ so results are not pooled, "
            "and these fictional trials do not prove cardiovascular benefit."
        ),
        pubmed_evidence_table=[],
        pubmed_plain_language_synthesis="No live PubMed studies were included in this synthetic-only run.",
        screening_decisions_summary=(
            "Excluded: SYN004 (2014 < 2015), SYN005 (mouse model), SYN006 (N=50 <= 50), "
            "SYN007 (observational cohort). Needs review: SYN003 (sample size missing)."
        ),
        limitations_and_missing_evidence=[
            "Confidence intervals and p-values are absent across SYN001, SYN002, and SYN008.",
            "SYN003 lacks reported sample size and event counts, so it was excluded from synthesis.",
        ],
    )


# ---------------------------------------------------------------------------
# 1. Input Validation & Secret Redaction
# ---------------------------------------------------------------------------


def test_input_validation_rejects_short_question() -> None:
    with pytest.raises(ValueError):
        UserQuery(question="hi")


def test_invalid_email_rejected() -> None:
    with pytest.raises(InvalidInputError):
        validate_email_address("not-an-email")


def test_secret_redaction_scrubs_api_keys_and_tokens() -> None:
    leaked = (
        "Error with AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz123456 and "
        "AQ.Ab8RN6SecretKeyValue1234567890abcdef and "
        "lsv2_pt_secret1234567890 and Bearer ya29.a0AfH6SMBx1234567890abcdef"
    )
    cleaned = redact_secrets(leaked)
    assert "AIzaSy" not in cleaned
    assert "AQ.Ab8RN6" not in cleaned
    assert "lsv2_" not in cleaned
    assert "ya29." not in cleaned
    assert "[REDACTED]" in cleaned


# ---------------------------------------------------------------------------
# 2. Local Synthetic RAG Store
# ---------------------------------------------------------------------------


def test_rag_store_retrieves_all_eight_synthetic_records_with_metadata(tmp_path: Path) -> None:
    store = SyntheticRAGStore(
        data_path=DATA_PATH,
        embed_fn=_deterministic_embed,
        settings=_test_settings(tmp_path),
    )
    results = store.search("metformin cardiovascular outcomes adults type 2 diabetes", top_k=8)
    assert len(results) == 8
    ids = {r.record_id for r in results}
    assert ids == {f"SYN00{i}" for i in range(1, 9)}
    assert all(r.source_type == "synthetic" for r in results)
    assert all(r.pmid is None and r.url is None for r in results)
    assert all(r.retrieval_score is not None for r in results)


# ---------------------------------------------------------------------------
# 3. PubMed Live Client (Mocked HTTP Scenarios)
# ---------------------------------------------------------------------------


def test_pubmed_client_parses_esearch_and_efetch_xml(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "esearch.fcgi" in str(request.url):
            return httpx.Response(200, json={"esearchresult": {"idlist": ["39999901"]}})
        if "efetch.fcgi" in str(request.url):
            return httpx.Response(200, text=SAMPLE_PUBMED_XML)
        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = PubMedClient(settings=_test_settings(tmp_path), http_client=http_client)

    records, search_date, recent_def = client.search("metformin AND cardiovascular")
    assert len(records) == 1
    assert records[0].record_id == "PMID:39999901"
    assert records[0].source_type == "pubmed"
    assert records[0].publication_year == 2023
    assert records[0].url == "https://pubmed.ncbi.nlm.nih.gov/39999901/"
    assert "METHODS:" in records[0].abstract
    assert search_date
    assert "2015" in recent_def or "Published between" in recent_def


def test_pubmed_client_returns_empty_list_on_zero_hits(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"esearchresult": {"idlist": []}})

    client = PubMedClient(
        settings=_test_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    records, _, _ = client.search("nonexistent_drug_xyz_12345")
    assert records == []


def test_pubmed_client_retries_transient_503_then_succeeds(tmp_path: Path) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(503, text="Service Unavailable")
        if "esearch.fcgi" in str(request.url):
            return httpx.Response(200, json={"esearchresult": {"idlist": ["39999901"]}})
        return httpx.Response(200, text=SAMPLE_PUBMED_XML)

    client = PubMedClient(
        settings=_test_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    records, _, _ = client.search("metformin")
    assert len(records) == 1
    assert calls["count"] == 3  # 1 failed esearch + 1 succeeded esearch + 1 efetch


def test_pubmed_client_stops_after_max_retries_on_persistent_failure(tmp_path: Path) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503, text="Persistent Outage")

    client = PubMedClient(
        settings=_test_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(TransientAPIError):
        client.search("metformin")
    assert calls["count"] == 3


def test_pubmed_client_does_not_retry_authentication_failure(tmp_path: Path) -> None:
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(401, text="Invalid API Key")

    client = PubMedClient(
        settings=_test_settings(tmp_path),
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(AuthenticationError):
        client.search("metformin")
    assert calls["count"] == 1  # Fail-fast: zero retries on bad credentials


# ---------------------------------------------------------------------------
# 4. Eligibility Agent Deterministic Guardrails
# ---------------------------------------------------------------------------


def test_eligibility_guardrail_overrides_pre_2015_and_drops_hallucinations(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    store = SyntheticRAGStore(data_path=DATA_PATH, embed_fn=_deterministic_embed, settings=settings)
    records = store.search("metformin cardiovascular", top_k=8)

    # Simulate an LLM mistake: marks SYN004 (2014) as include and invents FAKE999
    bad_decisions = _expected_synthetic_decisions()
    for i, d in enumerate(bad_decisions):
        if d.record_id == "SYN004":
            bad_decisions[i] = d.model_copy(update={"decision": "include", "failed_rules": []})
    bad_decisions.append(
        ScreeningDecision(
            record_id="FAKE999",
            source_type="synthetic",
            title="Invented study",
            publication_year=2025,
            decision="include",
            rationale="Hallucinated",
            supporting_quote="Invented quote",
        )
    )

    mock_llm = MagicMock()
    mock_llm.generate_structured.return_value = (
        EligibilityBatchOutput(decisions=bad_decisions),
        {"attempts": 1},
    )

    agent = EligibilityAgent(llm_client=mock_llm, settings=settings)
    decisions, _ = agent.run("Which studies qualify?", SearchResult(synthetic_records=records))

    by_id = {d.record_id: d for d in decisions}
    assert "FAKE999" not in by_id
    assert by_id["SYN004"].decision == "exclude"
    assert any("2015" in rule for rule in by_id["SYN004"].failed_rules)
    assert {k for k, v in by_id.items() if v.decision == "include"} == {"SYN001", "SYN002", "SYN008"}
    assert {k for k, v in by_id.items() if v.decision == "needs_review"} == {"SYN003"}


# ---------------------------------------------------------------------------
# 5 & 6. LangGraph Orchestrator: Critic Revision Loop & Stopping Condition
# ---------------------------------------------------------------------------


def test_orchestrator_critic_catches_weak_draft_and_revises_once(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    store = SyntheticRAGStore(data_path=DATA_PATH, embed_fn=_deterministic_embed, settings=settings)

    mock_llm = MagicMock()
    grounded = _sample_grounded_report()
    weak_draft = grounded.model_copy(
        update={
            "synthetic_plain_language_synthesis": (
                "Metformin is proven to prevent cardiovascular events (p < 0.01)."
            )
        }
    )

    # Call sequence: Eligibility -> Summarizer(weak) -> Critic(revise) -> Summarizer(fixed) -> Critic(pass)
    mock_llm.generate_structured.side_effect = [
        (EligibilityBatchOutput(decisions=_expected_synthetic_decisions()), {"attempts": 1}),
        (weak_draft, {"attempts": 1}),
        (
            CriticReview(
                verdict="revise",
                issues_found=["Invented p < 0.01", "Overclaimed proven benefit despite mixed results"],
                required_fixes=["Remove invented p-value", "State that findings are mixed"],
                checks_summary="Draft failed grounding check.",
            ),
            {"attempts": 1},
        ),
        (grounded, {"attempts": 1}),
        (
            CriticReview(
                verdict="pass",
                issues_found=[],
                required_fixes=[],
                checks_summary="All claims verified against abstracts.",
            ),
            {"attempts": 1},
        ),
    ]

    orchestrator = ScreenerOrchestrator(
        settings=settings,
        llm_client=mock_llm,
        rag_store=store,
    )
    state = orchestrator.run_screening(
        question="What do the eligible synthetic trials report about metformin and cardiovascular outcomes?",
        search_mode="synthetic_only",
        recipient_email="reviewer@example.com",
    )

    assert state["revision_count"] == 1
    assert state["critic_review"].verdict == "pass"
    assert "mixed findings" in state["report"].synthetic_plain_language_synthesis.lower()
    assert state["approval"].status == "pending"
    assert state["delivery"].status == "not_sent"


def test_orchestrator_stops_at_max_critic_revisions(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    store = SyntheticRAGStore(data_path=DATA_PATH, embed_fn=_deterministic_embed, settings=settings)

    always_revise = CriticReview(
        verdict="revise",
        issues_found=["Persistent style issue"],
        required_fixes=["Tighten wording"],
        checks_summary="Requested revision.",
    )
    grounded = _sample_grounded_report()

    # Eligibility + (Summarizer + Critic) * (1 initial + 2 revisions) = 1 + 6 = 7 calls
    mock_llm = MagicMock()
    mock_llm.generate_structured.side_effect = [
        (EligibilityBatchOutput(decisions=_expected_synthetic_decisions()), {"attempts": 1}),
        (grounded, {"attempts": 1}),
        (always_revise, {"attempts": 1}),
        (grounded, {"attempts": 1}),
        (always_revise, {"attempts": 1}),
        (grounded, {"attempts": 1}),
        (always_revise, {"attempts": 1}),
    ]

    orchestrator = ScreenerOrchestrator(
        settings=settings,
        llm_client=mock_llm,
        rag_store=store,
    )
    state = orchestrator.run_screening(
        question="What do the eligible synthetic trials report about metformin and cardiovascular outcomes?",
        search_mode="synthetic_only",
        recipient_email="reviewer@example.com",
    )

    # Stopped cleanly once revision_count exceeded max_revisions (2)
    assert state["revision_count"] == 3
    assert any("max Critic revision limit" in w for w in state["warnings"])


# ---------------------------------------------------------------------------
# 7. Partial Failure Graceful Degradation (PubMed down, Synthetic succeeds)
# ---------------------------------------------------------------------------


def test_partial_pubmed_failure_disclosed_without_crashing(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    store = SyntheticRAGStore(data_path=DATA_PATH, embed_fn=_deterministic_embed, settings=settings)

    def failing_pubmed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="NCBI Down")

    pubmed = PubMedClient(
        settings=settings,
        http_client=httpx.Client(transport=httpx.MockTransport(failing_pubmed)),
    )
    search_agent = SearchRetrievalAgent(
        rag_store=store, pubmed_client=pubmed, llm_client=None, settings=settings
    )
    result, _ = search_agent.run(
        UserQuery(
            question="Metformin and cardiovascular outcomes in adults with type 2 diabetes",
            search_mode="both",
        )
    )

    assert len(result.synthetic_records) == 8
    assert result.pubmed_records == []
    assert any("Live PubMed retrieval failed" in err for err in result.errors)


# ---------------------------------------------------------------------------
# 8. Human Review Gate & Gmail Delivery Safety
# ---------------------------------------------------------------------------


def _build_mock_gmail_service(message_id: str = "msg_12345", side_effect: Exception | None = None) -> MagicMock:
    service = MagicMock()
    send_exec = service.users.return_value.messages.return_value.send.return_value.execute
    if side_effect is not None:
        send_exec.side_effect = side_effect
    else:
        send_exec.return_value = {"id": message_id}
    return service


def test_gmail_rejection_sends_nothing(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    mock_service = _build_mock_gmail_service()
    sender = GmailSender(settings=settings, gmail_service=mock_service)

    rejected = ApprovalRecord(
        status="rejected",
        recipient="reviewer@example.com",
        subject="Subject",
        content_hash=compute_content_hash("reviewer@example.com", "Subject", "Body"),
    )
    delivery = sender.send_approved_email(
        approval=rejected,
        recipient="reviewer@example.com",
        subject="Subject",
        body="Body",
    )
    assert delivery.status == "not_sent"
    mock_service.users.return_value.messages.return_value.send.assert_not_called()


def test_gmail_approval_sends_once_and_blocks_duplicate(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    mock_service = _build_mock_gmail_service("gmail_abc_001")
    sender = GmailSender(
        settings=settings,
        gmail_service=mock_service,
        ledger=DeliveryLedger(tmp_path / "ledger.json"),
    )

    content_hash = compute_content_hash("reviewer@example.com", "Subject", "Exact Body")
    approved = ApprovalRecord(
        status="approved",
        recipient="reviewer@example.com",
        subject="Subject",
        content_hash=content_hash,
    )

    first = sender.send_approved_email(
        approval=approved,
        recipient="reviewer@example.com",
        subject="Subject",
        body="Exact Body",
    )
    assert first.status == "sent"
    assert first.gmail_message_id == "gmail_abc_001"

    second = sender.send_approved_email(
        approval=approved,
        recipient="reviewer@example.com",
        subject="Subject",
        body="Exact Body",
    )
    assert second.status == "duplicate_blocked"
    assert mock_service.users.return_value.messages.return_value.send.call_count == 1


def test_gmail_blocks_send_if_content_or_recipient_changed_after_approval(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    mock_service = _build_mock_gmail_service()
    sender = GmailSender(settings=settings, gmail_service=mock_service)

    approved = ApprovalRecord(
        status="approved",
        recipient="reviewer@example.com",
        subject="Subject",
        content_hash=compute_content_hash("reviewer@example.com", "Subject", "Original Body"),
    )

    res_body = sender.send_approved_email(
        approval=approved,
        recipient="reviewer@example.com",
        subject="Subject",
        body="Tampered Body",
    )
    assert res_body.status == "not_sent"

    res_rcpt = sender.send_approved_email(
        approval=approved,
        recipient="other@example.com",
        subject="Subject",
        body="Original Body",
    )
    assert res_rcpt.status == "not_sent"
    mock_service.users.return_value.messages.return_value.send.assert_not_called()


def test_gmail_uncertain_timeout_never_triggers_blind_resend(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    mock_service = _build_mock_gmail_service(side_effect=TimeoutError("Socket read timed out"))
    sender = GmailSender(
        settings=settings,
        gmail_service=mock_service,
        ledger=DeliveryLedger(tmp_path / "ledger.json"),
    )

    approved = ApprovalRecord(
        status="approved",
        recipient="reviewer@example.com",
        subject="Subject",
        content_hash=compute_content_hash("reviewer@example.com", "Subject", "Body"),
    )

    first = sender.send_approved_email(
        approval=approved,
        recipient="reviewer@example.com",
        subject="Subject",
        body="Body",
    )
    assert first.status == "uncertain_do_not_resend"
    assert mock_service.users.return_value.messages.return_value.send.call_count == 1

    second = sender.send_approved_email(
        approval=approved,
        recipient="reviewer@example.com",
        subject="Subject",
        body="Body",
    )
    assert second.status == "uncertain_do_not_resend"
    assert mock_service.users.return_value.messages.return_value.send.call_count == 1


def test_human_change_request_resets_approval_to_pending(tmp_path: Path) -> None:
    settings = _test_settings(tmp_path)
    store = SyntheticRAGStore(data_path=DATA_PATH, embed_fn=_deterministic_embed, settings=settings)
    mock_llm = MagicMock()
    orchestrator = ScreenerOrchestrator(
        settings=settings, llm_client=mock_llm, rag_store=store
    )

    state: dict[str, Any] = {
        "question": "Test question",
        "search_mode": "synthetic_only",
        "recipient_email": "first@example.com",
        "report": _sample_grounded_report(),
        "approval": ApprovalRecord(status="approved", recipient="first@example.com"),
    }
    updated = orchestrator.apply_human_changes(state, new_recipient="second@example.com")  # type: ignore[arg-type]
    assert updated["approval"].status == "pending"
    assert updated["recipient_email"] == "second@example.com"
    assert updated["delivery"].status == "not_sent"
