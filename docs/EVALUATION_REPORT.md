# Evaluation, Reliability & Observability Report

## 1. Evaluation Table (Required Assignment Scenarios)

| # | Scenario | Expected Behaviour | Actual Result | Lesson Learned |
|---|---|---|---|---|
| 1 | **Normal run — Synthetic Q1 & Q2** | Retrieve `SYN001`–`SYN008` via FAISS; include `SYN001`, `SYN002`, `SYN008`; exclude `SYN004`–`SYN007`; mark `SYN003` `needs_review`; report mixed findings with no invented CIs/p-values | **Passed (live CLI & Streamlit):** Exact 3 Include / 4 Exclude / 1 Needs Review decisions; Critic verdict `PASS` (`0/2` revisions); Sample 2 completed in `28s` | Keeping synthetic & PubMed in separate schema fields prevents fixture contamination |
| 2 | **Live PubMed search (Q3)** | Query NCBI E-utilities with explicit `search_date` and "recent" window; return real titles, PMIDs, URLs, decisions, and findings | **Passed (live CLI, `49s`):** Retrieved 8 real PubMed articles (`2021–2026`); included `PMID:36129997` (`N=5,047`, clickable URL) and excluded 7 off-scope/non-RCT studies; Critic `PASS` | Two-step `esearch` + `efetch` XML parsing gives structured abstracts & reliable years |
| 3 | **Ambiguous / weak draft** | Critic detects invented statistics (`p < 0.01`) or overclaimed proven benefit and sends back for bounded revision | **Passed (`pytest`):** Critic returned `verdict="revise"`, Summarizer revised draft with mixed findings & missing-CI caveat, Critic then returned `pass` (`revision_count=1`) | Independent Critic prompt catches hallucinated stats and overclaims better than self-editing |
| 4 | **Critic revision cap reached** | Stop cleanly at `MAX_CRITIC_REVISIONS=2` and disclose remaining Critic notes rather than looping infinitely | **Passed (`pytest`):** Stopped cleanly after 2 revisions and appended warning to `state["warnings"]` | Conditional graph routing requires an explicit revision budget |
| 5 | **No results (empty PubMed)** | Return `[]` cleanly, disclose 0 results, never fabricate citations | **Passed (`pytest`):** `PubMedClient.search` returned `[]` cleanly without raising or inventing papers | Empty-result paths must be explicit first-class states |
| 6 | **Transient API failure (HTTP 503)** | Retry with bounded exponential backoff (and model failover for Gemini) and recover cleanly | **Passed (`pytest` + live):** Mocked PubMed 503 retried and succeeded; live Gemini 503 failed over from `gemini-3.5-flash-lite` / `gemini-3.1-flash-lite` in `1.5s` | Disabling hidden SDK retries (`HttpRetryOptions(attempts=1)`) surfaces 503/429 immediately so our failover works cleanly |
| 7 | **Persistent API failure (HTTP 503)** | Exhaust `MAX_API_RETRIES=3`, raise `TransientAPIError`, and disclose missing live evidence without crashing synthetic results | **Passed (`pytest`):** Stopped after 3 attempts; `SearchRetrievalAgent` logged error in `SearchResult.errors` while returning all 8 synthetic records | Partial failure disclosure preserves usable output while remaining transparent |
| 8 | **Bad credentials (HTTP 401)** | Fail fast with `AuthenticationError` (zero retries) | **Passed (`pytest`):** Raised `AuthenticationError` on attempt 1 (`calls == 1`) | Permanent auth/input errors must never burn retry budget |
| 9 | **Invalid input / bad email** | Reject blank/too-short questions and malformed recipient emails before calling LLMs or Gmail | **Passed (`pytest`):** `UserQuery(question="hi")` and `validate_email_address("not-an-email")` both raised validation errors | Early Pydantic validation protects downstream quotas |
| 10 | **Secret redaction in logs/traces** | Scrub Gemini (`AIza*`, `AQ.*`), LangSmith (`lsv2_*`), and OAuth (`ya29.*`, `Bearer *`) tokens | **Passed (`pytest`):** `redact_secrets()` replaced all secret patterns with `[REDACTED]` | Redaction helper must cover both `AIza` and `AQ.` Gemini key formats |
| 11 | **Human rejection** | Record `approval.status="rejected"` and `delivery.status="not_sent"`; call Gmail send 0 times | **Passed (`pytest` + live CLI):** `delivery.status == "not_sent"`, 0 Gmail API calls | Delivery gate must require explicit `"approved"` state |
| 12 | **Human approval & real Gmail delivery** | Send approved exact version once via `gmail.send` OAuth; block duplicate re-sends | **Passed (`pytest` + live Streamlit):** Approved email delivered to test Gmail inbox (`aaryankarthik4710@gmail.com`) via OAuth; `pytest` confirmed repeat send returns `duplicate_blocked` | Persistent SHA-256 `DeliveryLedger` guarantees at-most-once delivery per approved version |
| 13 | **Post-approval content/recipient edit** | Block sending if body or recipient changes after approval; require fresh approval | **Passed (`pytest`):** Tampered body & changed recipient both returned `not_sent` (0 Gmail calls); `apply_human_changes()` reset approval to `pending` | Hashing `recipient + subject + body` enforces exact-version approval |
| 14 | **Uncertain Gmail network timeout** | Record `uncertain_do_not_resend` and block blind resends if timeout occurs mid-send | **Passed (`pytest`):** `TimeoutError` wrote `uncertain_do_not_resend`; retry attempt blocked without calling Gmail API | Never auto-retry non-idempotent email sends after an ambiguous network drop |

---

## 2. Automated Test Suite Summary

Command run in `/Users/aaryankarthik/Desktop/clinical-trial-screener-v2`:
```bash
.venv/bin/pytest -v
```
**Result:** **`18 passed in 1.06s`**

1. `test_input_validation_rejects_short_question`
2. `test_invalid_email_rejected`
3. `test_secret_redaction_scrubs_api_keys_and_tokens`
4. `test_rag_store_retrieves_all_eight_synthetic_records_with_metadata`
5. `test_pubmed_client_parses_esearch_and_efetch_xml`
6. `test_pubmed_client_returns_empty_list_on_zero_hits`
7. `test_pubmed_client_retries_transient_503_then_succeeds`
8. `test_pubmed_client_stops_after_max_retries_on_persistent_failure`
9. `test_pubmed_client_does_not_retry_authentication_failure`
10. `test_eligibility_guardrail_overrides_pre_2015_and_drops_hallucinations`
11. `test_orchestrator_critic_catches_weak_draft_and_revises_once`
12. `test_orchestrator_stops_at_max_critic_revisions`
13. `test_partial_pubmed_failure_disclosed_without_crashing`
14. `test_gmail_rejection_sends_nothing`
15. `test_gmail_approval_sends_once_and_blocks_duplicate`
16. `test_gmail_blocks_send_if_content_or_recipient_changed_after_approval`
17. `test_gmail_uncertain_timeout_never_triggers_blind_resend`
18. `test_human_change_request_resets_approval_to_pending`

---

## 3. Observability & Evidence Screenshots to Capture

Save these 4 screenshots inside `docs/screenshots/` before recording or zipping:

1. `01_langsmith_normal_run.png` — LangSmith trace (`clinical-trial-screener` project) showing `clinical_screener_pipeline` child spans (`search_retrieval_agent`, `rag_search_synthetic` / `pubmed_live_search`, `eligibility_agent`, `summarizer_agent`, `critic_agent`), durations, and token counts (verify zero secrets in metadata).
2. `02_langsmith_retry_or_failure_run.png` — LangSmith trace of a run with a transient `503` retry/failover or human rejection (`human_reject_delivery`) showing error/retry handling and status.
3. `03_human_review_and_approval.png` — Streamlit/CLI Human Review Gate showing recipient, subject, SHA-256 content hash, exact body, and `APPROVED` / `SENT` (plus Gmail Message ID).
4. `04_gmail_delivered_email.png` — Screenshot of the delivered screening report inside your Gmail inbox.
