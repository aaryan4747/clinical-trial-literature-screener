# GenAI Multi-Agent Clinical Trial Literature Screener

A multi-agent clinical literature screening, synthesis, and human-approved Gmail delivery system built with **LangGraph**, **Google Gemini (`google-genai`)**, **local FAISS + `sentence-transformers` RAG**, **live PubMed E-utilities**, **LangSmith**, and the **Gmail API (`gmail.send`)**.

> **Important Disclaimer:** The synthetic dataset (`data/synthetic_clinical_abstracts.json`, records `SYN001`–`SYN008`) consists of **fictional test fixtures**, not real clinical evidence. This prototype is an engineering demonstration and **does not provide medical advice**.

### Submission & Interviewer Documentation
- **Cited Answers (Sample Questions 1–3):** [docs/SAMPLE_ANSWERS.md](docs/SAMPLE_ANSWERS.md)
- **Evaluation Table, Test Results & Trace Capture Guide:** [docs/EVALUATION_REPORT.md](docs/EVALUATION_REPORT.md)
- **Exported LangSmith Traces (Normal, Retry/Failover, Approved & Rejected Runs):** [docs/LANGSMITH_TRACES_EXPORT.md](docs/LANGSMITH_TRACES_EXPORT.md)
- **5–10 Minute Walkthrough Script & Q&A:** [docs/WALKTHROUGH_SCRIPT.md](docs/WALKTHROUGH_SCRIPT.md)
- **6-Slide Walkthrough Presentation (`.pptx`):** [docs/Clinical_Trial_Literature_Screener_Walkthrough.pptx](docs/Clinical_Trial_Literature_Screener_Walkthrough.pptx)
- **Pre-Submission & Secret-Free ZIP Checklist:** [docs/SUBMISSION_CHECKLIST.md](docs/SUBMISSION_CHECKLIST.md)

---

## 1. Architecture & Multi-Agent Workflow

```mermaid
flowchart TD
    Q["User Research Question (UserQuery)"] --> S["1. Search / Retrieval Agent"]
    S -->|"Local FAISS RAG"| SYN["Synthetic Records (SYN001-SYN008)"]
    S -->|"Live NCBI E-utilities"| PM["Live PubMed Records (PMIDs + URLs)"]
    SYN --> E["2. Eligibility Agent (Screening Rules + Hard Guardrails)"]
    PM --> E
    E -->|"Included studies only + Excluded/Needs-Review reasons"| SUM["3. Summarizer Agent (Separate Synthetic vs PubMed Tables)"]
    SUM --> CRIT["4. Critic Agent (Grounding & Separation Audit)"]
    CRIT -->|"verdict = revise (revision_count <= max_revisions)"| SUM
    CRIT -->|"verdict = pass OR max_revisions reached"| HR["Human Review Gate (CLI / Streamlit)"]
    HR -->|"Request Changes / Change Recipient"| SUM
    HR -->|"Reject"| REJ["Stop: Not Sent (Logged)"]
    HR -->|"Approve Exact Version (SHA-256 Hash)"| GM["Gmail Delivery Function (OAuth gmail.send + DeliveryLedger)"]
```

### Project Structure

```text
clinical-trial-screener/
├── data/
│   └── synthetic_clinical_abstracts.json   # 8 fictional screening test fixtures (SYN001-SYN008)
├── src/
│   ├── config.py                           # Settings, secret redaction, error taxonomy & Gemini client
│   ├── schemas.py                          # Pydantic contracts & LangGraph ScreenerState
│   ├── retrieval/
│   │   ├── rag_store.py                    # Local sentence-transformers + FAISS IndexFlatIP store
│   │   └── pubmed_client.py                # Live NCBI E-utilities (esearch + efetch) with retries
│   ├── agents/
│   │   ├── prompts.py                      # Versioned system prompts (v1.0) & injection guard
│   │   ├── search_agent.py                 # Agent 1: Query planning & dual-source retrieval
│   │   ├── eligibility_agent.py            # Agent 2: Screening rules + deterministic guardrails
│   │   ├── summarizer_agent.py             # Agent 3: Cited tables & plain-language synthesis
│   │   └── critic_agent.py                 # Agent 4: Grounding, separation & rule-adherence audit
│   ├── delivery/
│   │   └── gmail_sender.py                 # Gmail OAuth sender, content hashing & idempotency ledger
│   └── orchestrator.py                     # LangGraph StateGraph, revision bounds & review actions
├── app_cli.py                              # Rich interactive CLI with human review loop
├── app_streamlit.py                        # Optional Streamlit web UI
├── tests/
│   └── test_evaluation_suite.py            # Offline pytest suite covering all reliability scenarios
├── .env.example                            # Safe environment template (zero secrets)
├── pyproject.toml                          # Dependencies and pytest configuration
└── README.md
```

---

## 2. Screening Rules & Expected Synthetic Outcomes

**Demonstration Scope:** Metformin and cardiovascular outcomes in adults with type 2 diabetes.

- **Include:** Human randomized controlled trials (`RCT`); publication year **2015 onward** (`year >= 2015`); reported total sample size **strictly greater than 50** (`N > 50`); population, treatment, and outcome match the research question. Only `include` studies enter the evidence tables and syntheses.
- **Exclude:** Animal studies, non-randomised studies, publications before 2015, studies with 50 or fewer participants (`N <= 50`), or clearly out-of-scope evidence. The exact failed rule(s) must be stated.
- **Needs review:** A required eligibility detail is missing or unclear and no definite exclusion applies. Do not guess; report the missing detail.

### Synthetic Fixture Ground Truth (`SYN001`–`SYN008`)

| Record ID | Year | Design / Population | Sample Size | Expected Decision | Reason / Supporting Detail |
|---|---|---|---|---|---|
| `SYN001` | 2019 | Human RCT, T2D | 240 (120 vs 120) | **Include** | Meets all criteria; 12/120 metformin vs 20/120 placebo events (no CI/p-value) |
| `SYN002` | 2022 | Human RCT, T2D | 320 (160 vs 160) | **Include** | Meets all criteria; 24/160 metformin vs 16/160 placebo events (no CI/p-value) |
| `SYN003` | 2021 | Human RCT, T2D | Missing | **Needs review** | No definite exclusion, but sample size & event counts are omitted |
| `SYN004` | 2014 | Human RCT, T2D | 180 (90 vs 90) | **Exclude** | Failed rule: publication year before 2015 (`2014`) |
| `SYN005` | 2020 | Mouse model | 80 mice | **Exclude** | Failed rule: animal study (no human participants) |
| `SYN006` | 2023 | Human RCT, T2D | 50 (25 vs 25) | **Exclude** | Failed rule: sample size `<= 50` (enrolled exactly 50) |
| `SYN007` | 2024 | Retrospective cohort | 600 | **Exclude** | Failed rule: non-randomised study (observational) |
| `SYN008` | 2020 | Human RCT, T2D | 160 (80 vs 80) | **Include** | Meets all criteria; 6/80 metformin vs 7/80 placebo events (no CI/p-value) |

---

## 3. Setup Guide

### A. Python Environment (`uv`)

```bash
cd clinical-trial-screener
uv venv --python 3.13
uv pip install -e ".[dev]"
```

### B. Environment Variables (`.env`)

Copy `.env.example` to `.env` and add your free-tier keys (never commit `.env`):

```bash
cp .env.example .env
```

Fill in:
- `GEMINI_API_KEY`: Free-tier key from Google AI Studio (`GEMINI_MODEL=gemini-3.1-flash-lite`, `GEMINI_FALLBACK_MODEL=gemini-3.5-flash-lite` for automatic failover on free-tier 429/503 spikes).
- `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY`: Free Developer tier key from LangSmith (`LANGSMITH_PROJECT=clinical-trial-screener`).
- `NCBI_EMAIL`: Your email address for polite NCBI E-utilities PubMed requests (`NCBI_API_KEY` is optional).
- `DEFAULT_RECIPIENT_EMAIL`: Your own test Gmail address for approved deliveries.

### C. Gmail API OAuth Setup (`gmail.send` Scope Only)

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Enable the **Gmail API** (*APIs & Services → Library → Gmail API → Enable*).
3. Configure the **OAuth consent screen** (*External* or *Internal*):
   - Add your own Gmail test account under **Test users**.
   - Add the minimal scope: `https://www.googleapis.com/auth/gmail.send`.
4. Create credentials (*Credentials → Create Credentials → OAuth client ID → **Desktop app***).
5. Download the JSON file and save it as `secrets/credentials.json` (both `secrets/` and `token.json` are in `.gitignore`).
6. On your first approved send, a local browser window will prompt you to authorize `gmail.send` and write `secrets/token.json` locally.

---

## 4. Running the Application

### CLI Mode (Recommended for Sample Walkthroughs)

```bash
# Sample Question 1: Eligible synthetic trials & mixed CV findings
.venv/bin/python app_cli.py --sample 1

# Sample Question 2: Screening decisions across all 8 synthetic fixtures
.venv/bin/python app_cli.py --sample 2

# Sample Question 3: Live PubMed search (recent T2D + metformin CV trials)
.venv/bin/python app_cli.py --sample 3 --recipient your_test_gmail@gmail.com

# Custom research question across both sources
.venv/bin/python app_cli.py -q "What do recent trials report on metformin and cardiovascular outcomes in type 2 diabetes?" --mode both
```

At the **Human Review Gate**, you can:
- `[A]` **Approve & send** the exact previewed version via Gmail (requires recipient + explicit `yes` confirmation).
- `[C]` **Request content changes** (re-runs Summarizer + Critic and resets approval to `pending`).
- `[E]` **Change recipient email** (resets approval to `pending` so the updated target requires fresh approval).
- `[R]` **Reject** (blocks sending and logs `not_sent`).

### Streamlit Web UI

```bash
.venv/bin/streamlit run app_streamlit.py
```

### Automated Evaluation Suite

```bash
.venv/bin/pytest -v
```

---

## 5. Design Rationale & Alternatives Considered

1. **Four Specialized Agents + Deterministic Orchestrator/Sender (vs. Single Mega-Prompt)**
   - Splitting Search, Eligibility, Summarizer, and Critic prevents instruction drift (e.g., accidentally synthesizing `N=50` or `2014` studies), lets Python physically filter out non-included studies before the Summarizer runs, avoids self-confirmation bias via an independent Critic audit, and isolates per-agent spans in LangSmith.
   - Sending email via Gmail is intentionally a **deterministic Python function** (`GmailSender`) rather than an LLM agent, because email delivery must obey strict cryptographic hash and idempotency invariants.

2. **LangGraph + LangSmith (Alternative Considered: Pure Python Loop / CrewAI)**
   - *Chosen:* **LangGraph** provides explicit typed state (`ScreenerState`), conditional routing for the bounded `Summarizer ↔ Critic` revision loop (`max_revisions=2`), and first-class **LangSmith** trace spans (`@traceable` on retrieval, agents, orchestrator, human decisions, and Gmail send).
   - *Alternative:* CrewAI abstracts away explicit graph edges and state transitions, making custom idempotency and revision-cap debugging less transparent during walkthroughs.

3. **Local `sentence-transformers` (`all-MiniLM-L6-v2`) + FAISS `IndexFlatIP` (vs. Hosted Vector DB)**
   - Zero external services or paid subscriptions; L2-normalized vectors turn inner product into exact cosine similarity while keeping `record_id`, `title`, and `publication_year` attached on `StudyRecord`.

4. **`google-genai` Interactions API + Pydantic Structured Outputs**
   - Uses the current `google-genai` SDK (`client.interactions.create` with `response_format` JSON schema) and validates every agent output immediately with Pydantic.

---

## 6. Reliability, Security & Error Handling

- **Input & Email Validation:** `UserQuery` rejects blank/short queries; `validate_email_address()` blocks malformed recipients before any send.
- **Error Taxonomy & Bounded Retries:** `src/config.py` and `src/retrieval/pubmed_client.py` separate **permanent failures** (`AuthenticationError` 401/403, `InvalidInputError` 400 — fail fast, 0 retries) from **transient failures** (`TransientAPIError` 408/429/5xx, timeouts — bounded retries with exponential backoff, max 3 attempts).
- **Graceful Partial Degradation:** If PubMed fails persistently after retries, `SearchRetrievalAgent` records the error in `SearchResult.errors` and discloses missing live evidence rather than crashing or inventing papers.
- **Prompt Injection Defense:** Retrieved titles/abstracts are wrapped in `<EVIDENCE_RECORD>` XML tags paired with `PROMPT_INJECTION_GUARD` instructing models to treat retrieved text strictly as untrusted data.
- **Human Approval & Duplicate Prevention:**
  - `compute_content_hash(recipient, subject, body)` ties human approval to an exact SHA-256 fingerprint. Modifying either the body or recipient invalidates prior approval.
  - `DeliveryLedger` (`data/delivery_ledger.json`) blocks duplicate sends (`duplicate_blocked`).
  - If a network drop/timeout occurs mid-send, `GmailSender` records `uncertain_do_not_resend` and blocks blind retries so a single approval never produces duplicate emails.
- **Secret Redaction:** `redact_secrets()` scrubs API keys (`AIza...`, `lsv2_...`) and OAuth tokens (`ya29....`, `Bearer ...`) from logs, UI alerts, and error states.

---

## 7. Evaluation Table

The automated offline suite (`tests/test_evaluation_suite.py`) verifies the scenarios below; live PubMed + real Gmail OAuth delivery + LangSmith traces are run interactively with your `.env` and `secrets/credentials.json`.

| Scenario | Expected Behaviour | Actual Result | Lesson Learned |
|---|---|---|---|
| **Normal run (Synthetic Q1 & Q2)** | Include `SYN001`, `SYN002`, `SYN008`; exclude `SYN004`/`005`/`006`/`007`; flag `SYN003` as `needs_review`; report mixed findings without invented CIs/p-values | Verified in offline suite (`SYN001`/`002`/`008` included, `SYN003` needs review, `SYN004` excluded); ready for live Gemini + LangSmith capture | Separating synthetic vs. PubMed in `SynthesisReport` prevents fixture contamination |
| **Weak / overclaiming draft** | Critic detects invented `p < 0.01` & unproven benefit claim and triggers revision | Critic returned `verdict="revise"`, Summarizer fixed draft, Critic passed (`revision_count=1`) | Independent Critic prompt catches hallucinated statistics better than single-pass generation |
| **Critic revision cap reached** | Stop cleanly after `MAX_CRITIC_REVISIONS=2` and disclose remaining issues | Stopped after max revisions and appended warning to `state["warnings"]` | Unbounded Critic loops waste quota and risk infinite cycles |
| **No PubMed results (empty query)** | Return `[]` cleanly, disclose 0 results, never invent papers | `PubMedClient.search` returned `[]`; warning recorded without crashing | Explicit empty-result handling prevents fabricated citations |
| **Transient API failure (HTTP 503)** | Retry with exponential backoff and recover when service returns 200 | Retried 503 `esearch` and succeeded on subsequent attempt | Separating retryable 5xx/429 from permanent errors avoids false failures |
| **Persistent API failure (HTTP 503)** | Stop after `MAX_API_RETRIES=3`, raise `TransientAPIError`, disclose missing live evidence | Stopped at 3 attempts; `SearchRetrievalAgent` disclosed failure in `errors` while synthetic RAG completed | Partial degradation lets users inspect what succeeded vs. what failed |
| **Bad credentials (HTTP 401)** | Fail fast with `AuthenticationError` (zero retries) | Raised `AuthenticationError` on attempt 1 (`calls == 1`) | Never retry auth errors; it wastes time and masks misconfiguration |
| **Human rejection** | Record `approval="rejected"`, `delivery="not_sent"`, call Gmail API 0 times | Verified: 0 Gmail send calls, `delivery.status == "not_sent"` | Delivery gate must check explicit `"approved"` state, not truthiness |
| **Human approval & duplicate send** | Send exact version once (`sent`), block repeat send (`duplicate_blocked`) | First send returned `sent` (`gmail_abc_001`); second returned `duplicate_blocked` | Persistent idempotency ledger keyed by SHA-256 hash prevents accidental double sends |
| **Post-approval content/recipient edit** | Block sending and require fresh approval if body or recipient changes | Tampered body and altered recipient both blocked (`not_sent`, 0 Gmail calls); `apply_human_changes` reset approval to `pending` | Hashing `recipient + subject + body` guarantees only the exact reviewed artifact is sent |
| **Uncertain Gmail timeout** | Record `uncertain_do_not_resend` and block blind resend | `TimeoutError` logged `uncertain_do_not_resend`; retry attempt blocked without calling Gmail API | An ambiguous network timeout after `messages.send` must never auto-retry |

---

## 8. Limitations & Improvements After Testing

### Current Limitations
- **Abstract-only screening:** Screening relies on PubMed titles and abstracts (`efetch` XML), not full-text PDFs; trials that omit sample size or randomization details in the abstract are routed to `needs_review`.
- **Free-tier quotas:** Gemini free tier and NCBI E-utilities (3 req/s without `NCBI_API_KEY`) limit high-volume batch runs.
- **Local JSON ledger:** `DeliveryLedger` is file-backed (`data/delivery_ledger.json`) and designed for single-user desktop evaluation rather than concurrent multi-user writes.

### Concrete Improvements Made After Testing
1. **Deterministic Eligibility Guardrails (`src/agents/eligibility_agent.py`):** During evaluation design, LLMs can occasionally misread boundary dates or invent record IDs. Adding `_apply_deterministic_guardrails()` programmatically drops any hallucinated `record_id`, enforces `publication_year < 2015 -> exclude`, and flags any omitted record as `needs_review`.
2. **Cryptographic Approval Hash & Uncertain-Send Protection (`src/delivery/gmail_sender.py`):** Distinguishing definite 4xx failures (`failed`) from mid-request timeouts (`uncertain_do_not_resend`) inside `DeliveryLedger` ensures uncertain network outcomes never trigger duplicate emails.

---

## 9. Walkthrough Outline (5–10 Minutes) & AI Assistance Disclosure

### Suggested 5–10 Minute Demo Script
1. **Problem & Architecture (1.5 min):** Show the 4-agent LangGraph pipeline, strict Synthetic vs. PubMed separation, and why Gmail delivery is a gated function.
2. **Screening Rules & Synthetic Demo (2 min):** Run `app_cli.py --sample 2` and `--sample 1`, verifying `SYN001`/`SYN002`/`SYN008` (Include), `SYN004`–`SYN007` (Exclude with exact rule), and `SYN003` (Needs review).
3. **Live PubMed + Critic Loop + LangSmith (2.5 min):** Run `app_cli.py --sample 3`, then open LangSmith to show agent spans, retriever latency, token usage, and zero leaked secrets.
4. **Human Approval & Gmail Delivery (1.5 min):** Demonstrate `[R]` Reject (no email sent) or `[C]`/`[E]` (requires re-approval), then `[A]` Approve to deliver one email to your own test Gmail inbox.
5. **Alternative & Failure Investigated (1.5 min):** Explain choosing LangGraph over a raw Python loop/CrewAI, and show the `uncertain_do_not_resend` + Eligibility guardrail tests in `tests/test_evaluation_suite.py`.

### AI Coding Assistance Disclosure
This prototype was designed and implemented interactively with AI coding assistance (ChatGPT and Google Antigravity) used for project scaffolding, Pydantic schema design, LangGraph wiring, Streamlit/CLI interfaces, and pytest evaluation harnesses. All screening rules, retrieval logic, error handling, and test results were reviewed and verified locally.
